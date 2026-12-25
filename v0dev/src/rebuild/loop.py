"""Build a page from a recording or a prompt, check it, and improve it.

Every function reports finished versions through `save`, so callers can show
progress and keep what exists if a later step fails.
"""
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from PIL import Image

from src.rebuild import prompts
from src.rebuild.fonts import choices
from src.rebuild.reference import Fixed, build_reference
from src.rebuild.parts import (Layout, Picture, cut_pictures, describe, keep_desktop, read_layout, ready, replace_part,
                               set_heights, split_parts, tag_pictures, valid_part, windows)
from src.rebuild.render import render, render_page
from src.rebuild.score import compare
from src.vision.gemini_client import GeminiClient, GeminiClientError, KeyRejected, OutOfTime

PHONE_WIDTH = 390
MAX_REPLY = 600_000
PARTS_PER_ROUND = 4
# Parts are repaired at the same time in this many requests. More would use up a free key's daily limit too fast.
REQUESTS_PER_ROUND = 2
GOOD_ENOUGH = 95
# Repairs stop here, whatever happens. The person already has a page and is waiting for the rest.
REPAIR_SECONDS = 150
# Another round isn't worth starting with less time than this, or after a round that gained less than this.
ROUND_SECONDS = 45
WORTH_IT = 1.0


@dataclass
class Version:
    html: str
    image: Image.Image
    label: str
    model: Optional[str] = None
    match: Optional[dict] = field(default=None)
    boxes: dict[int, tuple[int, int]] = field(default_factory=dict)
    spots: dict[str, tuple] = field(default_factory=dict)  # Where each picture ended up.

    @property
    def score(self) -> float:
        return self.match["score"] if self.match else 0.0


Step = Callable[[str], None]
Save = Callable[[Version], None]
# Gets a page's text while it is written, and None when it starts again from nothing.
OnText = Callable[[Optional[str]], None]
# Called before the first version is written. Returns what should get its text, if anyone is watching.
Watch = Callable[[Optional[Layout], dict[str, bytes]], Optional[OnText]]


def _nobody(layout: Optional[Layout], pictures: dict[str, bytes]) -> Optional[OnText]:
    return None


def slices(image: Image.Image, slice_height: int = 1000) -> list[tuple[int, Image.Image]]:
    return [(y, image.crop((0, y, image.width, min(y + slice_height, image.height))))
            for y in range(0, image.height, slice_height)]


def side_by_side(reference: Image.Image, current: Image.Image) -> list[Image.Image]:
    height = max(reference.height, current.height)
    sheet = Image.new("RGB", (reference.width * 2 + 40, height), "magenta")
    sheet.paste(reference, (0, 0))
    sheet.paste(current, (reference.width + 40, 0))
    return [part for _, part in slices(sheet)]


def _ask(client: GeminiClient, request: list, on_text: Optional[OnText] = None, until: Optional[float] = None) -> str:
    """Ask for HTML. A runaway reply is refused, because checking it would take far too long."""
    size = 0

    def check(length: int) -> None:
        if length > MAX_REPLY:
            raise GeminiClientError("The model's reply was too long.")

    def pass_on(text: Optional[str]) -> None:
        nonlocal size
        size = size + len(text) if text else 0
        check(size)
        on_text(text)

    reply = client.generate(request, json_output=False, on_text=pass_on if on_text else None, until=until)
    check(len(reply))
    return reply


def clean_html(text: str) -> str:
    """The first complete page in the reply, without anything around it."""
    start = re.search(r"<!doctype html", text, re.I)
    end = re.compile(r"</html>", re.I).search(text, start.end()) if start else None
    if not end:
        raise GeminiClientError("The model did not return a complete page.")
    return keep_desktop(text[start.start():end.end()])


def _draw(html: str, label: str, model: Optional[str], pictures: dict[str, bytes],
          reference: Optional[Image.Image] = None) -> Version:
    spots: dict[str, tuple] = {}
    image, boxes = render_page(ready(tag_pictures(html), pictures), spots=spots)
    return Version(html, image, label, model, compare(reference, image) if reference else None, boxes, spots)


def _make(client: GeminiClient, parts: list, label: str, pictures: Optional[dict[str, bytes]] = None,
          on_text: Optional[OnText] = None) -> Version:
    html = clean_html(_ask(client, parts, on_text))
    return _draw(html, label, client.last_model, pictures or {})


