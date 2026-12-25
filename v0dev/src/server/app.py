"""API for the web app. Run: python -m src.server.app

By default it serves one person on their own computer. Set APP_ORIGIN=https://your-site to serve
many people: each browser then gets a private cookie and only sees its own builds.
Set BUILDER_SECRET too when the web app runs elsewhere, such as on Vercel. Then only that web app gets in.
"""
import asyncio
import hashlib
import hmac
import io
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from contextlib import nullcontext
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from src.rebuild.parts import show_pictures
from src.server.errors import JobError
from src.server.jobs import LOCAL_OWNER, JobStore
from src.server.limits import RateLimit, Slots
from src.vision.gemini_client import GeminiClient, KeyRejected, ModelsBusy

ROOT = Path(__file__).resolve().parents[2]
MAX_UPLOAD = 200 * 1024 * 1024
MAX_BODY = 100_000
# Seconds a request may take in all, including sending its body. Slow senders are cut off.
UPLOAD_SECONDS = 480
POST_SECONDS = 40
KEEP_DAYS = int(os.environ.get("KEEP_DAYS", 30))
# A builder that only runs on demand asks to be put to sleep after this long without visitors.
IDLE_SECONDS = 180
# How long a browser has to start sending its recording, and how many may be waiting at once.
TICKET_SECONDS = 600
MAX_TICKETS = 5000
LIVE_PAUSE = 0.2
LIVE_QUIET_SECONDS = 10
LOCAL = {"localhost", "127.0.0.1"}
COOKIE = "__Host-v0dev"
KEY_PATTERN = re.compile(r"[A-Za-z0-9._-]{20,200}")
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
# Generated pages are untrusted: no scripts, no forms, and nothing loaded from elsewhere.
PAGE_POLICY = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'")
PAGE_HEADERS = {"Content-Security-Policy": f"sandbox allow-popups; {PAGE_POLICY}; frame-ancestors 'self'"}
DOWNLOAD_POLICY = PAGE_POLICY.replace("img-src data:", "img-src 'self' data: file:")


class Answers(BaseModel):
    answers: dict[str, str] = Field(default={}, max_length=20)


class Change(BaseModel):
    instruction: str = Field(max_length=2000)


class Choice(BaseModel):
    number: int


class KeyMissing(JobError):
    def __init__(self):
        super().__init__("Add your Gemini key first.", 401)


def gemini_key(request: Request) -> str:
    key = request.headers.get("x-gemini-key", "").strip()
    if not KEY_PATTERN.fullmatch(key):
        raise KeyMissing()
    return key


def protected(html: str) -> str:
    """A downloaded page has no server to protect it, so the rules go first inside the file."""
    body = re.sub(r"^\s*<!doctype[^>]*>", "", html, count=1, flags=re.I)
    return f'<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{DOWNLOAD_POLICY}">{body}'


class Tickets:
    """One-use passes that let a browser send its recording straight here, not through the web app's host."""

    def __init__(self):
        self._open: dict[str, tuple[str, str, float]] = {}

    def give(self, owner: str, visitor: str) -> str:
        now = time.monotonic()
        self._open = {k: v for k, v in self._open.items() if v[2] > now}
        if len(self._open) >= MAX_TICKETS:
            raise JobError("Too many people are starting builds. Try again in a minute.", 503)
        ticket = secrets.token_urlsafe(32)
        self._open[ticket] = (owner, visitor, now + TICKET_SECONDS)
        return ticket

    def use(self, ticket: str) -> Optional[tuple[str, str]]:
        owner, visitor, until = self._open.pop(ticket, ("", "", 0.0))
        return (owner, visitor) if until > time.monotonic() else None


