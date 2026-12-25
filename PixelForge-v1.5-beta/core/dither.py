"""
core/dither.py
--------------
Turns the block colors into palette colors.

Dithering is essentially a lie that your eyes want to believe: by placing two
palette colors side by side you make people see a third one. For that to work
two things must hold, and until v1.5 neither did:

  1. One dither dot = one block. Dithering the already enlarged picture puts
     dots INSIDE the blocks and shatters them.
  2. It must see the original colors. After snapping to the palette there is
     nothing left to dither: Floyd-Steinberg changed 0.0% of the pixels.

So everything here runs on the block grid, on unsnapped colors.

- Bayer 2x2 / 4x4 / 8x8: regular patterns, the console look. Every block only
  depends on its own color and position, so animations don't shimmer.
- Blue Noise: same method with an irregular pattern (void-and-cluster).
- Floyd-Steinberg: organic error diffusion, best for photos. A small change in
  one corner reshuffles all dots after it, so avoid it for moving pictures.
- None: hard snap. Maximum crunch.

Intensity runs from 0 to 1. Low values keep surfaces flat and only dither the
narrow zone where a color sits halfway between two palette entries, which is
how pixel artists use it.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from PIL import Image
from scipy.spatial import KDTree

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)

DITHER_MODES = {
    "None (Crisp)":        "none",
    "Floyd–Steinberg":     "floyd_steinberg",
    "Bayer 2×2":           "bayer_2x2",
    "Bayer 4×4":           "bayer_4x4",
    "Bayer 8×8":           "bayer_8x8",
    "Blue Noise":          "blue_noise",
}

# How much a mix is punished for using two very different colors. Without it
# gray is "best" made from black and white dots, which is right and ugly. Fades
# out toward full intensity, where the user asked for dots everywhere.
CONTRAST_PENALTY = 0.1


def quantize_grid(
    rgb: np.ndarray,
    palette: list[tuple[int, int, int]],
    mode: str = "bayer_2x2",
    intensity: float = 1.0,
    tone: bool = False,
    clean: bool = False,
) -> np.ndarray:
    """
    (H, W, 3) uint8 block colors -> (H, W) palette numbers.

    tone:  match by brightness, darkest entry = black, lightest = white. For ramps.
    clean: recolor lone blocks that are only a blend of their neighbours.
    """
    if mode not in DITHER_MODES.values():
        mode = "none"
    strength = min(1.0, max(0.0, intensity))
    pixels = rgb.astype(np.float32)
    colors = np.array(palette, dtype=np.float32)
    if tone:
        pixels = np.repeat((pixels @ LUMA)[..., None], 3, axis=2)
        # Evenly spaced by rank, not by real brightness: the two light greens of
        # the Gameboy are so close that one of them would hardly ever be used.
        level = np.argsort(np.argsort(colors @ LUMA)) / max(1, len(colors) - 1) * 255
        colors = np.repeat(level[:, None], 3, axis=1).astype(np.float32)

    if mode == "none" or strength == 0 or len(colors) < 2:
        index = _nearest(pixels, colors)
    elif mode == "floyd_steinberg":
        # Its dots ARE lone blocks, so cleaning would undo the dithering.
        return _diffuse(pixels, colors, strength)
    else:
        index = _ordered(pixels, colors, _thresholds(mode), strength)
    return _clean_strays(index, pixels, colors) if clean else index


def apply_dither(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
    mode: str = "bayer_2x2",
    intensity: float = 1.0,
) -> Image.Image:
    """quantize_grid() for a PIL image where one pixel is one block."""
    rgb = np.asarray(image.convert("RGB"))
    if not palette_colors:
        return Image.fromarray(rgb)
    index = quantize_grid(rgb, palette_colors, mode, intensity)
    return Image.fromarray(np.array(palette_colors, dtype=np.uint8)[index])


def _nearest(pixels: np.ndarray, colors: np.ndarray) -> np.ndarray:
    _, index = KDTree(colors).query(pixels.reshape(-1, 3), workers=-1)
    return index.reshape(pixels.shape[:2])


# ─── Threshold patterns ──────────────────────────────────────────────────────

@lru_cache(maxsize=None)
def _thresholds(mode: str) -> np.ndarray:
    """A tile of values spread evenly over 0..1."""
    order = _void_and_cluster(32) if mode == "blue_noise" else _bayer(int(mode[-1]))
    return ((order + 0.5) / order.size).astype(np.float32)


def _bayer(size: int) -> np.ndarray:
    order = np.zeros((1, 1), dtype=int)
    while len(order) < size:
        order = np.block([[4 * order, 4 * order + 2], [4 * order + 3, 4 * order + 1]])
    return order


def _void_and_cluster(size: int, sigma: float = 1.5) -> np.ndarray:
    """
    Blue-noise ranking after Ulichney (SPIE 1913, 1993): keep putting the next
    dot into the largest gap. The tile wraps around, so it repeats seamlessly.
    """
    d = np.minimum(np.arange(size), size - np.arange(size)) ** 2
    bump = np.exp(-(d[:, None] + d[None, :]) / (2 * sigma ** 2))

    def spread(cell):
        return np.roll(bump, cell, axis=(0, 1))

    def pick(score, allowed, best):
        flat = np.where(allowed, score, -np.inf if best == "max" else np.inf)
        at = flat.argmax() if best == "max" else flat.argmin()
        return np.unravel_index(at, flat.shape)

    rng = np.random.default_rng(1)
    dots = np.zeros((size, size), dtype=bool)
    dots.flat[rng.choice(size * size, size * size // 10, replace=False)] = True
    energy = sum(spread(cell) for cell in np.argwhere(dots))
    while True:     # move dots out of crowds into gaps until that changes nothing
        crowded = pick(energy, dots, "max")
        dots[crowded] = False
        energy = energy - spread(crowded)
        gap = pick(energy, ~dots, "min")
        dots[gap] = True
        energy = energy + spread(gap)
        if gap == crowded:
            break

    rank = np.zeros((size, size), dtype=int)
    left, left_energy = dots.copy(), energy.copy()
    for number in range(int(dots.sum()) - 1, -1, -1):   # first dots, last to first
        cell = pick(left_energy, left, "max")
        left[cell] = False
        left_energy -= spread(cell)
        rank[cell] = number
    for number in range(int(dots.sum()), size * size):  # then fill every gap
        cell = pick(energy, ~dots, "min")
        dots[cell] = True
        energy = energy + spread(cell)
        rank[cell] = number
    return rank


# ─── Ordered dithering ───────────────────────────────────────────────────────

def _ordered(pixels, colors, pattern, strength) -> np.ndarray:
    """
    Arbitrary-palette ordered dithering, in the spirit of Yliluoma's algorithm.

    The classic way adds the pattern to the color and snaps the sum, which
    assumes evenly spaced palettes. Here every color first gets the best PAIR of
    palette entries and how far it sits between them; the pattern then only
    decides which of the two each block shows.
    """
    height, width = pixels.shape[:2]
    # Pulling the thresholds toward 0.5 narrows the zone that gets dithered.
    levels = 0.5 + (pattern - 0.5) * strength

    # Nearby colors share a plan: 64 levels per channel is plenty.
    coarse = np.clip(pixels, 0, 255).astype(np.int64) >> 2
    keys, back = np.unique(coarse @ np.array([4096, 64, 1]), return_inverse=True)
    wanted = np.stack([keys >> 12, keys >> 6 & 63, keys & 63], axis=1) * 4 + 1.5
    first, second, position = _plan(
        wanted.astype(np.float32), colors, np.sort(levels.ravel()), CONTRAST_PENALTY * (1 - strength)
    )

    back = back.reshape(height, width)
    tile = np.tile(levels, (height // len(levels) + 1, width // len(levels) + 1))[:height, :width]
    index = np.where(position[back] > tile, second[back], first[back])

    # Colors that ARE in the palette must stay solid.
    distance, exact = KDTree(colors).query(pixels.reshape(-1, 3), workers=-1)
    return np.where(distance.reshape(height, width) < 0.5, exact.reshape(height, width), index)


def _plan(wanted, colors, levels, penalty):
    """For each wanted color: palette entries a and b, and its position 0..1 between them."""
    distance, first = KDTree(colors).query(wanted)
    best = distance.astype(np.float32) ** 2
    second, position = first.copy(), np.zeros(len(wanted), dtype=np.float32)
    for a, b in _pairs(colors):
        line = colors[b] - colors[a]
        length2 = float(line @ line)
        t = np.clip((wanted - colors[a]) @ line / length2, 0, 1)
        share = np.searchsorted(levels, t, side="left") / len(levels)   # what the eye will mix
        off = wanted - colors[a] - share[:, None].astype(np.float32) * line
        cost = (off ** 2).sum(1) + penalty * length2 * (np.abs(share - 0.5) + 0.5)
        better = (cost < best) & (share > 0) & (share < 1)
        best = np.where(better, cost, best)
        first, second = np.where(better, a, first), np.where(better, b, second)
        position = np.where(better, t, position)
    return first, second, position


def _pairs(colors: np.ndarray) -> list[tuple[int, int]]:
    """
    Pairs worth mixing: no third color lies in the ball between the two (their
    Gabriel graph). If one does, mixing with that one is always smoother.
    """
    a, b = np.triu_indices(len(colors), 1)
    length2 = ((colors[a] - colors[b]) ** 2).sum(1)
    a, b, length2 = a[length2 > 0], b[length2 > 0], length2[length2 > 0]
    if not len(a):
        return []
    middle = (colors[a] + colors[b]) / 2
    nearest, _ = KDTree(colors).query(middle)
    keep = nearest ** 2 >= length2 / 4 - 1e-2 * length2
    return list(zip(a[keep].tolist(), b[keep].tolist()))


# ─── Error diffusion ─────────────────────────────────────────────────────────

def _diffuse(pixels, colors, strength) -> np.ndarray:
    """
    Floyd-Steinberg (1976):        X   7/16
                           3/16  5/16  1/16

    A block needs the one to its left and three from the row above, so all
    blocks with the same x + 2y can be done at once. That makes numpy fast here
    without a compiled extension.
    """
    height, width = pixels.shape[:2]
    # Margins catch the error that would fall off the picture.
    work = np.zeros((height + 1, width + 2, 3), dtype=np.float32)
    work[:height, 1:-1] = pixels
    index = np.empty((height, width), dtype=np.int64)
    norms = (colors ** 2).sum(1)
    for step in range(width + 2 * (height - 1)):
        y = np.arange(max(0, (step - width + 2) // 2), min(height - 1, step // 2) + 1)
        x = step - 2 * y
        color = np.clip(work[y, x + 1], 0, 255)
        chosen = (norms - 2 * color @ colors.T).argmin(1)
        index[y, x] = chosen
        error = (color - colors[chosen]) * (strength / 16)
        work[y, x + 2] += error * 7
        work[y + 1, x] += error * 3
        work[y + 1, x + 1] += error * 5
        work[y + 1, x + 2] += error
    return index


# ─── Cleanup ─────────────────────────────────────────────────────────────────

def _clean_strays(index, pixels, colors) -> np.ndarray:
    """
    A block that matches none of its 8 neighbours is either a real detail (an
    eye highlight) or a blend that happened to land on a third palette color.
    It's a blend if its original color lies on the line between two of the
    neighbours: then it takes the closer one. Details are off that line.
    """
    height, width = index.shape
    around = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    padded = np.pad(index, 1, constant_values=-1)
    near = np.stack([padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width] for dy, dx in around])
    rows, cols = np.nonzero((near != index).all(0))
    if not len(rows):
        return index
    here, neighbours = pixels[rows, cols], near[:, rows, cols]
    best = np.full(len(rows), 0.0625, dtype=np.float32)     # off the line by < 1/4 its length
    result = index[rows, cols].copy()
    for i in range(8):
        for j in range(i + 1, 8):
            a, b = neighbours[i], neighbours[j]
            line = colors[b] - colors[a]
            length2 = (line ** 2).sum(1)
            t = ((here - colors[a]) * line).sum(1) / np.maximum(length2, 1e-6)
            off = ((here - colors[a] - line * t[:, None]) ** 2).sum(1) / np.maximum(length2, 1e-6)
            hit = (a >= 0) & (b >= 0) & (length2 > 0) & (t > 0) & (t < 1) & (off < best)
            best = np.where(hit, off, best)
            result = np.where(hit, np.where(t < 0.5, a, b), result)
    out = index.copy()
    out[rows, cols] = result
    return out
