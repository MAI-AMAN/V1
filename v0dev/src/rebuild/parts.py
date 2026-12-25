"""Split a page into numbered parts and cut out its real pictures.

Generated pages keep each part between <!--part N--> and <!--/part N-->, so one part can be
repaired without rewriting the rest. Pictures are written as picture-N until a page is shown.
"""
import base64
import io
import math
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional

import numpy as np
from PIL import Image

from src.rebuild.fonts import add_fonts
from src.rebuild.reference import Fixed

MIN_PART = 60
# Taller parts are split, so a repair rewrites a little and not the whole page.
MAX_PART = 1300
MAX_PARTS = 16
MAX_PICTURES = 24
MIN_PICTURE = 28
# A page that repeats its pictures thousands of times would otherwise fill the memory.
MAX_BUILT_IN = 60_000_000
MARKER = re.compile(r"<!--\s{0,9}(/?)part (\d{1,3})\s{0,9}-->")
PICTURE_USE = re.compile(r"""(\bsrc\s*=\s*["']?|url\(\s*["']?)(picture-\d+)(?:\.\w+)?(?=["')\s>])""", re.I)

PICTURE_TAG = re.compile(r"""(?<=\s)src\s?=\s?["']?(picture-\d+)(?=["'\s>])""", re.I)

WIDE_LIMIT = re.compile(r"(@media[^{}]{0,200}?max-width\s{0,9}:\s{0,9})(\d{4})(?:\.\d{1,4})?px", re.I)


def keep_desktop(html: str) -> str:
    """Phone styles with a limit as wide as the desktop page would replace its layout, so they start lower."""
    return WIDE_LIMIT.sub(lambda m: f"{m[1]}900px" if 1000 <= int(m[2]) <= 1440 else m[0], html)


@dataclass
class Picture:
    name: str
    box: tuple[int, int, int, int]  # left, top, right, bottom in page pixels
    what: str


@dataclass
class Layout:
    parts: list[tuple[int, int, str]] = field(default_factory=list)  # top, bottom, name
    pictures: list[Picture] = field(default_factory=list)
    title: str = ""
    fixed: Fixed = field(default_factory=Fixed)
    colours: list[str] = field(default_factory=list)  # Each part's background, from top to bottom.


# ── Reading the recording ─────────────────────────────────────────────

