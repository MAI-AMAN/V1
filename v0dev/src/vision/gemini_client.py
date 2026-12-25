from __future__ import annotations

"""
Gemini Vision Client

Uploads a video to the Gemini File API and runs structured analysis
to extract website observations.

Workflow:
    1. upload_video()   — upload file, wait until ACTIVE
    2. analyze_video()  — send prompt + file ref, get JSON back
    3. delete_video()   — clean up remote file (optional)
"""

import hashlib
import os
import time
import json
import logging
import re
from contextlib import closing
from typing import Callable, Optional
from pathlib import Path

import httpx
from google import genai
from google.genai import errors, types

try:
    from dotenv import load_dotenv
    # Walk up from this file's location to find a .env file
    _env_path = Path(__file__).resolve().parents[2] / ".env"
    load_dotenv(dotenv_path=_env_path)
except ImportError:
    pass  # python-dotenv not installed; rely on shell environment

File = types.File

CONNECTION_ERRORS: tuple = (httpx.TransportError,)
try:  # Newer versions of the Gemini library use this instead.
    import httpx2
    CONNECTION_ERRORS += (httpx2.TransportError,)
except ImportError:
    pass

logger = logging.getLogger(__name__)


class GeminiClientError(Exception):
    """Raised when Gemini API interaction fails. `shown` is safe to show to people."""
    shown = "Gemini couldn't finish this. Try again."


class KeyRejected(GeminiClientError):
    shown = "Gemini didn't accept your key."


class LimitReached(GeminiClientError):
    shown = "Your Gemini key has reached its limit for now."


class ModelsBusy(GeminiClientError):
    shown = "Gemini is busy right now."


class OutOfTime(GeminiClientError):
    """The time set aside for a request ran out."""


class _Broken(Exception):
    """A reply that stopped halfway, so another model should try."""