def describe_video(client: GeminiClient, video_path: str) -> dict:
    """Name the site and list its animations, which still images cannot show."""
    raw = client.parse_json_response(client.analyze_video_path(video_path, prompts.MOTION, quick=True))
    if not isinstance(raw, dict):
        return {}
    motion = raw.get("motion")
    title = raw.get("title")
    return {"title": title.strip()[:60] if isinstance(title, str) else "",
            "motion": [m for m in motion if isinstance(m, str)][:6] if isinstance(motion, list) else []}


def find_layout(client: GeminiClient, reference: Image.Image, fixed: Optional[Fixed] = None) -> Layout:
    """Where the sections and pictures are, measured on the reference."""
    views = [image for _, image in windows(reference)]
    request = [prompts.LOCATE.format(count=len(views)), *views]
    for _ in range(2):
        reply = client.generate(request, quick=True)
        try:
            raw = client.parse_json_response(reply)
        except GeminiClientError:  # Not JSON. An unreadable answer twice still leaves a page to rebuild.
            continue
        if isinstance(raw, dict) and raw.get("sections"):
            return read_layout(raw, reference, fixed)
    return read_layout({}, reference, fixed)


def part_scores(layout: Layout, reference: Image.Image, version: Version) -> dict[int, float]:
    scores = {}
    for number, (top, bottom, _) in enumerate(layout.parts, 1):
        box = version.boxes.get(number)
        scores[number] = 0.0 if not box or box[1] - box[0] < 8 else compare(
            reference.crop((0, top, reference.width, bottom)),
            version.image.crop((0, box[0], version.image.width, box[1])))["score"]
    return scores


def _misplaced(layout: Layout, number: int, version: Version) -> str:
    """Pictures of one part that are missing or out of place, with the exact numbers. Eyes miss small shifts."""
    top, bottom, _ = layout.parts[number - 1]
    start, edge = version.boxes.get(number, (top, bottom))[0], layout.fixed.left
    notes = []
    for p in layout.pictures:
        left, up, right, down = p.box
        if not top <= (up + down) / 2 < bottom:
            continue
        want = f"{right - left}x{down - up}px at {left - edge}px from the left and {up - top}px from the top of this part"
        spot = version.spots.get(p.name)
        if not spot:
            notes.append(f"{p.name} is missing. It belongs {want}.")
        elif max(abs(a - b) for a, b in zip((left, up - top, right, down - top),
                                            (spot[0], spot[1] - start, spot[2], spot[3] - start))) > 3:
            notes.append(f"{p.name} is {spot[2] - spot[0]}x{spot[3] - spot[1]}px at {spot[0] - edge}px from the left and "
                         f"{spot[1] - start}px from the top. It must be {want}.")
    return "\nMeasured mistakes, fix these exactly:\n" + "\n".join(notes) if notes else ""


def _groups(weak: list[int], sizes: dict[int, int]) -> list[list[int]]:
    """Share the parts out over a few requests of about the same size."""
    groups: list[list[int]] = [[] for _ in range(min(REQUESTS_PER_ROUND, len(weak)))]
    for n in sorted(weak, key=lambda n: -sizes[n]):
        min(groups, key=lambda g: sum(sizes[m] for m in g)).append(n)
    return [sorted(g) for g in groups]


def _all(tasks: list[Callable[[], str]]) -> list[str]:
    """Run requests at the same time. One that fails is left out, unless they all do."""
    with ThreadPoolExecutor(len(tasks)) as pool:
        futures = [pool.submit(task) for task in tasks]
    problems = [f.exception() for f in futures if f.exception()]
    for problem in problems:
        # A rejected key or a stopped build ends the work at once.
        if isinstance(problem, KeyRejected) or not isinstance(problem, GeminiClientError):
            raise problem
    if len(problems) == len(tasks):
        raise problems[0]
    return [f.result() for f in futures if not f.exception()]


