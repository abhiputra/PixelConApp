"""
core/dither.py
--------------
Dithering algorithms for retro color simulation.

Dithering is essentially a lie that your eyes want to believe:
by strategically placing pixels of nearby palette colors, you can
trick the visual system into perceiving smooth gradients even with
a brutally limited palette. Different methods create distinct aesthetics:

- Floyd-Steinberg: Organic, flowing error diffusion. Looks like real
  vintage scanning artifacts. Best for painterly or photo-derived art.
- Bayer/Ordered:   Rigid, patterned threshold matrix. The instantly
  recognizable "PS1 / GBA" look. Predictable and very pixel-art-coded.
- Blue Noise:      Randomized but spatially balanced dithering. Looks
  more natural than Bayer but less structured — somewhere between the two.
  Great for stylized modern-retro work.
- None:            Hard palette snap. Zero smoothing. Maximum crunch.
"""

import numpy as np
from PIL import Image
from core.palette import palette_to_kdtree, snap_to_palette, build_palette_image_for_dither

# ─── Bayer threshold matrices ───────────────────────────────────────────────

_BAYER_2x2 = np.array([
    [0, 2],
    [3, 1]
], dtype=np.float32) / 4.0

_BAYER_4x4 = np.array([
    [ 0,  8,  2, 10],
    [12,  4, 14,  6],
    [ 3, 11,  1,  9],
    [15,  7, 13,  5]
], dtype=np.float32) / 16.0

_BAYER_8x8 = np.array([
    [ 0, 32,  8, 40,  2, 34, 10, 42],
    [48, 16, 56, 24, 50, 18, 58, 26],
    [12, 44,  4, 36, 14, 46,  6, 38],
    [60, 28, 52, 20, 62, 30, 54, 22],
    [ 3, 35, 11, 43,  1, 33,  9, 41],
    [51, 19, 59, 27, 49, 17, 57, 25],
    [15, 47,  7, 39, 13, 45,  5, 37],
    [63, 31, 55, 23, 61, 29, 53, 21]
], dtype=np.float32) / 64.0

BAYER_MATRICES = {
    "2x2": _BAYER_2x2,
    "4x4": _BAYER_4x4,
    "8x8": _BAYER_8x8,
}

# ─── Dithering functions ─────────────────────────────────────────────────────

def no_dither(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
) -> Image.Image:
    """
    Palette snap with zero dithering. Raw, crunchy, maximum pixel fidelity.
    """
    arr = np.array(image.convert("RGB"), dtype=np.float32)
    pal = np.array(palette_colors, dtype=np.float32)
    tree = palette_to_kdtree(palette_colors)
    result = snap_to_palette(arr, tree, pal)
    return Image.fromarray(result)


def floyd_steinberg(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
) -> Image.Image:
    """
    Floyd-Steinberg error diffusion dithering.

    Uses Pillow's C-level implementation (fast) with our custom palette.
    The error matrix is:
              X   7/16
        3/16  5/16  1/16
    """
    palette_img = build_palette_image_for_dither(palette_colors)
    rgb = image.convert("RGB")

    # Pillow's quantize with FS uses the C backend — much faster than Python loops
    result = rgb.quantize(
        palette=palette_img,
        dither=Image.Dither.FLOYDSTEINBERG,
    )
    return result.convert("RGB")