class GeminiClient:
    """
    Thin wrapper around the Gemini generative AI SDK for video analysis.

    Args:
        api_key: Gemini API key. Falls back to GEMINI_API_KEY env var.
        model:   Model name. See DEFAULT_MODEL.
        poll_interval: Seconds between file-state polling attempts.
        max_wait:      Maximum seconds to wait for file processing.
    """

    DEFAULT_MODEL = "gemini-4-helium"
    # Tried in order when the chosen model is busy, over quota or retired.
    # A model that just worked is tried first, instead of waiting on a busy one again.
    REMEMBER_SECONDS = 600
    # Pauses between rounds when every model is busy. Busy spells often pass within a few minutes.
    WAITS = (20, 45, 90)
    SHORT_WAITS = (10, 20)
    # Kept apart for each key, because limits differ. Only a fingerprint of the key is stored.
    _recent: dict = {}
    RETRY_CODES = (404, 429, 500, 503, 504)
    # Simple questions go to the fast models first and give up on a slow one sooner.
    # The lite model answers in seconds and has its own daily limit, which leaves the others for writing pages.
    QUICK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash")
    QUICK_SECONDS = 45
    # Gemini refuses a time limit under 10 seconds.
    LEAST_SECONDS = 10
    # The longest a reply may keep arriving.
    STREAM_SECONDS = 600
    FALLBACK_MODELS = ("gemini-4-helium", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash")
    # Writes simpler pages, so it is only used when the others are used up, or still busy after waiting.
    LAST_RESORT = "gemini-3.5-flash-lite"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        poll_interval: int = 5,
        max_wait: int = 300,
    ):
        resolved_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not resolved_key:
            raise GeminiClientError(
                "Gemini API key not provided. "
                "Set GEMINI_API_KEY environment variable or pass api_key=..."
            )

        self.api_key = self._key = resolved_key
        self._fingerprint = hashlib.sha256(resolved_key.encode()).hexdigest()
        self._api = genai.Client(
            api_key=resolved_key, http_options=types.HttpOptions(
                timeout=300_000,
                # generate() already moves on to another model, so the library must not retry too.
                retry_options=types.HttpRetryOptions(attempts=1),
            )
        )
        self.model_name = model
        self.poll_interval = poll_interval
        self.max_wait = max_wait
        self.last_model: Optional[str] = None
        # Raises when the person has stopped the build, so a busy Gemini can't hold it.
        self.check_stop: Callable[[], None] = lambda: None
        # Called with True when waiting for a busy Gemini, and False when trying again.
        self.on_wait: Callable[[bool], None] = lambda waiting: None
        # Called with a short title of what the model is thinking about, before it writes a streamed reply.
        self.on_thought: Callable[[str], None] = lambda title: None

    def generate(self, parts, temperature: float = 0.2, json_output: bool = True, quick: bool = False,
                 on_text: Optional[Callable[[Optional[str]], None]] = None, until: Optional[float] = None) -> str:
        """Send one request, moving to the next model if one is unavailable.

        `on_text` gets the reply as it is written, and None whenever a model starts from nothing.
        `until` is a time.monotonic() moment to give up at, for work that is nice to have but not worth waiting for.
        """
        config = types.GenerateContentConfig(
            temperature=temperature,
            response_mime_type="application/json" if json_output else "text/plain",
            http_options=types.HttpOptions(timeout=self.QUICK_SECONDS * 1000) if quick else None,
        )
        limit = self.QUICK_SECONDS if quick else 300
        name, worked_at = GeminiClient._recent.get(self._fingerprint, ("", 0.0))
        first = [name] if self.last_model is None and time.time() - worked_at < self.REMEMBER_SECONDS else []
        models = dict.fromkeys([*(self.QUICK_MODELS if quick else first), self.model_name, *self.FALLBACK_MODELS])
        problem = ""
        used_up: set[str] = set()  # Models whose limit for the day is reached. Asking them again is pointless.
        everyone = dict.fromkeys([*models, self.LAST_RESORT])
        for turn, wait in enumerate((*(self.SHORT_WAITS if until else self.WAITS), None)):
            for name in everyone:
                if name in used_up:
                    continue
                if name == self.LAST_RESORT and name not in models:
                    # With some models used up, the few that are left get one more chance, not minutes of waiting.
                    if not (wait is None or used_up.issuperset(models) or (used_up and turn)):
                        continue
                self.check_stop()
                if until:
                    left = int(until - time.monotonic())
                    if left < self.LEAST_SECONDS:
                        raise OutOfTime(f"No time left. Last problem: {problem}")
                    config.http_options = types.HttpOptions(timeout=min(left, limit) * 1000)
                # Without being asked to, the lite model doesn't think at all and misses things.
                config.thinking_config = types.ThinkingConfig(
                    thinking_level="medium" if quick else "high") if name.endswith("-lite") else None
                try:
                    if on_text:
                        text = self._stream(name, parts, config, on_text)
                    else:
                        text = self._api.models.generate_content(model=name, contents=parts, config=config).text
                except errors.APIError as e:
                    if e.code in (401, 403) or (e.code == 400 and "api key" in str(e).lower()):
                        raise KeyRejected(self._safe(e)) from None
                    # A limit per minute passes by itself. Only the limit per day means the key is used up.
                    if e.code == 429 and ("PerMinute" not in str(e) or "PerDay" in str(e)):
                        used_up.add(name)
                    if e.code not in self.RETRY_CODES:
                        raise GeminiClientError(self._safe(e)) from None
                    problem = f"{name}: {self._safe(e)}"
                except (*CONNECTION_ERRORS, errors.UnknownApiResponseError, _Broken) as e:
                    problem = f"{name}: {type(e).__name__}"
                else:
                    if text:
                        if not quick:
                            # Stay with a model that works, so versions stay comparable.
                            self.last_model = name
                            if name != self.LAST_RESORT:
                                self.model_name = name
                                self._remember(name)
                        return text
                    problem = f"{name}: empty response"
                logger.warning("Model unavailable, trying the next one. %s", problem[:200])
            # A used-up key won't recover in minutes, so don't keep the person waiting.
            if wait is None or used_up.issuperset(everyone):
                break
            self.on_wait(True)
            for _ in range(wait):
                self.check_stop()
                time.sleep(1)
            self.on_wait(False)
        raise (LimitReached if used_up.issuperset(everyone) else ModelsBusy)(f"No model was available. Last problem: {problem}")

    def _stream(self, model: str, parts, config, on_text: Callable[[Optional[str]], None]) -> str:
        """One reply, passed on piece by piece while it is written."""
        level = config.thinking_config.thinking_level if config.thinking_config else None
        thinking = config.model_copy(update={"thinking_config": types.ThinkingConfig(include_thoughts=True, thinking_level=level)})
        try:
            return self._read_stream(model, parts, thinking, on_text)
        except errors.APIError as e:
            if e.code != 400 or "think" not in str(e).lower():
                raise
        return self._read_stream(model, parts, config, on_text)  # This model can't share its thinking.

    def _read_stream(self, model: str, parts, config, on_text: Callable[[Optional[str]], None]) -> str:
        on_text(None)
        pieces, finished, started = [], False, time.monotonic()
        with closing(self._api.models.generate_content_stream(model=model, contents=parts, config=config)) as chunks:
            for chunk in chunks:
                self.check_stop()
                for candidate in (chunk.candidates or [])[:1]:
                    for part in (candidate.content and candidate.content.parts) or []:
                        if not part.text:
                            continue
                        if not part.thought:
                            pieces.append(part.text)
                            on_text(part.text)
                        elif title := re.search(r"\*\*([^*\n]{3,80})\*\*", part.text):
                            self.on_thought(title[1].strip())
                finished = finished or any(c.finish_reason for c in chunk.candidates or [])
                if time.monotonic() - started > self.STREAM_SECONDS:
                    raise _Broken
        if pieces and not finished:  # The connection closed early without an error.
            raise _Broken
        return "".join(pieces)

    def check_key(self) -> None:
        """Raise KeyRejected if Gemini does not accept the key. Uses no generation quota."""
        try:
            # Someone is waiting on screen, so give up quickly.
            next(iter(self._api.models.list(config={"page_size": 1, "http_options": {"timeout": 15_000}})), None)
        except errors.APIError as e:
            if e.code in (400, 401, 403):
                raise KeyRejected(self._safe(e)) from None
            raise ModelsBusy(self._safe(e)) from None
        except CONNECTION_ERRORS as e:
            raise ModelsBusy(type(e).__name__) from None

    def _remember(self, model: str) -> None:
        now = time.time()
        recent = {k: v for k, v in GeminiClient._recent.items() if now - v[1] < self.REMEMBER_SECONDS}
        GeminiClient._recent = {**recent, self._fingerprint: (model, now)}

    def _safe(self, error: Exception) -> str:
        """Error text with the API key removed, so it never reaches logs."""
        return str(error).replace(self._key, "[key hidden]")

    # ------------------------------------------------------------------
    # File lifecycle
    # ------------------------------------------------------------------

    def upload_video(self, video_path: str) -> File:
        """
        Upload a video file to the Gemini File API.

        The file is uploaded and then polled until its state is ACTIVE
        (i.e., Gemini has finished processing it internally).

        Args:
            video_path: Absolute or relative path to the video file.

        Returns:
            A Gemini File object ready for use in prompts.

        Raises:
            GeminiClientError: If upload fails or file never becomes ACTIVE.
        """
        if not os.path.exists(video_path):
            raise GeminiClientError(f"Video file not found: {video_path}")

        file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        logger.info(f"Uploading {video_path} ({file_size_mb:.1f} MB) ...")
        print(f"[Gemini] Uploading video ({file_size_mb:.1f} MB) — this may take a moment ...")

        try:
            video_file = self._api.files.upload(file=video_path)
        except Exception as e:
            raise GeminiClientError(f"Upload failed: {self._safe(e)}") from None

        # Poll until ACTIVE
        waited = 0
        while video_file.state.name != "ACTIVE":
            if waited >= self.max_wait:
                raise GeminiClientError(
                    f"File never became ACTIVE after {self.max_wait}s. "
                    f"Last state: {video_file.state.name}"
                )
            if video_file.state.name == "FAILED":
                raise GeminiClientError("Gemini file processing FAILED.")

            print(f"[Gemini] File state: {video_file.state.name} — waiting ...")
            time.sleep(self.poll_interval)
            waited += self.poll_interval
            video_file = self._api.files.get(name=video_file.name)

        print(f"[Gemini] File ready: {video_file.uri}")
        return video_file

    def delete_video(self, video_file: File) -> None:
        """Delete the uploaded file from Gemini's servers."""
        try:
            self._api.files.delete(name=video_file.name)
            logger.info(f"Deleted remote file: {video_file.name}")
        except Exception as e:
            logger.warning(f"Could not delete remote file {video_file.name}: {self._safe(e)}")

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    def analyze_video(self, video_file: File, prompt: str, quick: bool = False) -> str:
        """
        Send a prompt alongside an uploaded video file to Gemini and
        return the raw text response.

        Args:
            video_file: File object returned by upload_video().
            prompt:     The analysis prompt (see prompts.py).

        Returns:
            Raw text content of the model response.

        Raises:
            GeminiClientError: If the API call fails.
        """
        print(f"[Gemini] Running analysis with {self.model_name} ...")
        try:
            return self.generate([video_file, prompt], quick=quick)
        except Exception as e:
            raise GeminiClientError(f"Analysis request failed: {self._safe(e)}") from None

    def generate_json_from_prompt(self, prompt: str, temperature: float = 0.2) -> str:
        """
        Send a text-only prompt and request a JSON response.

        Args:
            prompt: Structured text prompt.
            temperature: Sampling temperature for generation.

        Returns:
            Raw text response that should contain JSON.
        """
        print(f"[Gemini] Running text analysis with {self.model_name} ...")
        try:
            return self.generate(prompt, temperature=temperature)
        except Exception as e:
            raise GeminiClientError(f"Prompt request failed: {self._safe(e)}") from None

    def analyze_video_path(
        self,
        video_path: str,
        prompt: str,
        cleanup: bool = True,
        quick: bool = False,
    ) -> str:
        """
        Convenience method: upload → analyze → (optionally delete).

        Args:
            video_path: Path to video file.
            prompt:     Analysis prompt.
            cleanup:    Whether to delete the remote file after analysis.

        Returns:
            Raw JSON string from Gemini.
        """
        video_file = self.upload_video(video_path)
        try:
            raw = self.analyze_video(video_file, prompt, quick)
        finally:
            if cleanup:
                self.delete_video(video_file)
        return raw

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def parse_json_response(raw: str) -> dict | list:
        """
        Parse a raw Gemini response string into Python objects.

        Gemini with response_mime_type='application/json' should return
        valid JSON, but this method also strips common markdown fences
        as a safety net.

        Raises:
            GeminiClientError: If the text cannot be parsed as JSON.
        """
        text = raw.strip()

        # Strip ```json ... ``` fences if present
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])

        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise GeminiClientError(
                f"Could not parse Gemini response as JSON: {e}\n"
                f"Raw response (first 500 chars):\n{raw[:500]}"
            ) from e
