"""Builds saved as folders on disk, so they survive a restart."""
import io
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from PIL import Image

from src.rebuild.live import LivePage
from src.rebuild.loop import Version, build_prompt, change, continue_video, plan_prompt, rebuild_video
from src.rebuild.parts import Layout, show_pictures
from src.server.errors import JobError
from src.vision.gemini_client import GeminiClient, GeminiClientError, KeyRejected, LimitReached

logger = logging.getLogger(__name__)
ID_PATTERN = re.compile(r"^[a-f0-9]{12}$")
MAX_SECONDS = 180
MAX_PIXELS = 40_000_000
MAX_ANSWER = 200
# Limits that keep one person, or a burst of people, from using up the computer.
MAX_ACTIVE_EACH = 3
MAX_ACTIVE = 20
MAX_SAVED_EACH = 200
MAX_VERSIONS = 60
MIN_FREE_BYTES = 1_000_000_000
# Some free hosts limit how much may be saved in all. 0 means no limit.
MAX_SAVED_BYTES = int(os.environ.get("MAX_SAVED_GB", 0)) * 1_000_000_000
WORKERS = 4
BUSY = ("running", "queued")
LOCAL_OWNER = "local"


class Stopped(Exception):
    """The person stopped or deleted this build, so its remaining work is thrown away."""


_converting = threading.BoundedSemaphore(2)


