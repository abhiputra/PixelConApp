"""
core/palette.py
---------------
Color palette reduction and management.

Think of this like a data compression problem, but for color:
you're taking a continuous spectrum and forcing it into N "buckets".
How you choose those buckets (Median Cut vs K-Means vs Octree)
changes the aesthetic of the result dramatically.

- Median Cut:  Splits the color space at median boundaries. Tends to
               produce a well-balanced palette that represents all regions.
               The classic retro game approach.
- Octree:      Tree-based spatial subdivision. Fast, but can bias toward
               dominant colors. Used internally by many early image editors.
- K-Means:     Iterative cluster-finding. Lowest error of the three, and it
               keeps small but important colors (a red scarf, blue eyes) that
               Median Cut gives away to large smooth areas.
"""

from PIL import Image
import numpy as np
from scipy.spatial import KDTree
from typing import Optional


# --- Preset Palettes ---
# These are historically accurate or aesthetically iconic palettes

PRESET_PALETTES = {
    "Gameboy": [
        (15, 56, 15), (48, 98, 48), (139, 172, 15), (155, 188, 15)
    ],
    "CGA (4-color)": [
        (0, 0, 0), (85, 255, 255), (255, 85, 255), (255, 255, 255)
    ],
    "PICO-8": [
        (0, 0, 0), (29, 43, 83), (126, 37, 83), (0, 135, 81),
        (171, 82, 54), (95, 87, 79), (194, 195, 199), (255, 241, 232),
        (255, 0, 77), (255, 163, 0), (255, 236, 39), (0, 228, 54),
        (41, 173, 255), (131, 118, 156), (255, 119, 168), (255, 204, 170),
    ],
    "NES (subset)": [
        (0, 0, 0), (252, 252, 252), (188, 188, 188), (124, 124, 124),
        (248, 0, 0), (248, 120, 88), (0, 120, 248), (60, 188, 252),
        (0, 168, 0), (88, 216, 84), (248, 216, 0), (248, 248, 0),
        (140, 0, 248), (200, 76, 240), (248, 120, 248), (248, 56, 0),
    ],
    "Anime Retro": [
        (10, 8, 20), (30, 20, 50), (60, 40, 90), (100, 70, 130),
        (200, 150, 220), (255, 210, 240), (255, 255, 255),
        (240, 100, 140), (200, 60, 100), (140, 30, 70),
        (80, 160, 220), (40, 100, 180), (20, 60, 140),
        (255, 220, 100), (230, 170, 50), (180, 120, 30),
    ],
    "Vaporwave": [
        (10, 5, 25), (255, 99, 255), (255, 0, 128), (128, 0, 255),
        (0, 255, 255), (0, 128, 255), (255, 255, 100), (255, 150, 0),
        (50, 50, 80), (150, 100, 200), (200, 150, 255), (255, 220, 255),
    ],
    "Muted Ghibli": [
        (240, 235, 220), (210, 200, 180), (170, 160, 140), (130, 120, 100),
        (90, 80, 65), (55, 50, 40), (25, 20, 15),
        (180, 200, 160), (140, 170, 120), (100, 140, 80), (60, 100, 50),
        (200, 180, 150), (160, 140, 110), (220, 200, 170),
        (150, 180, 210), (100, 140, 180),
    ],

    # ── Added in v1.5 ────────────────────────────────────────────────────
    # Hardware palettes and one freely shared community palette.
    "Commodore 64": [
        (0, 0, 0), (255, 255, 255), (136, 0, 0), (170, 255, 238),
        (204, 68, 204), (0, 204, 85), (0, 0, 170), (238, 238, 119),
        (221, 136, 85), (102, 68, 0), (255, 119, 119), (51, 51, 51),
        (119, 119, 119), (170, 255, 102), (0, 136, 255), (187, 187, 187),
    ],
    "EGA": [
        (0, 0, 0), (0, 0, 170), (0, 170, 0), (0, 170, 170),
        (170, 0, 0), (170, 0, 170), (170, 85, 0), (170, 170, 170),
        (85, 85, 85), (85, 85, 255), (85, 255, 85), (85, 255, 255),
        (255, 85, 85), (255, 85, 255), (255, 255, 85), (255, 255, 255),
    ],
    "Sweetie 16": [     # by GrafxKid
        (26, 28, 44), (93, 39, 93), (177, 62, 83), (239, 125, 87),
        (255, 205, 117), (167, 240, 112), (56, 183, 100), (37, 113, 121),
        (41, 54, 111), (59, 93, 201), (65, 166, 246), (115, 239, 247),
        (244, 244, 244), (148, 176, 194), (86, 108, 134), (51, 60, 87),
    ],
    "Virtual Boy": [
        (0, 0, 0), (85, 0, 0), (170, 0, 0), (255, 0, 0),
    ],
    "Mono": [
        (0, 0, 0), (36, 36, 36), (73, 73, 73), (109, 109, 109),
        (146, 146, 146), (182, 182, 182), (219, 219, 219), (255, 255, 255),
    ],
    "Old Photo": [
        (36, 24, 16), (74, 52, 34), (112, 82, 54), (150, 116, 80),
        (186, 154, 114), (216, 190, 152), (238, 220, 190), (252, 244, 226),
    ],
    "Print (CMYK)": [
        (0, 0, 0), (0, 174, 239), (236, 0, 140), (255, 242, 0), (255, 255, 255),
    ],
}

# Single-hue ramps. Matching these by color distance crushes everything into
# one or two shades, so they are matched by brightness instead, see core/dither.py.
TONE_PALETTES = {"Gameboy", "Virtual Boy", "Mono", "Old Photo"}


# 1 = colors count by area, 0 = every color counts the same.
ACCENT_DAMPING = 0.75


