"""
core/cells.py
-------------
Decides the ONE color of every pixel-art block. This is where most of the
"looks like real pixel art" comes from.

A plain area average mixes everything inside a block. If a block is half black
outline and half skin, the average is a muddy brown that exists nowhere in the
picture. Pixel artists never do that: they pick a side. So do these samplers.

  average  area average, the v1.3 look: soft, photo-like
  crisp    split each block into its two main colors, keep the bigger one
  edge     let the blocks bend to follow the shapes first, then do `crisp`

`edge` is SLIC superpixels (Achanta et al., IEEE TPAMI 2012) with the center
smoothing from "Pixelated Image Abstraction" (Gerstner et al., NPAR 2012):
one superpixel per block, so the grid stays a grid but outlines stay connected.

Everything here works on small numpy arrays, no Qt and no PIL modes.
"""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

SAMPLING_MODES = {
    "Edge-Aware": "edge",
    "Crisp":      "crisp",
    "Average (v1.3)": "average",
}

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)

# Working samples per block side. More = finer decisions, but cost grows with k².
MAX_SAMPLES = 6
MAX_WORK_SIDE = 1024

# Two colors in a block closer than this (RGB distance) are the same surface:
# averaging them is right, picking one would only add noise.
SAME_SURFACE = 40.0


def sample_cells(
    rgb: np.ndarray,
    grid: tuple[int, int],
    mode: str = "edge",
    line_weight: int = 0,
    check=lambda: None,
) -> np.ndarray:
    """
    Shrink (H, W, 3) uint8 to one color per block, (grid_h, grid_w, 3) uint8.

    line_weight: 0-3, thickens dark lines first so thin ink survives big blocks.
    check:       called between steps; may raise to cancel.
    """
    if mode not in SAMPLING_MODES.values():
        raise ValueError(f"unknown sampling mode {mode!r}")
    grid_w, grid_h = grid
    height, width = rgb.shape[:2]
    if line_weight:
        rgb = thicken_lines(rgb, line_weight)
        check()

    k = min(MAX_SAMPLES, width // grid_w, height // grid_h, MAX_WORK_SIDE // max(grid))
    if mode == "average" or k < 2:
        return _resize(rgb, grid_w, grid_h)

    work = _resize(rgb, grid_w * k, grid_h * k)
    check()
    if mode == "crisp":
        labels = _home_blocks(grid_w, grid_h, k)
    else:
        labels = _follow_shapes(work, grid_w, grid_h, k, check)
        check()
    cells = _dominant_colors(work, labels, grid_w * grid_h).reshape(grid_h, grid_w, 3)
    if mode == "edge":
        cells = _snap_blends(cells)
    return np.clip(np.rint(cells), 0, 255).astype(np.uint8)


def thicken_lines(rgb: np.ndarray, amount: int) -> np.ndarray:
    """
    Grow dark areas by `amount` pixels. Like cv2.erode, but whole pixels move:
    eroding R, G and B separately would invent colors along every edge.
    """
    # Pixel count is relative to a ~1000px picture, so the slider feels the
    # same on small and large images.
    amount = max(1, round(amount * max(rgb.shape[:2]) / MAX_WORK_SIDE))
    out = rgb
    for _ in range(amount):
        luma = out @ LUMA
        padded = np.pad(luma, 1, constant_values=np.inf)
        around = np.stack([
            luma, padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:],
        ])
        darkest = around.argmin(0)
        rows, cols = np.indices(luma.shape, sparse=True)
        rows = rows + np.array([0, -1, 1, 0, 0])[darkest]
        cols = cols + np.array([0, 0, 0, -1, 1])[darkest]
        out = out[rows, cols]
    return out


# ─── Steps ───────────────────────────────────────────────────────────────────

def _resize(rgb: np.ndarray, width: int, height: int) -> np.ndarray:
    if (width, height) == (rgb.shape[1], rgb.shape[0]):
        return rgb.copy()
    return cv2.resize(rgb, (width, height), interpolation=cv2.INTER_AREA)


def _home_blocks(grid_w: int, grid_h: int, k: int) -> np.ndarray:
    """Block number of every working pixel on the plain, unbent grid."""
    rows = np.repeat(np.arange(grid_h, dtype=np.int32), k)
    cols = np.repeat(np.arange(grid_w, dtype=np.int32), k)
    return rows[:, None] * grid_w + cols[None, :]