def create_app(store: JobStore, site: str = "", client: Callable[[str], GeminiClient] = GeminiClient,
               secret: str = "") -> FastAPI:
    if site and not re.fullmatch(r"https://[a-z0-9.-]+", site):
        raise ValueError("APP_ORIGIN must look like https://example.com")
    if secret and (not site or len(secret) < 32):
        raise ValueError("BUILDER_SECRET needs at least 32 characters, and APP_ORIGIN")
    tickets = Tickets()
    started = time.monotonic()
    app_state = {"open": 0, "seen": started}
    hosts = LOCAL | ({urlparse(site).hostname} if site else set())
    # An open build page asks for news about 40 times a minute, and a full home page loads up to 200 pictures.
    reads, writes = RateLimit(per_minute=1200, burst=400), RateLimit(per_minute=40, burst=20)
    uploads = Slots(8, 2, "Too many recordings are being sent right now. Try again in a minute.")
    key_checks = Slots(8, 2, "Too many keys are being checked right now. Try again in a moment.")
    # Browsers open at most six connections to one address, so live pages must leave some for the app itself.
    live_views = Slots(100, 4, "This page is already open in too many tabs.")
    app = FastAPI(title="v0dev", docs_url=None, redoc_url=None, openapi_url=None)

    def refuse(message: str, status: int) -> JSONResponse:
        return JSONResponse({"error": message}, status)

    async def direct(request: Request, call_next):
        """A recording sent straight from the web app's page. The ticket stands in for the cookie and the secret."""
        if request.headers.get("origin") != site:
            return refuse("Not allowed.", 403)
        if request.method == "OPTIONS":
            response = Response(status_code=204, headers={
                "Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "x-ticket, x-gemini-key",
                "Access-Control-Max-Age": "600"})
        elif holder := tickets.use(request.headers.get("x-ticket", "")):
            request.state.owner, request.state.visitor = holder
            response = await handle(request, call_next)
        else:
            response = refuse("Your upload took too long to start. Try again.", 403)
        response.headers["Access-Control-Allow-Origin"] = site
        response.headers["Vary"] = "Origin"
        return response

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path == "/health" and request.method == "GET":
            return JSONResponse({"ok": True, "busy": store.busy() + app_state["open"], "seconds": round(time.monotonic() - started)})
        app_state["open"] += 1
        try:
            return await admit(request, call_next)
        finally:
            app_state["open"] -= 1
            app_state["seen"] = time.monotonic()

    async def admit(request: Request, call_next):
        given = request.headers.get("x-builder-secret", "")
        trusted = bool(secret) and hmac.compare_digest(given.encode(), secret.encode())
        if secret and not trusted:
            if request.url.path == "/api/jobs" and request.method in ("POST", "OPTIONS"):
                return await direct(request, call_next)
            return refuse("Not allowed.", 403)
        origin = request.headers.get("origin")
        # Stops other websites open in the same browser from using this API.
        if ((request.url.hostname not in hosts and not trusted) or (origin and urlparse(origin).hostname not in hosts)
                or request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin")):
            return refuse("Not allowed.", 403)
        visitor = request.client.host if request.client else ""
        if trusted:
            visitor = request.headers.get("x-visitor", "")[:64]
        elif site:
            # The HTTPS proxy adds the real address last. Anything before it could be made up by the visitor.
            visitor = request.headers.get("x-forwarded-for", visitor).split(",")[-1].strip()[:64]
        request.state.visitor = visitor
        token, known = "", True
        request.state.owner = LOCAL_OWNER
        if site:
            token = request.cookies.get(COOKIE, "")
            known = bool(TOKEN_PATTERN.fullmatch(token))
            token = token if known else secrets.token_urlsafe(32)
            request.state.owner = hashlib.sha256(token.encode()).hexdigest()
        response = await handle(request, call_next)
        if not known and response.status_code < 400:
            response.set_cookie(COOKIE, token, max_age=31_536_000, path="/", secure=True, httponly=True, samesite="lax")
        return response

    async def handle(request: Request, call_next):
        """Applies the limits. The owner and the visitor are already known here."""
        visitor = request.state.visitor
        if not (reads if request.method == "GET" else writes).allow(visitor):
            return JSONResponse({"error": "Too many requests. Wait a moment and try again."}, 429, {"Retry-After": "10"})
        upload = False
        if request.method == "POST":
            size = request.headers.get("content-length", "")
            if not size.isdigit():
                return refuse("The request has no size.", 411)
            upload = request.url.path == "/api/jobs"
            if int(size) > (MAX_UPLOAD + MAX_BODY if upload else MAX_BODY):
                return refuse("That video is over 200 MB. Try a shorter one." if upload else "That's too long.", 413)
        try:
            with uploads.hold(visitor) if upload and int(size) > MAX_BODY else nullcontext():
                async with asyncio.timeout(UPLOAD_SECONDS if upload else POST_SECONDS):
                    response = await call_next(request)
        except JobError as error:
            return refuse(str(error), error.status)
        except TimeoutError:
            return refuse("That took too long. Check your connection and try again.", 408)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(JobError)
    async def job_error(_: Request, error: JobError):
        return JSONResponse({"error": str(error), "problem": "key" if isinstance(error, KeyMissing) else None}, error.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, __: RequestValidationError):
        return refuse("That request isn't valid.", 422)

    @app.post("/api/key")
    def check_key(request: Request, key: str = Depends(gemini_key)):
        try:
            with key_checks.hold(request.state.visitor):
                client(key).check_key()
        except KeyRejected as error:
            raise JobError(error.shown, 400) from None
        except ModelsBusy:
            raise JobError("Can't reach Gemini to check the key. Try again.", 503) from None
        return {"ok": True}

    @app.post("/api/tickets")
    def give_ticket(request: Request):
        return {"ticket": tickets.give(request.state.owner, request.state.visitor)}

    @app.get("/api/jobs")
    def list_jobs(request: Request):
        return store.all(request.state.owner)

    @app.post("/api/jobs")
    def create_job(request: Request, key: str = Depends(gemini_key), prompt: str = Form("", max_length=5000),
                   video: UploadFile = File(None)):
        who = {"owner": request.state.owner, "visitor": request.state.visitor}
        if video is None:
            return store.create(key, prompt=prompt, **who)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "upload"
            with path.open("wb") as target:
                shutil.copyfileobj(video.file, target)
            if path.stat().st_size > MAX_UPLOAD:
                raise JobError("That video is over 200 MB. Try a shorter one.", 413)
            return store.create(key, prompt=prompt, video=path, **who)

    def owned(job_id: str, request: Request) -> None:
        store.check_owner(job_id, request.state.owner)

    # Every route below is for one build, and only its owner gets through.
    job = APIRouter(prefix="/api/jobs/{job_id}", dependencies=[Depends(owned)])

    @job.get("")
    def get_job(job_id: str):
        return store.get(job_id)

    @job.delete("")
    def delete_job(job_id: str):
        store.delete(job_id)
        return {"ok": True}

    @job.post("/answers")
    def answer(job_id: str, body: Answers, key: str = Depends(gemini_key)):
        return store.answer(job_id, key, body.answers)

    @job.post("/change")
    def change(job_id: str, body: Change, key: str = Depends(gemini_key)):
        return store.ask_change(job_id, key, body.instruction)

    @job.post("/choose")
    def choose(job_id: str, body: Choice):
        return store.choose(job_id, body.number)

    @job.post("/retry")
    def retry(job_id: str, key: str = Depends(gemini_key)):
        return store.retry(job_id, key)

    @job.post("/stop")
    def stop(job_id: str):
        return store.stop(job_id)

    @job.get("/page/{number}")
    def page(job_id: str, number: int):
        return Response(store.page(job_id, number), media_type="text/html", headers=PAGE_HEADERS)

    @job.get("/live/{live_id}")
    async def live(job_id: str, live_id: str, request: Request):
        """The page while it is written, as one long reply that the browser draws as it arrives."""
        page = store.live(job_id, live_id)

        async def pieces():
            try:
                with live_views.hold(request.state.owner):
                    sent, quiet = 0, 0.0
                    while True:
                        finished = page.finished  # Read before the pieces, so the last one is never missed.
                        if new := page.pieces[sent:]:
                            sent, quiet = sent + len(new), 0.0
                            yield "".join(new)
                        elif finished:
                            return
                        elif quiet >= LIVE_QUIET_SECONDS:
                            quiet = 0.0
                            yield "\n"  # Shows the connection is alive, and notices when the viewer has left.
                        await asyncio.sleep(LIVE_PAUSE)
                        quiet += LIVE_PAUSE
            except JobError as error:
                yield str(error)

        # no-transform stops proxies from compressing it, which would hold pieces back.
        return StreamingResponse(pieces(), media_type="text/html",
                                 headers={**PAGE_HEADERS, "Cache-Control": "no-store, no-transform"})

    @job.get("/image/{name}")
    def image(job_id: str, name: str):
        path = store.folder(job_id) / f"{name}.png"
        if not re.fullmatch(r"reference|v\d{1,4}", name) or not path.exists():
            raise JobError("That image doesn't exist.", 404)
        return FileResponse(path, headers={"Cache-Control": "private, no-cache"})

    @job.get("/download")
    def download(job_id: str, version: Optional[int] = None):
        html, pictures = store.html(job_id, version), store.pictures(job_id)
        name = re.sub(r"[^a-z0-9]+", "-", store.get(job_id)["title"].lower()).strip("-") or "website"
        page = protected(show_pictures(html, pictures, folder="images"))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f"{name}/index.html", page)
            for picture, data in pictures.items():
                if f"images/{picture}.jpg" in page:
                    archive.writestr(f"{name}/images/{picture}.jpg", data)
        return Response(buffer.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})

    app.include_router(job)
    app.state.is_idle = lambda: (not store.busy() and not app_state["open"]
                                 and time.monotonic() - app_state["seen"] > IDLE_SECONDS)
    return app


