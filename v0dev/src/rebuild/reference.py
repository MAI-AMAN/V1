"""Turn a scrolling screen recording into one full-page reference image."""
import subprocess
from dataclasses import dataclass
from itertools import chain, islice
from typing import Callable, Iterable, Iterator, Optional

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
# Profiles split the screen into this many columns, and evidence is counted in tiles this many rows tall.
COLUMNS = 64
TILE = 8
# Window borders and scrollbars are looked for this close to the sides.
BORDER = 40


@dataclass
class Fixed:
    """What stays on screen while the page scrolls, in page pixels. 0 means there is none."""
    header: int = 0
    left: int = 0
    right: int = 0
    height: int = 0  # How tall the side columns are: one screen.
    loose: tuple[int, int] = (0, 0)  # How much further the left and right columns could reach.


@dataclass
class Motion:
    """Where each frame sits on the page. Frames of one piece overlap; other pieces were reached by a jump."""
    positions: list[int]
    pieces: list[int]  # -1 for frames to leave out.
    fixed: Fixed


def read_frames(video_path: str, fps: int = SAMPLE_FPS, cut: tuple[float, float] = (0, 1)) -> Iterator[np.ndarray]:
    """Yield frames scaled to a fixed width, one at a time to keep memory low. `cut` keeps only that share of the width."""
    meta = extract_metadata(video_path)
    left, wide = round(meta["width"] * cut[0]), round(meta["width"] * (cut[1] - cut[0]))
    height = round(meta["height"] * WIDTH / wide / 2) * 2
    size = height * WIDTH * 3
    process = subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-i", video_path,
         "-vf", f"fps={fps},crop={wide}:ih:{left}:0,scale={WIDTH}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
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
    return gray.reshape(gray.shape[0], COLUMNS, -1).mean(axis=2).astype(np.float32)


def scroll_shift(previous: np.ndarray, current: np.ndarray) -> int:
    """Pixels scrolled between two profiles. Positive means the page moved down."""
    return _match(previous, current)[0]


def _match(previous: np.ndarray, current: np.ndarray) -> tuple[int, float]:
    """The shift that explains the most of what is on screen, and the share it explains."""
    height = len(previous)
    top = int(height * HEADER_SHARE)
    shifts, errors = [], []
    for size in range(1, int(height * MAX_SHIFT_SHARE)):
        shifts += [size, -size]
        errors += [float(np.abs(previous[top + size:] - current[top:height - size]).mean()),
                   float(np.abs(current[top + size:] - previous[top:height - size]).mean())]
    # Small errors alone can mislead: empty areas always fit each other. So the best few must explain real content.
    order = [shifts[n] for n in np.argsort(errors, kind="stable")]
    likely = [*order[:4], *[s for s in order if abs(s) <= 24][:3]]
    for shift in order:
        if len(likely) >= 14:
            break
        if all(abs(shift - other) > 6 for other in likely):
            likely.append(shift)
    best, share = 0, _explained(previous, current, 0, top)
    for shift in sorted(dict.fromkeys(likely), key=abs):
        found = _explained(previous, current, shift, top)
        # Rows of cards look alike. If the same rows also fit without moving, something on the page only changed.
        size = abs(shift)
        rows = slice(0, height - size) if shift > 0 else slice(size, height)
        still = _explained(previous[rows], current[rows], 0, top) if shift else 0
        # A margin stops noise from looking like scrolling.
        if found > max(share, still) + (0.05 if best == 0 else 0.01) and (size < height * 0.08 or found > 0.5):
            best, share = shift, found
    return (best, share) if share >= 0.3 else (0, share)


def _tiles(profile: np.ndarray) -> np.ndarray:
    """A profile as tiles of a few rows each: tile, row, column."""
    count = len(profile) // TILE
    return profile[:count * TILE].reshape(count, TILE, -1)


def _same(previous: np.ndarray, current: np.ndarray, shift: int, top: int) -> tuple[np.ndarray, np.ndarray]:
    """Tiles with something in them where both frames overlap, and which of those look the same after `shift`."""
    before, after = (previous, current) if shift >= 0 else (current, previous)
    size = abs(shift)
    now, then = _tiles(after[top:len(after) - size]), _tiles(before[top + size:])
    detail = np.ptp(now, axis=1)
    return detail > 6, (detail > 6) & (np.abs(now - then).max(axis=1) < 3 + 0.3 * detail)