def repair_parts(client: GeminiClient, layout: Layout, reference: Image.Image, best: Version, label: str,
                 pictures: dict[str, bytes], motion: str, tries: dict[int, int],
                 tell: Step = lambda _: None, until: Optional[float] = None) -> Optional[Version]:
    """Repair the weakest parts and keep only the ones that got better. None means nothing improved."""
    before = part_scores(layout, reference, best)
    sizes = {n: bottom - top for n, (top, bottom, _) in enumerate(layout.parts, 1)}
    weak = sorted((n for n in before if before[n] < GOOD_ENOUGH),
                  key=lambda n: -(100 - before[n]) * sizes[n] / (1 + tries.get(n, 0)))[:PARTS_PER_ROUND]
    if not weak:
        return None
    tell(", ".join(dict.fromkeys(layout.parts[n - 1][2] for n in sorted(weak))))
    current = split_parts(best.html)
    css = "\n".join(re.findall(r"<style>(.*?)</style>", best.html.split("<body", 1)[0], re.S))

    def ask(numbers: list[int]) -> str:
        request: list = [prompts.REPAIR_PARTS.format(copying=prompts.COPYING, motion=motion, plan=describe(layout), css=css,
                                                     fonts=f"The built-in fonts are: {choices()}.")]
        for number in numbers:
            top, bottom, name = layout.parts[number - 1]
            low, high = best.boxes.get(number, (0, 1))
            request.append(f"Part {number}, {name}. Original height {bottom - top}px, current height {high - low}px.\n"
                           f"Current HTML:\n{current[number]}{_misplaced(layout, number, best)}")
            request.extend(side_by_side(reference.crop((0, top, reference.width, bottom)),
                                        best.image.crop((0, low, best.image.width, high))))
        return _ask(client, request, until=until)

    replies = _all([lambda g=group: ask(g) for group in _groups(weak, sizes)])
    for number in weak:
        tries[number] = tries.get(number, 0) + 1
    new = {n: keep_desktop(body) for reply in replies for n, body in split_parts(reply).items() if n in weak and valid_part(n, body)}

    def with_parts(numbers) -> Version:
        html = best.html
        for n in numbers:
            html = replace_part(html, n, new[n])
        return _draw(html, label, client.last_model, pictures, reference)

    if not new:
        return None
    version = with_parts(new)
    after = part_scores(layout, reference, version)
    better = [n for n in new if after[n] > before[n] + 0.2]
    if len(better) < len(new):
        if not better:
            return None
        version = with_parts(better)
    return version if version.score > best.score else None


def repair_page(client: GeminiClient, layout: Layout, reference: Image.Image, best: Version, label: str,
                pictures: dict[str, bytes], motion: str, until: Optional[float] = None) -> Version:
    """Repair the whole page at once, for pages that came back without usable parts."""
    pairs = side_by_side(reference, best.image)
    html = clean_html(_ask(client, [prompts.REPAIR.format(
        count=len(pairs), height=reference.height, current_height=best.image.height, bands=best.match["bands"],
        motion=motion, plan=describe(layout), html=best.html), *pairs], until=until))
    return _draw(html, label, client.last_model, pictures, reference)


def rebuild_video(client: GeminiClient, video_path: str, step: Step, save: Save,
                  save_reference: Callable[[Image.Image], None], set_title: Callable[[str], None],
                  save_pictures: Callable[[dict[str, bytes]], None] = lambda _: None,
                  save_plan: Callable[[dict], None] = lambda _: None, rounds: int = 2,
                  watch: Watch = _nobody) -> Version:
    step("Reading the recording")
    reference, fixed = build_reference(video_path)
    save_reference(reference)

    # Describing motion can take minutes and only repairs use it, so it runs alongside and is never waited for.
    pool = ThreadPoolExecutor(1)
    details = pool.submit(describe_video, GeminiClient(client.api_key), video_path)
    pool.shutdown(wait=False)
    step("Finding sections and pictures")
    layout = find_layout(client, reference, fixed)
    if layout.title:
        set_title(layout.title)
    pictures = cut_pictures(layout, reference)
    save_pictures(pictures)
    step("Building the first version")
    parts = slices(reference)
    prompt = prompts.GENERATE.format(
        count=len(parts), height=reference.height, plan=describe(layout),
        positions=", ".join(f"{y}-{y + im.height}px" for y, im in parts))
    html = clean_html(_ask(client, [prompt, *(im for _, im in parts)], watch(layout, pictures)))
    in_parts = all(valid_part(n, split_parts(html).get(n, "")) for n in range(1, len(layout.parts) + 1))
    best = _draw(set_heights(html, layout) if in_parts else html, "First version", client.last_model,
                 pictures, reference)
    info = _finished(details)
    plan = {"parts": layout.parts, "pictures": [[p.name, p.box, p.what] for p in layout.pictures],
            "fixed": asdict(fixed), "in_parts": in_parts, "motion": "; ".join(info.get("motion", [])) or "none"}
    save_plan(plan)
    if not layout.title and info.get("title"):
        set_title(info["title"])
    save(best)
    return _repair(client, layout, reference, best, pictures, plan["motion"], in_parts, range(1, rounds + 1), step, save)