def windows(image: Image.Image, height: int = 1000, overlap: int = 300) -> list[tuple[int, Image.Image]]:
    """Overlapping views, so nothing is only ever seen cut in half."""
    tops = [0]
    while tops[-1] + height < image.height:
        tops.append(tops[-1] + height - overlap)
    return [(top, image.crop((0, top, image.width, min(top + height, image.height)))) for top in tops]


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _items(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _numbers(value, count: int) -> list[float]:
    if not isinstance(value, list) or len(value) != count:
        return []
    return [float(v) for v in value if _number(v) and 0 <= v <= 1000]


def _text(value, limit: int = 80) -> str:
    return re.sub(r"[^\w ,.'&/-]", " ", value).strip()[:limit] if isinstance(value, str) else ""


def _snap(lines: np.ndarray, at: int, reach: int) -> int:
    """Move a boundary to the sharpest line nearby, if one stands out."""
    low, high = max(1, at - reach), min(len(lines) - 1, at + reach + 1)
    if high <= low:
        return at
    near = lines[low:high]
    best = int(near.argmax())
    return low + best if near[best] > 4 and near[best] > 2 * np.median(near) else at


def _overlap(a: tuple, b: tuple) -> float:
    """Shared area as a share of the smaller box."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return width * height / smaller if width > 0 and height > 0 else 0.0


def _split_tall(tops: list[tuple[int, str]], page: Image.Image, lines: np.ndarray, pictures: list[Picture],
                floor: int) -> list[tuple[int, str]]:
    """Cut very tall parts at their calmest rows, where no text or picture is."""
    calm = np.convolve(lines, np.ones(17), "same")
    for p in pictures:
        calm[max(0, p.box[1] - 4):p.box[3] + 4] = np.inf
    result = []
    for (top, name), end in zip(tops, [at for at, _ in tops[1:]] + [page.height]):
        result.append((top, name))
        while end - top > MAX_PART and len(result) < MAX_PARTS:
            # Near the middle, so no thin slice is left over.
            low, high = max(top + (end - top) // 3, floor), min(top + MAX_PART, end - (end - top) // 4)
            if high <= low or not np.isfinite(calm[low:high].min()):
                break
            top = low + int(calm[low:high].argmin())
            result.append((top, f"{name}, continued"))
    return result[:MAX_PARTS]


def _backgrounds(page: Image.Image, spans: list[tuple[int, int, str]], pictures: list[Picture], fixed: Fixed) -> list[str]:
    """The most common colour near the top, middle and bottom of each part, without its pictures. "" if there is none."""
    pixels = np.asarray(page)
    free = np.ones(pixels.shape[:2], bool)
    free[:, :fixed.left] = free[:, page.width - fixed.right:] = False
    for p in pictures:
        free[p.box[1]:p.box[3], p.box[0]:p.box[2]] = False
    result = []
    for top, bottom, _ in spans:
        top = min(top + (fixed.header if top == 0 else 0), bottom - 1)
        colours: list[np.ndarray] = []
        for share in (0.1, 0.5, 0.9):
            at = top + int((bottom - top) * share)
            rows = slice(max(top, at - 10), at + 10)
            found = pixels[rows][free[rows]]
            if len(found) < 1000:
                continue
            groups = (found // 16).astype(np.int32) @ (256, 16, 1)
            common = groups == np.bincount(groups).argmax()
            if common.mean() > 0.3:
                colours.append(np.median(found[common], axis=0))
        # Nearly the same colour everywhere is one colour, not a gradient.
        if colours and max(np.abs(c - colours[0]).max() for c in colours) < 10:
            colours = colours[:1]
        result.append(" to ".join("#%02x%02x%02x" % tuple(int(v) for v in c) for c in colours))
    return result


def read_layout(raw, page: Image.Image, fixed: Optional[Fixed] = None) -> Layout:
    """Turn the model's rough positions into checked pixel positions."""
    fixed = fixed or Fixed()
    # The first part holds everything that stays on screen, so it is at least that tall.
    floor = fixed.height if fixed.left or fixed.right else 0
    raw = raw if isinstance(raw, dict) else {}
    views = windows(page)
    gray = np.asarray(page.convert("L"), np.float32)

    def view(item) -> tuple[int, int]:
        number = item.get("image")
        if not _number(number) or number != int(number) or not 1 <= number <= len(views):
            return 0, 0
        top, image = views[int(number) - 1]
        return top, image.height

    found = []
    for item in _items(raw.get("pictures"))[:200]:
        top, height = view(item)
        box = _numbers(item.get("box"), 4) if height else []
        if len(box) != 4:
            continue
        y1, y2 = (top + round(v * height / 1000) for v in (box[0], box[2]))
        x1, x2 = (round(v * page.width / 1000) for v in (box[1], box[3]))
        if y2 - y1 < MIN_PICTURE or x2 - x1 < MIN_PICTURE:
            continue
        # A box touching the edge of its view is probably cut off; another view shows it whole.
        if (y1 <= top + 3 and top > 0) or (y2 >= top + height - 3 and top + height < page.height):
            continue
        rows = np.abs(np.diff(gray[:, x1:x2], axis=0, prepend=gray[:1, x1:x2])).mean(axis=1)
        columns = np.abs(np.diff(gray[y1:y2], axis=1, prepend=gray[y1:y2, :1])).mean(axis=0)
        box = (_snap(columns, x1, 12), _snap(rows, y1, 12), _snap(columns, x2, 12), _snap(rows, y2, 12))
        if box[2] - box[0] >= MIN_PICTURE and box[3] - box[1] >= MIN_PICTURE:
            found.append((box, _text(item.get("what"))))
    found.sort(key=lambda f: -(f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
    kept: list[tuple] = []
    for box, what in found:
        if len(kept) < MAX_PICTURES and all(_overlap(box, other) < 0.3 for other, _ in kept):
            kept.append((box, what))
    kept.sort(key=lambda f: (f[0][1], f[0][0]))
    pictures = [Picture(f"picture-{n}", box, what) for n, (box, what) in enumerate(kept, 1)]

    lines = np.abs(np.diff(gray, axis=0, prepend=gray[:1])).mean(axis=1)
    tops = [(0, "Top")]
    starts = []
    for item in _items(raw.get("sections"))[:200]:
        top, height = view(item)
        value = _numbers([item.get("top")], 1) if height else []
        if value:
            starts.append((_snap(lines, top + round(value[0] * height / 1000), 14), _text(item.get("name"), 40)))
    for at, name in sorted(starts):
        inside = any(p.box[1] + 4 < at < p.box[3] - 4 for p in pictures)
        if at < MIN_PART and len(tops) == 1:
            tops[0] = (0, name or "Top")
        elif at >= floor and at - tops[-1][0] >= MIN_PART and page.height - at >= MIN_PART and not inside and len(tops) < MAX_PARTS:
            tops.append((at, name or "Section"))
    tops = _split_tall(tops, page, lines, pictures, floor)
    ends = [at for at, _ in tops[1:]] + [page.height]
    found_parts = [(at, end, name) for (at, name), end in zip(tops, ends)]
    return Layout(found_parts, pictures, _text(raw.get("title"), 60), fixed,
                  _backgrounds(page, found_parts, pictures, fixed))


def describe(layout: Layout) -> str:
    """The measured plan given to the model."""
    lines = []
    fixed = layout.fixed
    if fixed.header >= 24:
        lines.append(f"The top bar, {fixed.header}px tall, stays on screen while scrolling. Put it in part 1 with "
                     "position:fixed; top:0; left:0; right:0 and a z-index of 30, and start the rest of part 1 below it.")
    for side, width in (("left", fixed.left), ("right", fixed.right)):
        if width:
            lines.append(f"The {side} column, {width}px wide and {fixed.height}px tall, stays on screen while scrolling. "
                         f"Put it in part 1 with position:fixed; top:0; {side}:0 and a z-index of 20. That space is already "
                         f"kept free beside every part, part 1 too, so never add room for it yourself. "
                         "On phones, hide this column.")
    if fixed.left or fixed.right:
        lines.append(f"So every part is {1280 - fixed.left - fixed.right}px wide, not 1280px.")
    for number, (top, bottom, name) in enumerate(layout.parts, 1):
        colour = f" Measured background: {layout.colours[number - 1]}." if "".join(layout.colours[number - 1:number]) else ""
        lines.append(f"Part {number}: {name}. {top}px to {bottom}px, so {bottom - top}px tall.{colour}")
        for p in layout.pictures:
            if top <= (p.box[1] + p.box[3]) / 2 < bottom:
                left, up, right, down = p.box
                lines.append(f"  {p.name}: {p.what or 'picture'}. {right - left}x{down - up}px, "
                             f"{left - fixed.left}px from the left of this part, {up - top}px below the top of this part.")
    return "\n".join(lines)


# ── Pictures in generated pages ───────────────────────────────────────

def cut_pictures(layout: Layout, page: Image.Image) -> dict[str, bytes]:
    files = {}
    for picture in layout.pictures:
        buffer = io.BytesIO()
        page.crop(picture.box).save(buffer, "JPEG", quality=90)
        files[picture.name] = buffer.getvalue()
    return files


def show_pictures(html: str, pictures: dict[str, bytes], folder: str = "") -> str:
    """Point picture-N at the real files, or build them into the page when no folder is given."""
    used = 0

    def place(match: re.Match) -> str:
        nonlocal used
        data = pictures.get(match[2].lower())
        if data is None:
            return match[0]
        if folder:
            return f"{match[1]}{folder}/{match[2].lower()}.jpg"
        used += len(data) * 4 // 3
        if used > MAX_BUILT_IN:
            return match[0]
        return f"{match[1]}data:image/jpeg;base64,{base64.b64encode(data).decode()}"
    return PICTURE_USE.sub(place, html)


def tag_pictures(html: str) -> str:
    """Give each picture its name as an attribute, so its place can still be measured once the file is built in."""
    return PICTURE_TAG.sub(r'data-picture="\1" \g<0>', html)


def ready(html: str, pictures: dict[str, bytes], folder: str = "") -> str:
    """The page with its pictures and fonts, ready to be shown."""
    return add_fonts(show_pictures(html, pictures, folder))


# ── Parts in generated pages ──────────────────────────────────────────

def _spans(html: str) -> dict[int, tuple[int, int]]:
    """Where each part's content starts and ends. Empty if the markers repeat, overlap or don't pair up."""
    spans: dict[int, tuple[int, int]] = {}
    opened = None
    for match in MARKER.finditer(html):
        number = int(match[2])
        if not match[1]:
            if opened or number in spans:
                return {}
            opened = (number, match.end())
        elif not opened or opened[0] != number:
            return {}
        else:
            spans[number] = (opened[1], match.start())
            opened = None
    return {} if opened else spans


def split_parts(html: str) -> dict[int, str]:
    return {number: html[start:end] for number, (start, end) in _spans(html).items()}


def replace_part(html: str, number: int, body: str) -> str:
    span = _spans(html).get(number)
    return html[:span[0]] + body + html[span[1]:] if span else html


class _PartCheck(HTMLParser):
    """Follows the block tags to make sure a part is one closed section, with only styles beside it."""

    def __init__(self, number: int):
        super().__init__()
        self.number, self.open, self.sections, self.good = str(number), [], 0, True

    def handle_starttag(self, tag, attrs):
        if tag in ("html", "head", "body") or (not self.open and tag not in ("section", "style")):
            self.good = False
        if tag == "section":
            self.sections += 1
            self.good = self.good and not self.open and dict(attrs).get("data-part") == self.number
        if tag in ("section", "div", "style"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        if tag in ("html", "head", "body"):
            self.good = False
        if tag in ("section", "div", "style"):
            if not self.open or self.open.pop() != tag:
                self.good = False

    def handle_data(self, data):
        if not self.open and data.strip():
            self.good = False


def valid_part(number: int, body: str) -> bool:
    """A part must be one complete section, or it could swallow the rest of the page."""
    check = _PartCheck(number)
    check.feed(body)
    check.close()
    return check.good and check.sections == 1 and not check.open


def heights_style(layout: Layout) -> str:
    """Gives every part its measured height on wide screens, so one mistake can't shift the rest."""
    rules = "".join(f'[data-part="{n}"]{{min-height:{bottom - top}px}}'
                    for n, (top, bottom, _) in enumerate(layout.parts, 1))
    fixed = layout.fixed
    # Room for columns that stay on screen. Things placed inside a part then line up by themselves.
    sides = (f"[data-part]{{margin:0 {fixed.right}px 0 {fixed.left}px!important;width:auto!important;max-width:none!important}}"
             if fixed.left or fixed.right else "")
    # :where() gives way to the page's own styles, so a part laid out with flex or grid stays that way.
    # Parts stack from edge to edge. A wrapper with its own margin or grid would shift all of them.
    return ("<style id=\"part-heights\">:has([data-part]){display:block!important;margin:0!important;padding:0!important;"
            "width:auto!important;max-width:none!important}:where([data-part]){display:flow-root;position:relative}"
            "[data-part]{box-sizing:border-box;margin:0;"
            # A part whose content doesn't fit grows, instead of spilling over the next one.
            "height:auto!important;max-height:none!important}"
            f"@media(min-width:1000px){{{rules}{sides}}}</style>")


def set_heights(html: str, layout: Layout) -> str:
    style = heights_style(layout)
    place = re.search(r"</head>|<body\b", html, re.I)
    return html[:place.start()] + style + html[place.start():] if place else html