def _explained(previous: np.ndarray, current: np.ndarray, shift: int, top: int) -> float:
    """How much of the content fits, averaged over the columns, so one crowded column can't decide."""
    full, same = _same(previous, current, shift, top)
    everything = max(1, _same(previous, current, 0, top)[0].sum())
    if full.sum() < 0.15 * everything:
        return 1.0 if shift == 0 else 0.0
    busy = full.any(axis=0)
    return float((same[:, busy].sum(axis=0) / full[:, busy].sum(axis=0)).mean())


def _is_jump(previous: np.ndarray, current: np.ndarray) -> bool:
    """The header stayed but almost everything under it changed: the same site, somewhere else on the page."""
    bar = max(TILE, int(len(previous) * 0.06))
    top = int(len(previous) * HEADER_SHARE)
    if np.ptp(current[:bar], axis=0).max() < 20 or np.abs(previous[:bar] - current[:bar]).mean() > 3:
        return False
    full, same = _same(previous, current, 0, top)
    busy = full.any(axis=0)
    # Side columns may stay too, so look at how much of the width changed.
    return busy.sum() >= 8 and float((same[:, busy].sum(axis=0) < full[:, busy].sum(axis=0) * 0.25).mean()) > 0.6


def _still_loading(profiles: list[np.ndarray]) -> int:
    """How many of the first frames show a page that is still mostly empty."""
    detail = [int((np.ptp(_tiles(p), axis=1) > 6).sum()) for p in profiles]
    return next((n for n, d in enumerate(detail) if d >= 0.5 * max(detail)), 0)


def track(frames: Iterable[np.ndarray]) -> Motion:
    """Follow the scrolling from frame to frame, and start a new piece wherever the recording jumps."""
    positions: list[int] = []
    pieces: list[int] = []
    last: dict[int, tuple[np.ndarray, int]] = {}  # The newest frame of each piece and its position.
    before_jump: Optional[tuple[int, int]] = None
    stays = moves = np.zeros(COLUMNS)
    rows: Optional[np.ndarray] = None
    steps = 0
    previous = None
    profiles = map(_profile, frames)
    start = list(islice(profiles, SAMPLE_FPS))
    skipped = _still_loading(start)
    for current in chain(start[skipped:], profiles):
        height = len(current)
        top = int(height * HEADER_SHARE)
        if previous is None:
            positions.append(0)
            pieces.append(0)
        else:
            shift = scroll_shift(previous, current)
            position, piece = positions[-1] + shift, pieces[-1]
            if shift == 0 and _is_jump(previous, current):
                piece, position = len(last), 0
                for known in sorted(last, reverse=True):
                    profile, at = last[known]
                    back = scroll_shift(profile, current)
                    if known != pieces[-1] and (back or not _is_jump(profile, current)):
                        piece, position = known, at + back
                        break
            elif abs(shift) >= TILE:
                stays = stays + _same(previous, current, 0, top)[1].sum(axis=0)
                moves = moves + _same(previous, current, shift, top)[1].sum(axis=0)
                steps += 1
                # How much of each row changed. A small animation inside a header doesn't count.
                change = (np.abs(previous - current) > 8).mean(axis=1)
                rows = change if rows is None else rows + change
            positions.append(position)
            pieces.append(piece)
        last[pieces[-1]] = (current, positions[-1])
        previous = current
    if not positions:
        raise ValueError("The video has no readable frames.")
    # Frames of a loading page belong to no piece.
    return Motion([positions[0]] * skipped + positions, [-1] * skipped + pieces, _fixed(stays, moves, rows, steps, height))


def _fixed(stays: np.ndarray, moves: np.ndarray, rows: Optional[np.ndarray], steps: int, height: int) -> Fixed:
    if rows is None or steps < 3:
        return Fixed()
    header = int((rows / steps > 0.04).argmax())
    # A side column has several things in it that never followed the page.
    kind = np.where(stays > 2 * moves + steps, 1, np.where(moves > stays, -1, 0))
    size = WIDTH // COLUMNS

    def side(kinds: np.ndarray) -> tuple[int, int]:
        page = np.flatnonzero(kinds == -1)
        still = np.flatnonzero(kinds[:page[0]] == 1) if len(page) else []
        if not len(still) or still[-1] >= COLUMNS * 0.4:
            return 0, 0
        end = int(still[-1]) + 1
        return end * size, (int(page[0]) - end) * size
    (left, left_loose), (right, right_loose) = side(kind), side(kind[::-1])
    return Fixed(header if header < height * 0.4 else 0, left, right, height, (left_loose, right_loose))