def _finished(details: Future) -> dict:
    """What is known about the motion by now. The page can be repaired without it."""
    return details.result() if details.done() and not details.exception() else {}


def continue_video(client: GeminiClient, plan: dict, html: str, reference: Image.Image, pictures: dict[str, bytes],
                   done: int, step: Step, save: Save, rounds: int = 2) -> Version:
    """Carry on with the repairs that were left when a rebuild was interrupted."""
    step("Continuing from your best version")
    layout = Layout([tuple(p) for p in plan["parts"]], [Picture(n, tuple(box), what) for n, box, what in plan["pictures"]],
                    fixed=Fixed(**plan.get("fixed", {})))
    best = _draw(html, "Best version", None, pictures, reference)
    # At least one more repair, because the person asked for it.
    first = min(done + 1, rounds)
    return _repair(client, layout, reference, best, pictures, plan["motion"], plan["in_parts"],
                   range(first, rounds + 1), step, save)


def _repair(client: GeminiClient, layout: Layout, reference: Image.Image, best: Version, pictures: dict[str, bytes],
            motion: str, in_parts: bool, numbers: range, step: Step, save: Save) -> Version:
    tries: dict[int, int] = {}
    rounds = numbers.stop - 1
    until = time.monotonic() + REPAIR_SECONDS
    for number in numbers:
        if number > numbers.start and until - time.monotonic() < ROUND_SECONDS:
            break
        step(f"Repair {number} of {rounds}")
        # Always repair the best version so far, so a bad round cannot spread.
        try:
            if in_parts:
                version = repair_parts(client, layout, reference, best, f"Repair {number}", pictures, motion, tries,
                                       lambda names: step(f"Repair {number} of {rounds}: {names}"), until)
            else:
                version = repair_page(client, layout, reference, best, f"Repair {number}", pictures, motion, until)
        except OutOfTime:
            break  # The best version so far is the result.
        gained = version.score - best.score if version else 0
        if version:
            save(version)
            if gained > 0:
                best = version
        if gained < WORTH_IT:
            break
    return best


def plan_prompt(client: GeminiClient, prompt: str) -> dict:
    """Name the site and work out what to ask before building it."""
    raw = client.parse_json_response(client.generate(prompts.PLAN.format(prompt=prompt)))
    raw = raw if isinstance(raw, dict) else {}
    questions = []
    for item in raw.get("questions") or []:
        if not isinstance(item, dict) or not isinstance(item.get("question"), str):
            continue
        options = [o.strip() for o in item.get("options") or [] if isinstance(o, str) and o.strip()]
        if len(options) >= 2:
            questions.append({"id": f"q{len(questions) + 1}", "question": item["question"].strip(),
                              "options": options[:4]})
    title = raw.get("title")
    return {"title": title.strip()[:60] if isinstance(title, str) else "", "questions": questions[:4]}


def build_prompt(client: GeminiClient, prompt: str, answers: list[tuple[str, str]], step: Step, save: Save,
                 first: Optional[str] = None, watch: Watch = _nobody) -> Version:
    step("Building the first version")
    chosen = "\n".join(f"- {q} {a}" for q, a in answers) or "- None. Use your best judgement."
    if first:  # Interrupted after the first version, so only the check is left.
        version = _draw(first, "First version", None, {})
    else:
        version = _make(client, [prompts.CREATE.format(prompt=prompt, answers=chosen)], "First version",
                        on_text=watch(None, {}))
        save(version)
    step("Checking it on desktop and phone")
    images = [im for _, im in slices(version.image)] + [im for _, im in slices(render(version.html, PHONE_WIDTH, 844), 1600)]
    version = _make(client, [prompts.REVIEW.format(prompt=prompt, html=version.html), *images], "Checked version")
    save(version)
    return version


def change(client: GeminiClient, html: str, instruction: str, step: Step, save: Save,
           pictures: Optional[dict[str, bytes]] = None) -> Version:
    step("Making your change")
    images = [im for _, im in slices(render(ready(html, pictures or {})))]
    version = _make(client, [prompts.CHANGE.format(instruction=instruction, html=html), *images], instruction, pictures)
    save(version)
    return version