def ordered_bayer(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
    matrix_size: str = "4x4",
    intensity: float = 1.0,
) -> Image.Image:
    """
    Bayer ordered dithering — fully vectorized via numpy.

    The Bayer matrix acts as a spatial threshold map: add a scaled version
    of it to the image before palette-snapping. This distributes quantization
    error in a structured, repeating pattern that creates that iconic
    retro-console look.

    Args:
        image:       Input PIL Image
        palette_colors: Target palette
        matrix_size: "2x2" | "4x4" | "8x8" (larger = finer grain pattern)
        intensity:   Dither strength (0.0 = off, 1.0 = normal, >1.0 = heavy)
    """
    bayer = BAYER_MATRICES.get(matrix_size, _BAYER_4x4)
    arr = np.array(image.convert("RGB"), dtype=np.float32)
    pal = np.array(palette_colors, dtype=np.float32)
    tree = palette_to_kdtree(palette_colors)

    h, w = arr.shape[:2]
    bh, bw = bayer.shape

    # Tile the Bayer matrix to cover the full image
    repeats_h = (h + bh - 1) // bh
    repeats_w = (w + bw - 1) // bw
    tiled = np.tile(bayer, (repeats_h, repeats_w))[:h, :w]

    # Offset = (threshold - 0.5) * scale
    # The scale factor of ~64 gives approximately ±32 offset in [0,255] space,
    # which is enough to bridge between palette colors without over-dithering
    scale = 64.0 * intensity
    threshold = (tiled - 0.5) * scale  # shape (H, W)

    # Apply threshold, then snap to palette
    arr_shifted = arr + threshold[:, :, np.newaxis]  # broadcast across channels
    result = snap_to_palette(arr_shifted, tree, pal)

    return Image.fromarray(result)


def blue_noise(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
    intensity: float = 0.7,
    seed: int = 42,
) -> Image.Image:
    """
    Blue noise dithering — approximated via high-pass filtered random noise.

    True blue noise requires a precomputed texture (expensive to generate).
    This approximation uses white noise passed through a high-pass filter,
    which produces spatially-balanced noise with most energy at high frequencies —
    the key property that makes blue noise look less structured than Bayer
    but more natural than white noise.

    Result: smoother than Bayer, more organic than Floyd-Steinberg,
    with a distinctly modern-retro aesthetic.
    """
    import cv2

    arr = np.array(image.convert("RGB"), dtype=np.float32)
    pal = np.array(palette_colors, dtype=np.float32)
    tree = palette_to_kdtree(palette_colors)
    h, w = arr.shape[:2]

    rng = np.random.default_rng(seed)

    # White noise in [-1, 1]
    white = rng.uniform(-1, 1, (h, w)).astype(np.float32)

    # High-pass: subtract low-frequency component (Gaussian blur)
    # This removes the DC component and low-frequency correlations,
    # leaving a noise texture weighted toward high spatial frequencies
    lowpass = cv2.GaussianBlur(white, (0, 0), sigmaX=2.0)
    blue_approx = white - lowpass

    # Normalize and scale to desired intensity range
    std = np.std(blue_approx) + 1e-8
    blue_approx = (blue_approx / std) * 32.0 * intensity

    arr_shifted = arr + blue_approx[:, :, np.newaxis]
    result = snap_to_palette(arr_shifted, tree, pal)

    return Image.fromarray(result)


# ─── Public interface ─────────────────────────────────────────────────────────

DITHER_MODES = {
    "None (Crisp)":        "none",
    "Floyd–Steinberg":     "floyd_steinberg",
    "Bayer 2×2":           "bayer_2x2",
    "Bayer 4×4":           "bayer_4x4",
    "Bayer 8×8":           "bayer_8x8",
    "Blue Noise":          "blue_noise",
}

def apply_dither(
    image: Image.Image,
    palette_colors: list[tuple[int, int, int]],
    mode: str = "floyd_steinberg",
    intensity: float = 1.0,
) -> Image.Image:
    """
    Unified dithering dispatch.

    Args:
        image:          Input PIL Image
        palette_colors: Target palette (list of RGB tuples)
        mode:           One of DITHER_MODES values
        intensity:      Dither strength for parametric modes (0.1–2.0)
    """
    if not palette_colors:
        return image.convert("RGB")

    if mode == "none":
        return no_dither(image, palette_colors)
    elif mode == "floyd_steinberg":
        return floyd_steinberg(image, palette_colors)
    elif mode == "bayer_2x2":
        return ordered_bayer(image, palette_colors, "2x2", intensity)
    elif mode == "bayer_4x4":
        return ordered_bayer(image, palette_colors, "4x4", intensity)
    elif mode == "bayer_8x8":
        return ordered_bayer(image, palette_colors, "8x8", intensity)
    elif mode == "blue_noise":
        return blue_noise(image, palette_colors, intensity)
    else:
        return no_dither(image, palette_colors)
