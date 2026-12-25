"""Render generated HTML to a full-page image, with scripts and network off."""
import io
import os
from typing import Optional

from PIL import Image
from playwright.sync_api import sync_playwright

MAX_HEIGHT = 15000
# Most container hosts block what Chromium's own sandbox needs. There the container is the wall instead.
SANDBOX = os.environ.get("CHROMIUM_SANDBOX", "1") != "0"
TIMEOUT_MS = 30_000
MEASURE = """() => ({
  height: Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0),
  parts: [...document.querySelectorAll('[data-part]')].slice(0, 100).map(e => {
    const box = e.getBoundingClientRect();
    return [parseInt(e.dataset.part) || 0, Math.round(box.top + scrollY), Math.round(box.bottom + scrollY)];
  }),
  pictures: [...document.querySelectorAll('img[data-picture]')].slice(0, 100).map(e => {
    const box = e.getBoundingClientRect();
    return [e.dataset.picture, Math.round(box.left), Math.round(box.top + scrollY), Math.round(box.right), Math.round(box.bottom + scrollY)];
  }),
})"""


def render_page(html: str, width: int = 1280, height: int = 720,
                spots: Optional[dict[str, tuple]] = None) -> tuple[Image.Image, dict[int, tuple[int, int]]]:
    """The page as an image, and where each numbered part starts and ends. `spots` is filled with the pictures' boxes."""
    with sync_playwright() as p:
        browser = p.chromium.launch(chromium_sandbox=SANDBOX, timeout=TIMEOUT_MS)
        try:
            # Generated code is untrusted: no JavaScript and no outside requests.
            context = browser.new_context(
                viewport={"width": width, "height": height}, java_script_enabled=False, offline=True,
                reduced_motion="reduce",
            )
            page = context.new_page()
            page.set_default_timeout(TIMEOUT_MS)
            page.set_content(html, wait_until="load")
            page.wait_for_timeout(300)
            size = page.evaluate(MEASURE)
            # A runaway page height would otherwise use up the computer's memory.
            full = max(1, min(int(size["height"]), MAX_HEIGHT))
            png = page.screenshot(full_page=True, animations="disabled",
                                  clip={"x": 0, "y": 0, "width": width, "height": full})
        finally:
            browser.close()
    if spots is not None:
        spots.update({name: tuple(box) for name, *box in reversed(size["pictures"])})
    parts = {n: (top, min(bottom, full)) for n, top, bottom in size["parts"] if n and 0 <= top < min(bottom, full)}
    return Image.open(io.BytesIO(png)).convert("RGB"), parts


def render(html: str, width: int = 1280, height: int = 720) -> Image.Image:
    return render_page(html, width, height)[0]