def sleep_when_idle(is_idle: Callable[[], bool], site: str, secret: str) -> None:
    """Ask the web app to stop this machine once nobody needs it, so free hours aren't used up."""
    while True:
        time.sleep(15)
        if is_idle():
            try:
                httpx.post(f"{site}/api/sleep", headers={"X-Builder-Secret": secret}, timeout=60)
            except httpx.HTTPError as error:
                logging.warning("Could not go to sleep: %s", type(error).__name__)
            time.sleep(45)


def server_options() -> dict:
    """Turn away extra connections instead of slowing down for everyone."""
    return {"limit_concurrency": 500, "timeout_keep_alive": 10, "h11_max_incomplete_event_size": 32_768,
            # Open live pages must not hold up a restart.
            "timeout_graceful_shutdown": 5}


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    site_address = os.environ.get("APP_ORIGIN", "").rstrip("/")
    # Builds on your own computer are kept until you delete them.
    folder = Path(os.environ.get("DATA_DIR") or ROOT / "data") / "jobs"
    builds = JobStore(folder, keep_days=KEEP_DAYS if site_address else None)
    shared_secret = os.environ.get("BUILDER_SECRET", "")
    address = os.environ.get("HOST", "127.0.0.1")
    if address not in LOCAL and not shared_secret:
        raise SystemExit("Set BUILDER_SECRET and APP_ORIGIN before opening the builder to other computers.")
    web = create_app(builds, site=site_address, secret=shared_secret)
    if os.environ.get("SLEEP_WHEN_IDLE") and shared_secret:
        threading.Thread(target=sleep_when_idle, args=(web.state.is_idle, site_address, shared_secret), daemon=True).start()
    uvicorn.run(web, host=address,
                port=int(os.environ.get("PORT") or os.environ.get("API_PORT") or 8787), **server_options())