def convert_video(source: Path, target: Path) -> None:
    """Browser recordings often have no length or a changing frame rate; fix both."""
    if not _converting.acquire(timeout=60):
        raise JobError("Too many recordings are being prepared. Try again in a minute.", 503)
    try:
        result = subprocess.run(
            ["ffmpeg", "-y", "-nostdin", "-loglevel", "error",
             # Only real video files. Playlist formats could make ffmpeg open other files or addresses.
             "-protocol_whitelist", "file", "-format_whitelist", "mov,mp4,matroska,webm,avi",
             "-abort_on", "empty_output", "-max_pixels", str(MAX_PIXELS), "-i", str(source), "-t", str(MAX_SECONDS), "-map", "0:v:0", "-an",
             "-vf", "fps=15,crop=iw:min(ih\\,iw*3),scale=1280:-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "20", "-pix_fmt", "yuv420p", str(target)], capture_output=True, text=True, timeout=170)
    except subprocess.TimeoutExpired:
        raise JobError("That video takes too long to read. Try a shorter one.") from None
    finally:
        _converting.release()
    if result.returncode or not target.exists() or not target.stat().st_size:
        logger.warning("ffmpeg failed: %s", result.stderr[-400:])
        raise JobError("That video can't be read. Try an MP4, MOV or WebM file.")


class JobStore:
    def __init__(self, root: Path, client: Callable[[str], GeminiClient] = GeminiClient,
                 keep_days: Optional[int] = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._client = client
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(WORKERS)
        self._keep_days = keep_days
        self._cleaned_at = 0.0
        # Counts how often each build was started or stopped. Work from an older run is ignored.
        self._runs: dict[str, int] = {}
        # Which network address started a build. Only kept in memory.
        self._visitors: dict[str, str] = {}
        # First versions being written right now. Only kept in memory.
        self._live: dict[str, LivePage] = {}
        self._jobs: dict[str, dict] = {}
        for path in self.root.glob("*/job.json"):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                if job["id"] != path.parent.name or not ID_PATTERN.match(job["id"]):
                    raise ValueError("wrong id")
                job = {**self._blank(), **job}
            except (ValueError, KeyError, TypeError, OSError):
                logger.warning("Skipping unreadable build %s", path.parent.name)
                continue
            self._jobs[job["id"]] = job
            if job["status"] in BUSY:
                self._end(job, "The app closed during this build.")
        self._remove_old()

    @staticmethod
    def _blank() -> dict:
        return {"id": "", "owner": LOCAL_OWNER, "mode": "prompt", "prompt": "", "title": "Website", "created": 0.0,
                "status": "failed", "step": "", "error": None, "problem": None, "questions": [], "answers": {},
                "versions": [], "current": None, "reference": False, "task": "plan"}

    # ── Reading ───────────────────────────────────────────────────────

    def folder(self, job_id: str) -> Path:
        if not ID_PATTERN.match(job_id) or job_id not in self._jobs:
            raise JobError("That build no longer exists.", 404)
        return self.root / job_id

    def check_owner(self, job_id: str, owner: str) -> None:
        """Someone else's build looks the same as one that doesn't exist."""
        with self._lock:
            self.folder(job_id)
            if self._jobs[job_id]["owner"] != owner:
                raise JobError("That build no longer exists.", 404)

    def get(self, job_id: str) -> dict:
        with self._lock:
            self.folder(job_id)
            job = json.loads(json.dumps(self._jobs[job_id]))
            del job["owner"]
            job.pop("step_before", None)
            live = self._live.get(job_id)
            job["live"] = live.summary() if live else None
            job["step"] = (live.step if live else "") or job["step"]
            return job

    def live(self, job_id: str, live_id: str) -> LivePage:
        with self._lock:
            page = self._live.get(job_id)
            if not page or page.id != live_id:
                raise JobError("This page is no longer being written.", 404)
            return page

    def all(self, owner: str = LOCAL_OWNER) -> list[dict]:
        with self._lock:
            jobs = sorted((j for j in self._jobs.values() if j["owner"] == owner), key=lambda j: j["created"], reverse=True)
            return [{k: j[k] for k in ("id", "title", "mode", "status", "created", "current")} for j in jobs]

    def html(self, job_id: str, number: Optional[int] = None) -> str:
        job = self.get(job_id)
        number = job["current"] if number is None else number
        if number is None or not 0 <= number < len(job["versions"]):
            raise JobError("That version doesn't exist.", 404)
        return (self.folder(job_id) / f"v{number}.html").read_text(encoding="utf-8")

    def pictures(self, job_id: str) -> dict[str, bytes]:
        return {path.stem: path.read_bytes() for path in self.folder(job_id).glob("picture-*.jpg")}

    def page(self, job_id: str, number: int) -> str:
        """The page with its pictures built in, ready to show."""
        return show_pictures(self.html(job_id, number), self.pictures(job_id))

    def busy(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job["status"] in BUSY)

    # ── Actions ───────────────────────────────────────────────────────

    def _remove_old(self) -> None:
        """On a shared server, delete builds after a while so the disk can't fill up for good."""
        if not self._keep_days or time.time() - self._cleaned_at < 3600:
            return
        self._cleaned_at = time.time()
        with self._lock:
            limit = time.time() - self._keep_days * 86400
            for job_id in [j["id"] for j in self._jobs.values() if j["created"] < limit and j["status"] not in BUSY]:
                self.delete(job_id)

    def _check_room(self, owner: str, visitor: str = "") -> None:
        self._remove_old()
        with self._lock:
            busy = [job for job in self._jobs.values() if job["status"] in BUSY]
            active = [job["owner"] for job in busy]
            same_visitor = sum(1 for job in busy if visitor and self._visitors.get(job["id"]) == visitor)
            saved = sum(1 for job in self._jobs.values() if job["owner"] == owner)
        if saved >= MAX_SAVED_EACH:
            raise JobError("You have too many saved websites. Delete some first.", 409)
        # Clearing cookies makes a new owner, so the address counts too. It gets more room, as people share networks.
        if active.count(owner) >= MAX_ACTIVE_EACH or same_visitor >= 2 * MAX_ACTIVE_EACH:
            raise JobError(f"You already have {MAX_ACTIVE_EACH} builds running. Wait for one to finish.", 429)
        if len(active) >= MAX_ACTIVE:
            raise JobError("Too many builds are running. Try again in a few minutes.", 503)
        if MAX_SAVED_BYTES and sum(f.stat().st_size for f in self.root.glob("*/*")) > MAX_SAVED_BYTES:
            raise JobError("V1 is full right now. Try again tomorrow.", 507)
        if shutil.disk_usage(self.root).free < MIN_FREE_BYTES:
            raise JobError("There isn't enough disk space for another build.", 507)

    def create(self, key: str, prompt: str = "", video: Optional[Path] = None, owner: str = LOCAL_OWNER,
               visitor: str = "") -> dict:
        if not video and not prompt.strip():
            raise JobError("Describe a website or add a recording.")
        self._check_room(owner, visitor)
        job_id = secrets.token_hex(6)
        folder = self.root / job_id
        folder.mkdir()
        try:
            if video:
                convert_video(video, folder / "video.mp4")
            job = {**self._blank(), "id": job_id, "owner": owner, "mode": "video" if video else "prompt",
                   "prompt": prompt.strip(), "title": "Website from recording" if video else prompt.strip()[:60],
                   "created": time.time(), "status": "queued", "task": "video" if video else "plan"}
            with self._lock:
                # Checked again, because converting takes long enough for other builds to start.
                self._check_room(owner, visitor)
                self._update(job)
                self._jobs[job_id] = job
                self._visitors[job_id] = visitor
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self._start(job, key)
        return self.get(job_id)

    def answer(self, job_id: str, key: str, answers: dict[str, str]) -> dict:
        known = {question["id"] for question in self.get(job_id)["questions"]}
        answers = {k: v[:MAX_ANSWER] for k, v in answers.items() if k in known}
        job = self._claim(job_id, ("asking",), "This build isn't waiting for answers.",
                          task="build", answers=answers)
        self._start(job, key)
        return self.get(job_id)

    def ask_change(self, job_id: str, key: str, instruction: str) -> dict:
        if not instruction.strip():
            raise JobError("Describe what to change.")
        if self.get(job_id)["current"] is None:
            raise JobError("There is no version to change yet.", 409)
        if len(self.get(job_id)["versions"]) >= MAX_VERSIONS:
            raise JobError("This website has too many versions. Start a new one.", 409)
        job = self._claim(job_id, ("done",), "Wait for the current build to finish.",
                          task="change", instruction=instruction.strip())
        self._start(job, key)
        return self.get(job_id)

    def retry(self, job_id: str, key: str) -> dict:
        """Run the unfinished work again. A rebuild continues from its best version."""
        if self.get(job_id)["error"] is None:
            raise JobError("This build doesn't need a retry.", 409)
        job = self._claim(job_id, ("failed", "done"), "This build is already running.")
        self._start(job, key)
        return self.get(job_id)

    def stop(self, job_id: str) -> dict:
        with self._lock:
            self.folder(job_id)
            job = self._jobs[job_id]
            if job["status"] in BUSY:
                # The run may be waiting on Gemini. It notices later and its result is ignored.
                self._runs[job_id] = self._runs.get(job_id, 0) + 1
                self._end(job, "You stopped this build.")
        return self.get(job_id)

    def choose(self, job_id: str, number: int) -> dict:
        self.html(job_id, number)
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] in BUSY:
                raise JobError("Wait for the current build to finish.", 409)
            self._update(job, current=number)
        return self.get(job_id)

    def delete(self, job_id: str) -> None:
        with self._lock:
            folder = self.folder(job_id)
            if self._jobs[job_id]["status"] in BUSY:
                raise JobError("Stop this build before deleting it.", 409)
            del self._jobs[job_id]
            self._runs.pop(job_id, None)
            self._visitors.pop(job_id, None)
            shutil.rmtree(folder, ignore_errors=True)

    # ── Running ───────────────────────────────────────────────────────

    def _claim(self, job_id: str, allowed: tuple, message: str, **changes) -> dict:
        with self._lock:
            self.folder(job_id)
            job = self._jobs[job_id]
            if job["status"] not in allowed:
                raise JobError(message, 409)
            self._check_room(job["owner"], self._visitors.get(job_id, ""))
            self._update(job, status="queued", step="", error=None, problem=None, **changes)
            return job

    def _update(self, job: dict, **changes) -> None:
        with self._lock:
            job.update(changes)
            path = self.root / job["id"] / "job.json"
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(job, indent=2), encoding="utf-8")
            temporary.replace(path)

    def _start(self, job: dict, key: str) -> None:
        # The key is only held in memory while the build runs. It is never written to disk.
        with self._lock:
            run = self._runs[job["id"]] = self._runs.get(job["id"], 0) + 1
        self._pool.submit(self._run, job, key, run)

    def _current(self, job: dict, run: int) -> bool:
        return self._jobs.get(job["id"]) is job and self._runs.get(job["id"]) == run

    def _progress(self, job: dict, run: int, **changes) -> None:
        """Save progress, unless this run was stopped or its build deleted."""
        with self._lock:
            if not self._current(job, run):
                raise Stopped
            if changes:
                self._update(job, **changes)

    def _run(self, job: dict, key: str, run: int) -> None:
        try:
            self._progress(job, run, status="running")
            client = self._client(key)
            client.check_stop = lambda: self._progress(job, run)
            client.on_wait = lambda waiting: self._show_wait(job, run, waiting)
            client.on_thought = lambda title: self._show_thought(job, run, title)
            finished = getattr(self, f"_task_{job['task']}")(job, client, run)
            with self._lock:
                self._progress(job, run, status=finished or "done", step="")
                self._stop_live(job)
        except Stopped:
            pass
        except GeminiClientError as error:
            logger.warning("Build %s stopped: %s", job["id"], str(error).replace(key, "[key hidden]"))
            self._end(job, error.shown, {KeyRejected: "key", LimitReached: "limit"}.get(type(error)), run)
        except JobError as error:
            self._end(job, str(error), run=run)
        except Exception as error:
            if self._current(job, run):
                logger.error("Build %s failed: %s", job["id"], type(error).__name__,
                             exc_info=None if key in str(error) else error)
            self._end(job, "Something went wrong.", run=run)

    def _show_wait(self, job: dict, run: int, waiting: bool) -> None:
        note = "Gemini is busy, trying again soon"
        if waiting:
            with self._lock:
                self._progress(job, run)
                self._stop_live(job)
        if waiting and job["step"] != note:
            self._progress(job, run, step=note, step_before=job["step"])
        elif not waiting:
            self._progress(job, run, step=job.get("step_before") or "")

    def _show_thought(self, job: dict, run: int, title: str) -> None:
        with self._lock:
            self._progress(job, run)
            if page := self._live.get(job["id"]):
                page.thought = title

    def _end(self, job: dict, message: str, problem: Optional[str] = None, run: Optional[int] = None) -> None:
        """Finish after a problem. Versions already made stay usable."""
        with self._lock:
            if run is not None and not self._current(job, run):
                return
            self._stop_live(job)
            try:
                self._update(job, status="done" if job["versions"] else "failed", step="", error=message, problem=problem)
            except OSError:  # Such as a full disk. The build has already ended in memory, so it can't get stuck.
                logger.error("Could not save build %s", job["id"])

    def _stop_live(self, job: dict) -> None:
        page = self._live.pop(job["id"], None)
        if page:
            page.close()

    def _watch(self, job: dict, run: int) -> Callable:
        def watch(layout: Optional[Layout], pictures: dict[str, bytes]) -> Callable[[Optional[str]], None]:
            def on_text(text: Optional[str]) -> None:
                with self._lock:
                    self._progress(job, run)
                    if text is None:
                        page = self._live.get(job["id"])
                        if page and page.pieces:
                            self._progress(job, run, step="Gemini stopped halfway, starting again")
                        self._stop_live(job)
                        self._live[job["id"]] = LivePage(layout, pictures)
                    page = self._live[job["id"]]
                page.add(text or "")
            return on_text
        return watch

    def _hooks(self, job: dict, run: int) -> dict:
        folder = self.root / job["id"]

        def save(version: Version) -> None:
            picture = io.BytesIO()
            version.image.save(picture, "PNG")
            with self._lock:
                self._progress(job, run)
                number = len(job["versions"])
                (folder / f"v{number}.html").write_text(version.html, encoding="utf-8")
                (folder / f"v{number}.png").write_bytes(picture.getvalue())
                entry = {"number": number, "label": version.label, "model": version.model,
                         "score": version.match["score"] if version.match else None,
                         "parts": version.match["parts"] if version.match else None}
                versions = [*job["versions"], entry]
                current = number
                if job["task"] == "video":
                    current = max(versions, key=lambda v: v["score"] or 0)["number"]
                self._progress(job, run, versions=versions, current=current)
                self._stop_live(job)

        return {"step": lambda text: self._progress(job, run, step=text), "save": save}

    def _task_video(self, job: dict, client: GeminiClient, run: int) -> None:
        folder = self.root / job["id"]
        plan = folder / "plan.json"

        def save_reference(image: Image.Image) -> None:
            self._progress(job, run)
            image.save(folder / "reference.png")
            self._progress(job, run, reference=True)

        def save_pictures(pictures: dict[str, bytes]) -> None:
            self._progress(job, run)
            for name, data in pictures.items():
                (folder / f"{name}.jpg").write_bytes(data)

        hooks = self._hooks(job, run)
        if job["versions"] and plan.exists():
            continue_video(client, json.loads(plan.read_text(encoding="utf-8")), self.html(job["id"]),
                           Image.open(folder / "reference.png").convert("RGB"), self.pictures(job["id"]),
                           done=len(job["versions"]) - 1, **hooks)
        else:
            rebuild_video(client, str(folder / "video.mp4"), save_reference=save_reference, save_pictures=save_pictures,
                          save_plan=lambda data: plan.write_text(json.dumps(data), encoding="utf-8"),
                          set_title=lambda title: self._progress(job, run, title=title),
                          watch=self._watch(job, run), **hooks)
        if job["prompt"]:
            # Match the recording first, then apply what the person asked for on top.
            self._progress(job, run, task="change", instruction=job["prompt"])
            self._task_change(job, client, run)

    def _task_plan(self, job: dict, client: GeminiClient, run: int) -> Optional[str]:
        self._progress(job, run, step="Reading your idea")
        plan = plan_prompt(client, job["prompt"])
        self._progress(job, run, title=plan["title"] or job["title"], questions=plan["questions"])
        if plan["questions"]:
            return "asking"
        self._progress(job, run, task="build")
        return self._task_build(job, client, run)

    def _task_build(self, job: dict, client: GeminiClient, run: int) -> None:
        answers = [(q["question"], job["answers"][q["id"]]) for q in job["questions"] if job["answers"].get(q["id"])]
        first = self.html(job["id"], 0) if job["versions"] else None
        build_prompt(client, job["prompt"], answers, first=first, watch=self._watch(job, run),
                     **self._hooks(job, run))

    def _task_change(self, job: dict, client: GeminiClient, run: int) -> None:
        change(client, self.html(job["id"]), job["instruction"], pictures=self.pictures(job["id"]),
               **self._hooks(job, run))