def _follow_shapes(
    work: np.ndarray, grid_w: int, grid_h: int, k: int, check,
    iterations: int = 5, compactness: float = 45.0, smoothing: float = 0.4,
) -> np.ndarray:
    """
    SLIC: every pixel joins the nearby block whose average color and position
    it matches best, then the averages are updated, and again.

    compactness: how strongly blocks resist bending. 45 means that being one
                 block away costs as much as a color difference of 45 Delta E.
                 Lower values (10 is common for SLIC) fray straight edges and
                 break thin lines more often; tests/test_cells.py measures it.
    smoothing:   how far a center is pulled toward its neighbours' middle, so
                 the grid doesn't fold over itself.
    """
    height, width = work.shape[:2]
    lab = cv2.cvtColor(work.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    labels = _home_blocks(grid_w, grid_h, k)
    xs = np.arange(width, dtype=np.float32) + 0.5
    ys = np.arange(height, dtype=np.float32) + 0.5
    # features: x, y, L, a, b
    flat = np.stack([
        np.broadcast_to(xs, (height, width)), np.broadcast_to(ys[:, None], (height, width)),
        lab[..., 0], lab[..., 1], lab[..., 2],
    ]).reshape(5, -1)
    n = grid_w * grid_h
    centers = np.zeros((5, n), dtype=np.float32)

    def update():
        flat_labels = labels.ravel()
        count = np.bincount(flat_labels, minlength=n)
        filled = count > 0            # an empty block keeps its old center
        for channel in range(5):
            total = np.bincount(flat_labels, weights=flat[channel], minlength=n)
            centers[channel, filled] = (total[filled] / count[filled]).astype(np.float32)

    pull = (compactness / k) ** 2
    bands = _bands(grid_h)
    with ThreadPoolExecutor(len(bands)) as pool:
        update()
        for _ in range(iterations):
            check()
            grid_centers = centers.reshape(5, grid_h, grid_w)
            for part, (top, bottom) in zip(pool.map(
                lambda band: _assign(lab, xs, ys, grid_centers, k, pull, *band), bands
            ), bands):
                labels[top * k:bottom * k] = part
            update()
            _smooth_centers(centers, grid_w, grid_h, smoothing)
    return labels


def _bands(rows: int) -> list[tuple[int, int]]:
    """Split the block rows for a few threads (numpy releases the GIL)."""
    count = min(4, max(1, rows // 16))
    edges = [rows * i // count for i in range(count + 1)]
    return list(zip(edges, edges[1:]))


def _assign(lab, xs, ys, centers, k, pull, top, bottom) -> np.ndarray:
    """Best block for the pixels in block rows top..bottom, out of the 3x3 around each."""
    _, grid_h, grid_w = centers.shape
    # Seen as (block row, k, block column, k), a block's center broadcasts over
    # its k x k pixels, so nothing has to be looked up per pixel.
    pixels = lab[top * k:bottom * k].reshape(bottom - top, k, grid_w, k, 3)
    x = xs.reshape(1, 1, grid_w, k)
    y = ys[top * k:bottom * k].reshape(bottom - top, k, 1, 1)
    # A ring of far-away centers around the grid stands in for "no neighbour".
    ringed = np.pad(centers, ((0, 0), (1, 1), (1, 1)), constant_values=1e6)
    home = np.arange(top, bottom)[:, None, None, None] * grid_w + np.arange(grid_w)[None, None, :, None]
    best = np.full(pixels.shape[:4], np.inf, dtype=np.float32)
    step = np.zeros(pixels.shape[:4], dtype=np.int32)
    for dy in (0, -1, 1):
        for dx in (0, -1, 1):
            near = ringed[:, 1 + top + dy:1 + bottom + dy, 1 + dx:1 + dx + grid_w]
            cx, cy, *color = (c[:, None, :, None] for c in near)
            off_x, off_y = np.abs(x - cx), np.abs(y - cy)
            cost = pull * (off_x * off_x + off_y * off_y)
            for channel, center in enumerate(color):
                difference = pixels[..., channel] - center
                difference *= difference
                cost += difference
            # A block never reaches further than one block size from its center.
            better = (cost < best) & (off_x <= k) & (off_y <= k)
            np.copyto(best, cost, where=better)
            np.copyto(step, dy * grid_w + dx, where=better)
    # Pixels nobody reached keep step 0: their own block.
    return (home + step).reshape((bottom - top) * k, grid_w * k)


def _smooth_centers(centers: np.ndarray, grid_w: int, grid_h: int, amount: float) -> None:
    if grid_w < 3 or grid_h < 3:
        return
    for channel in (0, 1):
        c = centers[channel].reshape(grid_h, grid_w)
        middle = (c[1:-1, :-2] + c[1:-1, 2:] + c[:-2, 1:-1] + c[2:, 1:-1]) / 4
        c[1:-1, 1:-1] += (middle - c[1:-1, 1:-1]) * amount


def _dominant_colors(work: np.ndarray, labels: np.ndarray, n: int) -> np.ndarray:
    """
    Two-means inside every block, started from its darkest and brightest pixel.
    Clearly different colors: the bigger group wins. Otherwise: plain average.
    """
    order = np.argsort(labels.ravel(), kind="stable")
    block = labels.ravel()[order]
    pixels = work.reshape(-1, 3)[order].astype(np.float32)
    count = np.bincount(block, minlength=n)
    filled = np.flatnonzero(count)
    starts = np.concatenate([[0], np.cumsum(count)[:-1]])[filled]
    # Renumber without the empty blocks, so reduceat has no zero-length runs.
    block = np.repeat(np.arange(len(filled)), count[filled])

    luma = pixels @ LUMA
    dark, light = (
        pixels[_first_match(luma == extreme.reduceat(luma, starts)[block], block, len(filled))]
        for extreme in (np.minimum, np.maximum)
    )

    def group_mean(member, fallback):
        size = np.bincount(block, weights=member, minlength=len(filled))
        total = np.stack([
            np.bincount(block, weights=pixels[:, c] * member, minlength=len(filled))
            for c in range(3)
        ], axis=1)
        mean = np.where(size[:, None] > 0, total / np.maximum(size, 1)[:, None], fallback)
        return mean.astype(np.float32), size

    everything, _ = group_mean(np.ones(len(block), np.float32), dark)
    for _ in range(3):
        to_dark = ((pixels - dark[block]) ** 2).sum(1)
        to_light = ((pixels - light[block]) ** 2).sum(1)
        is_dark = to_dark <= to_light
        dark, dark_size = group_mean(is_dark.astype(np.float32), dark)
        light, light_size = group_mean((~is_dark).astype(np.float32), light)

    two_surfaces = (light_size > 0) & (((dark - light) ** 2).sum(1) >= SAME_SURFACE ** 2)
    winner = np.where((dark_size >= light_size)[:, None], dark, light)
    colors = np.where(two_surfaces[:, None], winner, everything)

    out = np.empty((n, 3), dtype=np.float32)
    out[filled] = colors
    empty = np.flatnonzero(count == 0)
    if len(empty):    # squeezed out by its neighbours: take what's in its middle
        k = work.shape[1] // round(math.sqrt(n * work.shape[1] / work.shape[0]))
        grid_w = work.shape[1] // k
        out[empty] = work[empty // grid_w * k + k // 2, empty % grid_w * k + k // 2]
    return out


def _first_match(hit: np.ndarray, block: np.ndarray, n: int) -> np.ndarray:
    positions = np.flatnonzero(hit)
    first = np.empty(n, dtype=np.int64)
    first[block[positions][::-1]] = positions[::-1]
    return first


def _snap_blends(cells: np.ndarray, min_contrast: float = 90.0, max_off: float = 20.0) -> np.ndarray:
    """
    Remove leftover anti-aliasing. A block whose color sits between two strongly
    different blocks on opposite sides of it, and that has hardly any lookalikes
    around it, is a blend and not a real color: give it to the closer side.
    """
    height, width = cells.shape[:2]
    around = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    padded = np.pad(cells, ((1, 1), (1, 1), (0, 0)), constant_values=np.nan)
    near = {
        (dy, dx): padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width] for dy, dx in around
    }
    with np.errstate(invalid="ignore"):
        lookalikes = sum(
            (((color - cells) ** 2).sum(-1) < 30.0 ** 2).astype(np.int8) for color in near.values()
        )
        rows, cols = np.nonzero(lookalikes <= 2)
        if not len(rows):
            return cells
        here = cells[rows, cols]
        best = np.full(len(rows), max_off ** 2, dtype=np.float32)
        result = here.copy()
        for i, p in enumerate(around):
            for q in around[i + 1:]:
                if p[0] * q[0] + p[1] * q[1] >= 0:
                    continue        # not on opposite sides
                a, b = near[p][rows, cols], near[q][rows, cols]
                line = b - a
                length2 = (line ** 2).sum(1)
                t = ((here - a) * line).sum(1) / np.maximum(length2, 1e-6)
                off2 = ((here - a - line * t[:, None]) ** 2).sum(1)
                hit = (length2 >= min_contrast ** 2) & (t >= 0.2) & (t <= 0.8) & (off2 < best)
                best = np.where(hit, off2, best)
                result = np.where(hit[:, None], np.where((t < 0.5)[:, None], a, b), result)
    out = cells.copy()
    out[rows, cols] = result
    return out
