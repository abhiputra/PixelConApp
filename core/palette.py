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
- K-Means:     Iterative cluster-finding. Produces perceptually optimal
               palettes but is computationally heavier. More "modern" feel.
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
}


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
        method:   "median_cut" | "octree" | "kmeans"

    Returns:
        Tuple of (quantized RGB image, list of (R,G,B) palette colors)
    """
    n_colors = max(2, min(256, n_colors))
    rgb = image.convert("RGB")

    method_map = {
        "median_cut": Image.Quantize.MEDIANCUT,
        "octree":     Image.Quantize.FASTOCTREE,
        "kmeans":     Image.Quantize.LIBIMAGEQUANT,  # Falls back if unavailable
    }
    pil_method = method_map.get(method, Image.Quantize.MEDIANCUT)

    try:
        quantized_p = rgb.quantize(
            colors=n_colors,
            method=pil_method,
            dither=Image.Dither.NONE,
        )
    except Exception:
        # LIBIMAGEQUANT not available, fall back to MEDIANCUT
        quantized_p = rgb.quantize(
            colors=n_colors,
            method=Image.Quantize.MEDIANCUT,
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


def build_palette_image_for_dither(
    palette_colors: list[tuple[int, int, int]]
) -> Image.Image:
    """
    Construct a Pillow P-mode (palette) image from a list of colors.
    This is used internally by the dithering engine to reference the palette.
    """
    n = len(palette_colors)
    flat = [val for color in palette_colors for val in color]
    flat += [0] * (256 * 3 - len(flat))  # Pad to full 256-color palette

    palette_img = Image.new("P", (1, 1))
    palette_img.putpalette(flat)
    return palette_img


def palette_to_kdtree(
    palette_colors: list[tuple[int, int, int]]
) -> KDTree:
    """Return a KDTree for fast nearest-palette-color lookup."""
    return KDTree(np.array(palette_colors, dtype=np.float32))


def snap_to_palette(
    arr: np.ndarray,
    tree: KDTree,
    palette_array: np.ndarray
) -> np.ndarray:
    """
    Vectorized palette snap for a numpy float32 array (H, W, 3).
    Returns a uint8 array.
    """
    h, w = arr.shape[:2]
    flat = np.clip(arr, 0, 255).reshape(-1, 3)
    _, indices = tree.query(flat, workers=-1)
    return palette_array[indices].reshape(h, w, 3).astype(np.uint8)
