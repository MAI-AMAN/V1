"""Turn a scrolling screen recording into one full-page reference image."""
import subprocess
from typing import Callable, Iterable, Iterator

import numpy as np
from PIL import Image

from src.ingest.metadata import extract_metadata

WIDTH = 1280
SAMPLE_FPS = 15
# The top of the screen often holds a sticky header, so motion is measured below it.
HEADER_SHARE = 0.15
MAX_SHIFT_SHARE = 0.7
MAX_PAGE_HEIGHT = 12000
# Each page row keeps up to this many looks, taken after scrolling this far or waiting this many frames.
SAMPLES = 5
SAMPLE_MOVE = 40
SAMPLE_WAIT = 10


def read_frames(video_path: str, fps: int = SAMPLE_FPS) -> Iterator[np.ndarray]:
    """Yield frames scaled to a fixed width, one at a time to keep memory low."""
    meta = extract_metadata(video_path)
    height = round(meta["height"] * WIDTH / meta["width"] / 2) * 2
    size = height * WIDTH * 3
    process = subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-i", video_path,
         "-vf", f"fps={fps},scale={WIDTH}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    try:
        while len(raw := process.stdout.read(size)) == size:
            yield np.frombuffer(raw, np.uint8).reshape(height, WIDTH, 3)
    finally:
        process.stdout.close()
        process.terminate()
        process.wait()


def _profile(frame: np.ndarray) -> np.ndarray:
    """Average groups of columns: full vertical detail, little data."""
    gray = frame.mean(axis=2)
    return gray.reshape(gray.shape[0], 64, -1).mean(axis=2).astype(np.float32)


def scroll_shift(previous: np.ndarray, current: np.ndarray) -> int:
    """Pixels scrolled between two profiles. Positive means the page moved down."""
    height = len(previous)
    top = int(height * HEADER_SHARE)
    best, best_error = 0, float(np.abs(previous[top:] - current[top:]).mean())
    for shift in range(1, int(height * MAX_SHIFT_SHARE)):
        down = float(np.abs(previous[top + shift:] - current[top:height - shift]).mean())
        up = float(np.abs(current[top + shift:] - previous[top:height - shift]).mean())
        # A small margin stops noise on flat areas from looking like scrolling.
        if min(down, up) < best_error - 0.05:
            best, best_error = (shift, down) if down <= up else (-shift, up)
    return best if best == 0 or _is_scroll(previous, current, best, top) else 0


def _is_scroll(previous: np.ndarray, current: np.ndarray, shift: int, top: int) -> bool:
    """Tell real scrolling from a cut to another page or an animation that happens to line up a little."""
    height, size = len(previous), abs(shift)
    before, after = (previous, current) if shift > 0 else (current, previous)
    still = np.abs(previous[top:] - current[top:]).mean(axis=0)
    moved = np.abs(before[top + size:] - after[top:height - size]).mean(axis=0)
    if size > height * 0.08 and moved.mean() > still.mean() * 0.7:
        return False
    # Scrolling moves most of the page together. Flat columns say nothing, so they don't count.
    busy = still > 1
    return not busy.any() or float((moved[busy] < still[busy]).mean()) >= 0.5


def scroll_positions(frames: Iterable[np.ndarray]) -> list[int]:
    """How far down the page each frame starts, counted from the first frame."""
    positions: list[int] = []
    previous = None
    for frame in frames:
        current = _profile(frame)
        positions.append(positions[-1] + scroll_shift(previous, current) if positions else 0)
        previous = current
    if not positions:
        raise ValueError("The video has no readable frames.")
    return positions


def stitch(read: Callable[[], Iterable[np.ndarray]]) -> Image.Image:
    """Join frames into one tall page image, whichever way the page is scrolled.

    `read` is called more than once: to measure the scrolling, then to collect pixels. Each page row
    is the median of several moments, so the mouse pointer and half-finished animations drop out.
    """
    positions = scroll_positions(read())
    start = min(positions)
    samples = counts = seen_at = seen_when = None
    for number, (frame, position) in enumerate(zip(read(), positions)):
        height, width = frame.shape[:2]
        if samples is None:
            # The start of a page matters most, so a very long one loses its end.
            length = min(max(positions) - start + height, MAX_PAGE_HEIGHT)
            samples = np.zeros((SAMPLES, length, width, 3), np.uint8)
            counts = np.zeros(length, int)
            seen_at, seen_when = np.full(length, -10**9), np.full(length, -10**9)
        top = position - start
        # A sticky header covers the first rows, so they only count at the top of the page.
        first = 0 if top == 0 else int(height * HEADER_SHARE)
        rows = np.arange(top + first, min(top + height, length))
        moved = np.abs(position - seen_at[rows]) >= SAMPLE_MOVE
        waited = (number - seen_when[rows] >= SAMPLE_WAIT) & (counts[rows] < SAMPLES)
        rows = rows[moved | waited]
        samples[counts[rows] % SAMPLES, rows] = frame[rows - top]
        counts[rows] += 1
        seen_at[rows], seen_when[rows] = position, number
    page = samples[0].copy()
    moving = np.zeros(length, bool)
    for count in range(3, SAMPLES + 1):
        rows = np.flatnonzero(np.minimum(counts, SAMPLES) == count)
        for chunk in np.array_split(rows, len(rows) // 200 + 1):
            looks = samples[:count, chunk]
            page[chunk] = np.median(looks, axis=0)
            # A pointer changes a few columns of one look. A carousel changes many columns in most looks.
            differs = np.abs(looks[..., 1].astype(np.int16) - page[chunk][..., 1]) > 40
            moving[chunk] = np.median(differs.mean(axis=2), axis=0) > 0.01
    del samples
    _use_one_moment(page, moving, read, [p - start for p in positions], height)
    return Image.fromarray(page[counts > 0])


def _use_one_moment(page: np.ndarray, moving: np.ndarray, read: Callable, tops: list[int], height: int) -> None:
    """Areas that move on their own would blend into a blur, so copy each from a single frame."""
    rows = np.flatnonzero(moving)
    if not len(rows):
        return
    wanted: dict[int, list[tuple[int, int]]] = {}
    for band in np.split(rows, np.flatnonzero(np.diff(rows) > 40) + 1):
        if len(band) < 8:
            continue
        low, high = max(0, int(band[0]) - 12), min(len(page), int(band[-1]) + 13)
        header = int(height * HEADER_SHARE)
        whole = [n for n, top in enumerate(tops) if top + header <= low and high <= top + height]
        if whole:
            wanted.setdefault(whole[len(whole) // 2], []).append((low, high))
    if not wanted:
        return
    for number, frame in enumerate(read()):
        for low, high in wanted.get(number, []):
            page[low:high] = frame[low - tops[number]:high - tops[number]]
        if number >= max(wanted):
            break


def build_reference(video_path: str) -> Image.Image:
    return stitch(lambda: read_frames(video_path))
