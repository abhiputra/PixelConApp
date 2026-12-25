"""
Frozen copy of core/fx.py from v1.3. DO NOT "fix" or optimize this file:
tests/test_fx.py uses it to prove that the faster v1.5 effects still give the
exact same still picture, byte for byte.

Post-processing shader-like effects for cinematic pixel art.

All effects are implemented as pure numpy/opencv operations on uint8 arrays —
no GPU required. Think of each function as a "shader pass" in a software
renderer: they modify the image in specific ways to simulate physical or
aesthetic phenomena from real CRT monitors, VHS tapes, and analog synthesis.

Each function returns a new PIL Image to keep the pipeline non-destructive.
"""

import numpy as np
import cv2
from PIL import Image
from typing import Optional


# ─── Helper ──────────────────────────────────────────────────────────────────

def _to_array(image: Image.Image) -> np.ndarray:
    return np.array(image.convert("RGB"), dtype=np.float32)

def _to_image(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


# ─── Effects ─────────────────────────────────────────────────────────────────

def crt_scanlines(
    image: Image.Image,
    intensity: float = 0.5,
    spacing: int = 2,
    curved: bool = False,
) -> Image.Image:
    """
    Simulate CRT monitor scanlines by darkening alternating rows.

    Real CRT phosphor rows have gaps between them; we approximate this
    by multiplying every nth row by a darkness factor. The curvature flag
    applies a slight barrel distortion to simulate the curved CRT glass.

    Args:
        intensity: 0 = no effect, 1 = rows go fully black
        spacing:   Rows between each scanline (1 = every row, 2 = every other)
        curved:    Apply mild CRT barrel distortion
    """
    arr = _to_array(image)
    h, w = arr.shape[:2]

    # Create a scanline mask — 1.0 everywhere except darkened rows
    mask = np.ones(h, dtype=np.float32)
    mask[::spacing] = 1.0 - intensity

    arr *= mask[:, np.newaxis, np.newaxis]  # broadcast across W and RGB

    if curved:
        arr = _apply_barrel_distortion(arr, strength=0.05)

    return _to_image(arr)


def _apply_barrel_distortion(arr: np.ndarray, strength: float = 0.05) -> np.ndarray:
    """Apply mild barrel (CRT) distortion using OpenCV remapping."""
    h, w = arr.shape[:2]
    cx, cy = w / 2, h / 2

    # Build a remap grid
    xs, ys = np.meshgrid(np.arange(w), np.arange(h))
    xn = (xs - cx) / cx
    yn = (ys - cy) / cy
    r2 = xn**2 + yn**2
    scale = 1 + strength * r2
    map_x = (xn * scale * cx + cx).astype(np.float32)
    map_y = (yn * scale * cy + cy).astype(np.float32)

    result = cv2.remap(
        arr.astype(np.uint8),
        map_x, map_y,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    ).astype(np.float32)
    return result


def rgb_glitch(
    image: Image.Image,
    h_offset: int = 3,
    v_offset: int = 0,
    glitch_rows: bool = True,
    glitch_intensity: float = 0.3,
    seed: int = 0,
) -> Image.Image:
    """
    RGB channel misregistration glitch effect.

    Simulates VHS tracking errors and CRT electron gun misalignment.
    The R and B channels are shifted horizontally (and optionally vertically)
    relative to G, creating the characteristic fringing on edges.
    The glitch_rows flag adds random row-level horizontal jitter.

    Args:
        h_offset:         Horizontal pixel offset for R/B channels
        v_offset:         Vertical pixel offset for R/B channels
        glitch_rows:      Add random row-level jitter
        glitch_intensity: How aggressively to jitter rows (0–1)
    """
    arr = _to_array(image)
    h, w = arr.shape[:2]
    result = arr.copy()

    # Shift R channel left/right
    if h_offset != 0 or v_offset != 0:
        result[:, :, 0] = np.roll(arr[:, :, 0], shift=h_offset, axis=1)
        result[:, :, 2] = np.roll(arr[:, :, 2], shift=-h_offset, axis=1)
        if v_offset:
            result[:, :, 0] = np.roll(result[:, :, 0], shift=v_offset, axis=0)
            result[:, :, 2] = np.roll(result[:, :, 2], shift=-v_offset, axis=0)

    # Row-level random jitter (like VHS tracking errors)
    if glitch_rows and glitch_intensity > 0:
        rng = np.random.default_rng(seed)
        n_glitch_rows = max(1, int(h * glitch_intensity * 0.15))
        row_indices = rng.choice(h, size=n_glitch_rows, replace=False)
        for row in row_indices:
            shift = int(rng.integers(-int(w * 0.05 * glitch_intensity),
                                      int(w * 0.05 * glitch_intensity) + 1))
            result[row] = np.roll(result[row], shift, axis=0)

    return _to_image(result)


def bloom(
    image: Image.Image,
    radius: int = 8,
    intensity: float = 0.4,
    threshold: float = 0.65,
) -> Image.Image:
    """
    Screen-space bloom — simulates light bleeding from bright areas.

    Classic technique: isolate bright pixels (above threshold), blur them
    with a Gaussian kernel, then additively blend back onto the original.
    This creates the "glowing" look of overexposed CRT phosphors.

    Args:
        radius:     Gaussian blur radius for the bloom spread
        intensity:  How much bloom to mix into the final image (0–1)
        threshold:  Luminance threshold — only pixels brighter than this bloom
    """
    arr = _to_array(image)

    # Extract bright regions only
    brightness = arr / 255.0
    bright_mask = np.max(brightness, axis=2) > threshold  # per-pixel bool mask

    bright_only = arr.copy()
    bright_only[~bright_mask] = 0

    # Gaussian blur the bright regions to spread the glow
    sigma = max(1.0, radius / 3.0)
    k_size = radius * 2 + 1
    blurred = cv2.GaussianBlur(bright_only, (k_size, k_size), sigma)

    # Additive blend: original + bloom
    result = arr + blurred.astype(np.float32) * intensity
    return _to_image(result)


def ghost_trail(
    image: Image.Image,
    offset_x: int = 6,
    offset_y: int = 2,
    alpha: float = 0.25,
    color_tint: tuple = (0, 220, 255),
    n_ghosts: int = 2,
) -> Image.Image:
    """
    Afterimage / ghost trail effect.

    Simulates phosphor persistence on CRT screens or motion blur in
    old anime where the background lingers behind moving subjects.
    Multiple semi-transparent copies of the image are offset and blended.

    Args:
        offset_x:   Horizontal offset per ghost layer (pixels)
        offset_y:   Vertical offset per ghost layer
        alpha:      Opacity of each ghost (0 = invisible, 1 = fully opaque)
        color_tint: RGB tint applied to ghost layers (default: cyan glow)
        n_ghosts:   Number of ghost layers to stack
    """
    arr = _to_array(image)
    result = arr.copy()

    tint = np.array(color_tint, dtype=np.float32) / 255.0

    for i in range(1, n_ghosts + 1):
        ghost = np.roll(arr, shift=offset_x * i, axis=1)
        ghost = np.roll(ghost, shift=offset_y * i, axis=0)

        # Apply tint by blending ghost color toward the tint color
        tint_strength = 0.4
        ghost = ghost * (1 - tint_strength) + tint[np.newaxis, np.newaxis, :] * 255.0 * tint_strength

        # Fade with distance
        layer_alpha = alpha * (0.6 ** (i - 1))
        result = result + ghost * layer_alpha

    return _to_image(result)


def chromatic_aberration(
    image: Image.Image,
    offset: int = 4,
    mode: str = "horizontal",
) -> Image.Image:
    """
    Chromatic aberration — channel fringing effect.

    Real chromatic aberration occurs when a lens refracts different
    wavelengths of light by different amounts. In old anime, this was
    sometimes introduced during video tape mastering. We simulate it by
    shifting the R and B channels in opposite directions relative to G.

    Args:
        offset: Pixel offset for R/B channels
        mode:   "horizontal" | "radial" (radial is more physically accurate)
    """
    arr = _to_array(image)
    h, w = arr.shape[:2]
    result = arr.copy()

    if mode == "horizontal":
        result[:, :, 0] = np.roll(arr[:, :, 0], offset, axis=1)   # R: shift right
        result[:, :, 2] = np.roll(arr[:, :, 2], -offset, axis=1)  # B: shift left

    elif mode == "radial":
        # Radial: scale each channel slightly differently from center
        # R expanded, B contracted
        for channel, scale in enumerate([1.006, 1.0, 0.994]):
            if scale == 1.0:
                continue
            cx, cy = w / 2.0, h / 2.0
            xs, ys = np.meshgrid(np.arange(w, dtype=np.float32),
                                  np.arange(h, dtype=np.float32))
            src_x = cx + (xs - cx) / scale
            src_y = cy + (ys - cy) / scale
            src_x = np.clip(src_x, 0, w - 1).astype(np.float32)
            src_y = np.clip(src_y, 0, h - 1).astype(np.float32)
            result[:, :, channel] = cv2.remap(
                arr[:, :, channel].astype(np.float32),
                src_x, src_y,
                cv2.INTER_LINEAR
            )

    return _to_image(result)


def vignette(
    image: Image.Image,
    intensity: float = 0.5,
    radius: float = 0.75,
    soft: float = 0.5,
) -> Image.Image:
    """
    Radial vignette — darken the edges, brighten the center.

    Standard technique for drawing attention inward. On retro monitors,
    this happened naturally due to phosphor coating falloff at the edges.
    In anime screenshots, it often came from optical capture artifacts.

    Args:
        intensity: Darkness at corners (0 = no effect, 1 = pure black)
        radius:    Where vignette starts as fraction of image half-diagonal
        soft:      How gradually the vignette falls off (higher = softer)
    """
    arr = _to_array(image)
    h, w = arr.shape[:2]

    cx, cy = w / 2.0, h / 2.0
    xs, ys = np.meshgrid(np.arange(w), np.arange(h))

    # Normalized distance from center (0 at center, ~1 at corner)
    dist = np.sqrt(((xs - cx) / cx) ** 2 + ((ys - cy) / cy) ** 2)

    # Smooth falloff starting at radius
    falloff = np.clip((dist - radius * (1 - soft)) / soft, 0, 1)
    vignette_mask = 1.0 - (falloff ** 2) * intensity

    arr *= vignette_mask[:, :, np.newaxis]
    return _to_image(arr)


def pixelate_noise(
    image: Image.Image,
    intensity: float = 0.08,
    seed: int = 0,
) -> Image.Image:
    """
    Add subtle luminance noise — simulates sensor noise or tape grain.
    Adds organic texture to flat pixel areas.
    """
    arr = _to_array(image)
    rng = np.random.default_rng(seed)
    noise = rng.uniform(-intensity * 255, intensity * 255, arr.shape).astype(np.float32)
    return _to_image(arr + noise)


def color_grade(
    image: Image.Image,
    shadows: tuple = (0, 0, 0),
    midtones: tuple = (0, 0, 0),
    highlights: tuple = (0, 0, 0),
    saturation: float = 1.0,
    contrast: float = 1.0,
) -> Image.Image:
    """
    Basic color grading: shadow/midtone/highlight tinting + saturation + contrast.
    Lets users push the image toward specific aesthetic moods (warm, cool, neon, etc.)
    """
    arr = _to_array(image)

    # Contrast (centered at 128)
    if contrast != 1.0:
        arr = (arr - 128.0) * contrast + 128.0

    # Saturation via luminance
    if saturation != 1.0:
        lum = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        arr = lum[:, :, np.newaxis] + saturation * (arr - lum[:, :, np.newaxis])

    # Color zone tinting
    normalized = np.clip(arr, 0, 255) / 255.0
    shadow_w = np.clip(1.0 - normalized * 3, 0, 1)
    highlight_w = np.clip((normalized - 0.67) * 3, 0, 1)
    midtone_w = np.clip(1.0 - shadow_w - highlight_w, 0, 1)

    for ch, (s, m, h) in enumerate(zip(shadows, midtones, highlights)):
        arr[:, :, ch] += (
            shadow_w[:, :, ch] * s
            + midtone_w[:, :, ch] * m
            + highlight_w[:, :, ch] * h
        )

    return _to_image(arr)


# ─── Effect registry ─────────────────────────────────────────────────────────

FX_REGISTRY = {
    "scanlines":   crt_scanlines,
    "glitch":      rgb_glitch,
    "bloom":       bloom,
    "ghost_trail": ghost_trail,
    "chroma_ab":   chromatic_aberration,
    "vignette":    vignette,
    "noise":       pixelate_noise,
}