def scroll_positions(frames: Iterable[np.ndarray]) -> list[int]:
    """How far down the page each frame starts, counted from the first frame."""
    return track(frames).positions


def _place(motion: Motion, height: int) -> tuple[list[Optional[int]], set[int]]:
    """The page row where each frame starts, or None for frames to leave out, and the rows where pieces start.

    Pieces that never overlap are put below each other, in the order people looked at them.
    """
    frames: dict[int, list[int]] = {}
    for number, piece in enumerate(motion.pieces):
        if piece >= 0:
            frames.setdefault(piece, []).append(number)
    # Something seen for a blink is a page that is still loading.
    kept = [p for p in frames if len(frames[p]) >= 3] or [max(frames, key=lambda p: len(frames[p]))]
    starts, end = {}, 0
    for piece in sorted(kept, key=lambda p: sum(frames[p]) / len(frames[p])):
        found = [motion.positions[n] for n in frames[piece]]
        # Later pieces continue right under the header, which is already at the top of the page.
        starts[piece] = end - (motion.fixed.header if end else 0) - min(found)
        end = starts[piece] + max(found) + height
    tops = [motion.positions[n] + starts[p] if p in starts else None for n, p in enumerate(motion.pieces)]
    return tops, {min(t for t, q in zip(tops, motion.pieces) if q == p) for p in kept}


def stitch(read: Callable[[], Iterable[np.ndarray]]) -> Image.Image:
    return stitch_page(read)[0]


