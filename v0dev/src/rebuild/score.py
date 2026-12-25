"""Score how closely a generated page matches the reference page.

The score is 0-100 and has three parts:
    structure  50%  do edges and blocks sit in the same places?
    colour     30%  are the same colours in the same places?
    length     20%  is the page the same height?
"""
import numpy as np
from PIL import Image, ImageFilter
from skimage.color import rgb2lab

WEIGHTS = {"structure": 0.5, "colour": 0.3, "length": 0.2}
GRID_WIDTH = 160
BANDS = 6


def _edges(image: Image.Image) -> np.ndarray:
    gray = np.asarray(image.convert("L").filter(ImageFilter.GaussianBlur(1.5)), np.float32)
    gy, gx = np.gradient(gray)
    # Blur so an element a few pixels away still counts as a near match.
    strength = Image.fromarray(np.clip(np.hypot(gx, gy) * 6, 0, 255).astype(np.uint8))
    return np.asarray(strength.filter(ImageFilter.GaussianBlur(3)), np.float32)


def _overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Shared share of two maps: 1 when identical, 0 when nothing lines up."""
    total = np.maximum(a, b).sum()
    return 1.0 if total < 1 else float(np.minimum(a, b).sum() / total)


def compare(reference: Image.Image, candidate: Image.Image) -> dict:
    ref_height = reference.height * GRID_WIDTH / reference.width
    cand_height = candidate.height * GRID_WIDTH / candidate.width
    size = (GRID_WIDTH, max(BANDS, round(ref_height)))
    # Both pages are fitted to one size; the length part charges for the difference.
    ref, cand = reference.resize(size, Image.LANCZOS), candidate.resize(size, Image.LANCZOS)

    ref_edges, cand_edges = _edges(ref), _edges(cand)
    distance = np.linalg.norm(rgb2lab(np.asarray(ref)) - rgb2lab(np.asarray(cand)), axis=2)
    closeness = np.clip(1 - distance / 50, 0, 1)

    parts = {
        "structure": _overlap(ref_edges, cand_edges),
        "colour": float(closeness.mean()),
        "length": min(ref_height, cand_height) / max(ref_height, cand_height),
    }
    bands = []
    for rows in np.array_split(np.arange(size[1]), BANDS):
        bands.append(round(100 * (0.6 * _overlap(ref_edges[rows], cand_edges[rows])
                                  + 0.4 * float(closeness[rows].mean())), 1))
    return {
        "score": round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()), 1),
        "parts": {k: round(100 * v, 1) for k, v in parts.items()},
        "bands": bands,
        "height": candidate.height,
    }


def section_edges(image: Image.Image, gap: int = 40) -> list[int]:
    """Rows (in page pixels) where the background changes across much of the page.

    These are section boundaries. Exact numbers help the model more than looking at a small picture.
    """
    rows = np.asarray(image.resize((64, image.height), Image.BOX), np.float32)
    reach = 6
    if len(rows) <= 2 * reach:
        return []
    # Compare the few rows above each line with the few below it, column by column.
    windows = np.lib.stride_tricks.sliding_window_view(rows, reach, axis=0)
    means, spreads = windows.mean(axis=3), np.ptp(windows, axis=3).mean(axis=2)
    step = np.abs(means[reach:] - means[:-reach]).mean(axis=2)
    # A boundary is a sharp jump between two calm areas, unlike the detail inside photos and text.
    calm = np.maximum(spreads[reach:], spreads[:-reach])
    share = ((step > 2.5) & (step > calm * 2)).mean(axis=1)
    edges: list[int] = []
    for row in np.argsort(-share, kind="stable"):
        if share[row] < 0.6:
            break
        if all(abs(row + reach - edge) >= gap for edge in edges):
            edges.append(int(row) + reach)
    return sorted(edges)[:40]
