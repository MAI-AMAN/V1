"""Record a smooth top-to-bottom scroll of a web page as an mp4 test video.

Usage: python scripts/record_sample.py URL data/input/sample.mp4
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTH, HEIGHT, FPS, STEP = 1280, 720, 15, 24


def main(url: str, output: str) -> None:
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        page.goto(url, wait_until="networkidle")
        total = page.evaluate("document.documentElement.scrollHeight")
        end = max(0, total - HEIGHT)
        # Hold for one second at the top and the bottom, as a person would.
        stops = [0] * FPS + list(range(0, end, STEP)) + [end] * FPS
        for i, y in enumerate(stops):
            page.evaluate("y => window.scrollTo({top: y, behavior: 'instant'})", y)
            page.screenshot(path=f"{tmp}/{i:05d}.png")
        browser.close()
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{tmp}/%05d.png",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", output],
            check=True,
        )
    print(f"{output}: {len(stops) / FPS:.1f}s, page height {total}px")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