def stitch_page(read: Callable[[], Iterable[np.ndarray]]) -> tuple[Image.Image, Fixed]:
    """Join frames into one tall page image, whichever way the page is scrolled.

    `read` is called more than once: to measure the scrolling, then to collect pixels. Each page row
    is the median of several moments, so the mouse pointer and half-finished animations drop out.
    """
    motion = track(read())
    fixed = motion.fixed
    samples = None
    for number, frame in enumerate(read()):
        height, width = frame.shape[:2]
        if samples is None:
            tops, piece_tops = _place(motion, height)
            # The start of a page matters most, so a very long one loses its end.
            length = min(max(t for t in tops if t is not None) + height, MAX_PAGE_HEIGHT)
            samples = np.zeros((SAMPLES, length, width, 3), np.uint8)
            counts = np.zeros(length, int)
            seen_at, seen_when = np.full(length, -10**9), np.full(length, -10**9)
            changing = np.zeros(length, bool)  # The newest look differed from the one before.
        top = tops[number] if number < len(tops) else None
        if top is None:
            continue
        # A sticky header covers the first rows, so they only count at the top of the page.
        covered = fixed.header if top in piece_tops else max(fixed.header, int(height * HEADER_SHARE))
        rows = np.arange(top + (covered if top else 0), min(top + height, length))
        moved = np.abs(top - seen_at[rows]) >= SAMPLE_MOVE
        waited = number - seen_when[rows] >= SAMPLE_WAIT
        # On a still screen a few looks are enough, or a resting pointer would win. Something new is always worth a look.
        full = np.flatnonzero(waited & ~moved & (counts[rows] >= SAMPLES) & ~changing[rows])
        waited[full] = _differs(frame[rows[full] - top], samples[(counts[rows[full]] - 1) % SAMPLES, rows[full]])
        rows = rows[moved | waited]
        changing[rows] = (counts[rows] > 0) & _differs(frame[rows - top], samples[(counts[rows] - 1) % SAMPLES, rows])
        samples[counts[rows] % SAMPLES, rows] = frame[rows - top]
        counts[rows] += 1
        seen_at[rows], seen_when[rows] = top, number
    page = samples[0].copy()
    moving = np.zeros(length, bool)
    for count in range(2, SAMPLES + 1):
        rows = np.flatnonzero(np.minimum(counts, SAMPLES) == count)
        for chunk in np.array_split(rows, len(rows) // 200 + 1):
            # Oldest look first.
            order = (counts[chunk] + np.arange(count)[:, None]) % count if count == SAMPLES else np.arange(count)[:, None]
            looks = samples[order, chunk]
            if count > 2:
                page[chunk] = np.median(looks, axis=0)
                # A pointer changes a few columns of one look. A carousel changes many columns in most looks.
                differs = np.abs(looks[..., 1].astype(np.int16) - page[chunk][..., 1]) > 40
                moving[chunk] = np.median(differs.mean(axis=2), axis=0) > 0.01
            page[chunk] = _loaded(page[chunk], looks[-2], looks[-1])
    del samples
    _use_one_moment(page, moving, read, tops, height)
    _keep_sides(page, fixed, read, tops)
    return Image.fromarray(page[counts > 0]), fixed


def _differs(rows: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Which rows changed over more of their width than a mouse pointer covers."""
    return (np.abs(rows[..., 1].astype(np.int16) - others[..., 1]) > 20).mean(axis=1) > 0.05


def _loaded(usual: np.ndarray, before: np.ndarray, last: np.ndarray, size: int = 32) -> np.ndarray:
    """Prefer the newest look where something appeared and stayed, such as a picture that loaded late."""
    if len(usual) < size:
        return usual
    result = usual.copy()
    a, b, c = (x.astype(np.int16).mean(axis=2) for x in (usual, before, last))
    settled, changed = np.abs(b - c) < 10, np.abs(a - c) > 20
    for y in range(0, len(usual), size):
        for x in range(0, usual.shape[1], size):
            tile = np.s_[y:y + size, x:x + size]
            new = changed[tile]
            # Only what changed is compared, or the edge of an empty card would look more detailed than its picture.
            if new.mean() > 0.02 and settled[tile].mean() > 0.97 and c[tile][new].std() > a[tile][new].std():
                result[tile] = last[tile]
    return result


def _border(frame: np.ndarray, edge: int, loose: int) -> int:
    """Move a side column's rough edge to the line that runs down the screen beside it, if there is one."""
    if not edge or not loose:
        return edge
    gray = frame[int(len(frame) * HEADER_SHARE):, edge - 1:edge + min(loose, 40)].astype(np.int16).mean(axis=2)
    lines = np.flatnonzero((np.abs(np.diff(gray, axis=1)) > 4).mean(axis=0) > 0.8)
    return edge + int(lines[-1]) if len(lines) else edge


def _keep_sides(page: np.ndarray, fixed: Fixed, read: Callable, tops: list[Optional[int]]) -> None:
    """Side columns that stay on screen are shown once, at the top, with their background below."""
    if not fixed.left and not fixed.right:
        return
    first = [n for n, top in enumerate(tops) if top == 0]
    wanted = first[len(first) // 2]
    frame = next(f for n, f in enumerate(read()) if n == wanted)
    fixed.left = _border(frame, fixed.left, fixed.loose[0])
    fixed.right = _border(frame[:, ::-1], fixed.right, fixed.loose[1])
    for part in (np.s_[:, :fixed.left], np.s_[:, page.shape[1] - fixed.right:]):
        side = frame[part]
        if side.shape[1] and len(page) > len(side):
            page[part][:len(side)] = side
            page[part][len(side):] = np.median(side, axis=0)


def _use_one_moment(page: np.ndarray, moving: np.ndarray, read: Callable, tops: list[Optional[int]], height: int) -> None:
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
        whole = [n for n, top in enumerate(tops) if top is not None and top + header <= low and high <= top + height]
        if whole:
            wanted.setdefault(whole[len(whole) // 2], []).append((low, high))
    if not wanted:
        return
    for number, frame in enumerate(read()):
        for low, high in wanted.get(number, []):
            page[low:high] = frame[low - tops[number]:high - tops[number]]
        if number >= max(wanted):
            break


def _window(frames: Iterable[np.ndarray]) -> tuple[float, float]:
    """The share of the width that is the page, without a window border or a scrollbar at the sides."""
    edges = []
    for frame in frames:
        gray = frame.astype(np.int16).mean(axis=2)
        strip = np.concatenate([gray[:, :BORDER + 1], gray[:, -BORDER - 1:]], axis=1)
        edges.append((np.abs(np.diff(strip, axis=1)) > 25).mean(axis=0))
    if not edges:
        return 0, 1
    full = np.median(edges, axis=0) > 0.9
    left, right = np.flatnonzero(full[:BORDER]), np.flatnonzero(full[BORDER + 1:])
    return (int(left[-1]) + 1) / WIDTH if len(left) else 0, 1 - (BORDER - int(right[0])) / WIDTH if len(right) else 1


def build_reference(video_path: str) -> tuple[Image.Image, Fixed]:
    cut = _window(read_frames(video_path, fps=1))
    return stitch_page(lambda: read_frames(video_path, cut=cut))