def quantize_palette(
    image: Image.Image,
    n_colors: int = 32,
    method: str = "median_cut",
) -> tuple[Image.Image, list[tuple[int, int, int]]]:
    """
    Reduce image to n_colors using the specified quantization method.

    Args:
        image:    Input PIL Image
        n_colors: Target number of colors (2–256)
        method:   "kmeans" | "median_cut" | "octree"

    Returns:
        Tuple of (quantized RGB image, list of (R,G,B) palette colors)
    """
    n_colors = max(2, min(256, n_colors))
    rgb = image.convert("RGB")

    if method == "kmeans":
        colors = kmeans_palette(np.asarray(rgb), n_colors)
        return apply_preset_palette(rgb, colors), colors

    method_map = {
        "median_cut": Image.Quantize.MEDIANCUT,
        "octree":     Image.Quantize.FASTOCTREE,
    }
    quantized_p = rgb.quantize(
        colors=n_colors,
        method=method_map.get(method, Image.Quantize.MEDIANCUT),
        dither=Image.Dither.NONE,
    )

    # Images with fewer colors than n_colors give back a shorter palette.
    raw_palette = quantized_p.getpalette()
    n_colors = min(n_colors, len(raw_palette) // 3)
    palette_colors = [
        (raw_palette[i * 3], raw_palette[i * 3 + 1], raw_palette[i * 3 + 2])
        for i in range(n_colors)
    ]

    return quantized_p.convert("RGB"), palette_colors


def kmeans_palette(
    rgb: np.ndarray, n_colors: int, iterations: int = 8
) -> list[tuple[int, int, int]]:
    """
    At most n_colors colors, sorted dark to bright.

    Until v1.5 "K-Means" asked Pillow for libimagequant, which its normal
    builds don't include, and silently fell back to Median Cut. This is a
    real one, on a color histogram so the picture size hardly matters.

    K-means is only as good as its starting points. They come from cutting the
    color box where the cut removes the most variance (the idea behind Wu's
    quantizer), which Celebi (2011) found to be a strong, repeatable start.
    """
    pixels = rgb.reshape(-1, 3)
    packed = pixels.astype(np.uint32) @ np.array([65536, 256, 1], dtype=np.uint32)
    exact = np.unique(packed)
    if len(exact) <= n_colors:      # already pixel art: keep its own colors
        points = np.stack([exact >> 16, exact >> 8 & 255, exact & 255], axis=1)
        return _dark_to_bright(points)

    # 32 levels per channel; every bin remembers the true mean of its pixels.
    bins = (pixels >> 3).astype(np.int64) @ np.array([1024, 32, 1])
    count = np.bincount(bins, minlength=32768)
    used = np.flatnonzero(count)
    weight = count[used].astype(np.float64)
    points = np.stack([
        np.bincount(bins, weights=pixels[:, c], minlength=32768)[used] for c in range(3)
    ], axis=1) / weight[:, None]

    # By pixel count alone, a sky gradient gets five blues and the eyes none.
    # Damping the counts keeps small accents and costs a few percent accuracy.
    weight **= ACCENT_DAMPING

    boxes = [_best_cut(points, weight, np.arange(len(points)))]
    while len(boxes) < n_colors:
        widest = max(range(len(boxes)), key=lambda i: boxes[i][0])
        gain, _, parts = boxes[widest]
        if gain <= 0:
            break
        boxes[widest:widest + 1] = [_best_cut(points, weight, part) for part in parts]
    centers = np.array([
        np.average(points[members], axis=0, weights=weight[members]) for _, members, _ in boxes
    ])

    for _ in range(iterations):
        _, nearest = KDTree(centers).query(points)
        size = np.bincount(nearest, weights=weight, minlength=len(centers))
        for c in range(3):
            total = np.bincount(nearest, weights=weight * points[:, c], minlength=len(centers))
            centers[:, c] = np.where(size > 0, total / np.maximum(size, 1), centers[:, c])
    return _dark_to_bright(np.unique(np.rint(centers).astype(int), axis=0))


def _best_cut(points, weight, members):
    """(variance removed, members, two halves) for the best cut across one axis."""
    best = (0.0, members, None)
    for axis in range(3):
        order = members[np.argsort(points[members, axis], kind="stable")]
        value, w = points[order, axis], weight[order]
        left_w, left_sum = np.cumsum(w)[:-1], np.cumsum(w * value)[:-1]
        if not len(left_w):
            continue
        total_w, total = w.sum(), (w * value).sum()
        gain = (left_sum ** 2 / left_w + (total - left_sum) ** 2 / (total_w - left_w)
                - total ** 2 / total_w)
        gain[value[:-1] == value[1:]] = 0       # never cut between equal values
        at = int(gain.argmax())
        if gain[at] > best[0]:
            best = (float(gain[at]), members, (order[:at + 1], order[at + 1:]))
    return best


def _dark_to_bright(points) -> list[tuple[int, int, int]]:
    colors = [tuple(int(v) for v in p) for p in points]
    return sorted(colors, key=lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])


def apply_preset_palette(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
) -> Image.Image:
    """
    Force an image into an exact preset palette (no quantization, just snapping).
    Uses a KDTree for fast nearest-neighbor lookup in 3D RGB space.
    """
    pal_array = np.array(palette_colors, dtype=np.float32)
    tree = KDTree(pal_array)

    arr = np.array(image.convert("RGB"), dtype=np.float32)
    h, w = arr.shape[:2]

    flat = arr.reshape(-1, 3)
    _, indices = tree.query(flat, workers=-1)  # parallel query
    result = pal_array[indices].reshape(h, w, 3)

    return Image.fromarray(result.astype(np.uint8))
