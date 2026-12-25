"""
core/fx.py
----------
Post-processing effects, shared by STILL and ANIMATE.

Think of each function as a "shader pass": array in, array out, both
(H, W, 3) uint8. No GPU, only numpy and OpenCV.

One set of effects, two uses
----------------------------
Every effect takes a Clock. STILL passes a stopped clock and gets exactly the
picture it always got: tests/test_fx.py compares against a frozen copy of the
v1.3 code, byte for byte. ANIMATE passes the frame number, and the effect moves
around that same picture:

  scanlines      a soft bright bar rolls down once per loop
  bloom          the glow breathes
  glitch         new tears in short bursts, at most 3 per second
  chroma, ghost  the offsets swing out and back
  grain, VHS     new noise every frame
  palette cycle  colors walk along the palette and back
  dither fade    the dot pattern thickens and thins

Two rules make the loop seamless: an effect may only depend on the frame number
(never on the previous frame), and frame 0 is the still picture.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields, replace
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

# WCAG 2.3.1: nothing may flash more than three times in one second.
MAX_BURSTS_PER_SECOND = 3


@dataclass
class FXConfig:
    """Settings for each effect. Sizes are in pixels of the RESULT image."""
    scanlines_enabled: bool = False
    scanlines_intensity: float = 0.4
    scanlines_spacing: int = 2

    glitch_enabled: bool = False
    glitch_h_offset: int = 3
    glitch_intensity: float = 0.3

    bloom_enabled: bool = False
    bloom_radius: int = 8
    bloom_intensity: float = 0.4

    ghost_enabled: bool = False
    ghost_offset_x: int = 6
    ghost_offset_y: int = 2
    ghost_alpha: float = 0.25

    chroma_ab_enabled: bool = False
    chroma_ab_offset: int = 4

    vignette_enabled: bool = False
    vignette_intensity: float = 0.5

    noise_enabled: bool = False
    noise_intensity: float = 0.06

    # New in v1.5
    vhs_enabled: bool = False
    vhs_intensity: float = 0.5

    palette_cycle_enabled: bool = False
    palette_cycle_shift: int = 2

    dither_fade_enabled: bool = False
    dither_fade_amount: float = 0.4

    def at_scale(self, factor: float) -> "FXConfig":
        """The same look when blocks are drawn `factor` times larger or smaller."""
        if factor == 1:
            return self

        def size(pixels, minimum=1):
            return max(minimum, round(pixels * factor))

        return replace(
            self,
            # Spacing 1 would darken every row, which is no longer a scanline.
            scanlines_spacing=size(self.scanlines_spacing, 2),
            glitch_h_offset=size(self.glitch_h_offset),
            bloom_radius=size(self.bloom_radius),
            ghost_offset_x=size(self.ghost_offset_x),
            ghost_offset_y=size(self.ghost_offset_y),
            chroma_ab_offset=size(self.chroma_ab_offset),
        )

    def any_enabled(self) -> bool:
        return any(getattr(self, f.name) for f in fields(self) if f.name.endswith("_enabled"))


@dataclass(frozen=True)
class Clock:
    """Where we are in the loop. The default is a stopped clock: a still picture."""
    frame: int = 0
    frames: int = 1
    fps: float = 12.5
    motion: float = 0.0     # 0 = effects stand still, 1 = full movement
    seed: int = 0           # another number, another set of glitches

    @property
    def phase(self) -> float:
        """0..1 through the loop."""
        return self.frame % self.frames / self.frames

    @property
    def tick(self) -> int:
        """Number for per-frame randomness. Always 0 in a still picture."""
        return self.frame % self.frames if self.motion else 0

    def swing(self) -> float:
        """0 at frame 0, smoothly up to `motion` halfway through, and back."""
        return self.motion * (1 - math.cos(2 * math.pi * self.phase)) / 2

    def burst(self) -> int:
        """0 = calm, otherwise the number of the glitch burst we're in."""
        if not self.motion:
            return 0
        gap = math.ceil(self.fps / MAX_BURSTS_PER_SECOND)
        wanted = 1 + round(1.5 * self.motion * self.frames / self.fps)
        count = min(wanted, self.frames // gap)
        length = max(1, round(0.16 * self.fps))
        for number in range(count):
            start = (2 * number + 1) * self.frames // (2 * count)
            if start <= self.frame % self.frames < start + length:
                return number + 1
        return 0


STILL = Clock()


# ─── On the block grid (one pixel = one block, palette colors only) ──────────

def palette_cycle(
    grid: np.ndarray, palette: list, shift: int = 2, clock: Clock = STILL
) -> np.ndarray:
    """
    Swap colors for others from the same palette, like 90s water and neon signs.

    Only colorful entries take part, ordered by hue. Cycling everything would
    also swap ink with white, which is a strobe light and not an effect.
    """
    ring = _hue_ring([tuple(c) for c in palette])
    # Out and back instead of around: a loop is rarely a multiple of the ring.
    # Every step may change the brightness of large areas, and two opposite
    # changes count as one flash. The swing is fastest halfway (pi times the
    # average), so short loops have to travel less far.
    travel = min(shift, MAX_BURSTS_PER_SECOND / math.pi * clock.frames / clock.fps)
    steps = round(shift - 2 * travel * clock.swing())
    if len(ring) < 2 or steps % len(ring) == 0:
        return grid
    out = grid.copy()
    packed = _pack(grid)
    for position, color in enumerate(ring):
        target = ring[(position + steps) % len(ring)]
        out[packed == (color[0] << 16 | color[1] << 8 | color[2])] = target
    return out


def _hue_ring(palette: list) -> list:
    import colorsys
    colorful = [c for c in dict.fromkeys(palette) if max(c) - min(c) >= 48]
    return sorted(colorful, key=lambda c: colorsys.rgb_to_hsv(*(v / 255 for v in c))[0])


def _pack(rgb: np.ndarray) -> np.ndarray:
    r, g, b = (rgb[..., c].astype(np.uint32) for c in range(3))
    return r << 16 | g << 8 | b


_BAYER_4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16


def dither_fade(grid: np.ndarray, amount: float = 0.4, clock: Clock = STILL) -> np.ndarray:
    """Darken a dot pattern of blocks, as if the picture is fading in or out."""
    height, width = grid.shape[:2]
    density = amount * (1 - clock.swing())
    dots = np.tile(_BAYER_4, (height // 4 + 1, width // 4 + 1))[:height, :width] < density
    out = grid.copy()
    out[dots] = (out[dots] * 0.3).astype(np.uint8)
    return out


def apply_grid_fx(
    grid: np.ndarray, palette: list, fx: FXConfig, clock: Clock = STILL
) -> np.ndarray:
    if fx.palette_cycle_enabled:
        grid = palette_cycle(grid, palette, fx.palette_cycle_shift, clock)
    if fx.dither_fade_enabled:
        grid = dither_fade(grid, fx.dither_fade_amount, clock)
    return grid


# ─── On the enlarged picture ─────────────────────────────────────────────────

def _to_uint8(arr: np.ndarray) -> np.ndarray:
    return np.clip(arr, 0, 255).astype(np.uint8)


def crt_scanlines(
    arr: np.ndarray, intensity: float = 0.5, spacing: int = 2, clock: Clock = STILL
) -> np.ndarray:
    """Darken every nth row, like the gaps between CRT phosphor rows."""
    height = len(arr)
    gain = np.ones(height, dtype=np.float32)
    gain[::spacing] = 1.0 - intensity
    if clock.motion:
        # Moving the thin lines themselves would flicker. A real tube shows a
        # wide, faint "hum bar" instead. It fades in, so frame 0 has none.
        offset = (np.arange(height) / height - clock.phase + 0.5) % 1 - 0.5
        bar = np.exp(-(offset / 0.12) ** 2) * math.sin(math.pi * clock.phase)
        gain *= (1 + 0.12 * clock.motion * bar).astype(np.float32)
    return _to_uint8(arr * gain[:, None, None])


def bloom(
    arr: np.ndarray, radius: int = 8, intensity: float = 0.4,
    threshold: float = 0.65, clock: Clock = STILL,
) -> np.ndarray:
    """Light bleeding from bright areas: isolate, blur, add back."""
    # Same as max(channel / 255) > threshold, without leaving uint8.
    brightest = cv2.max(cv2.max(arr[..., 0], arr[..., 1]), arr[..., 2])
    table = np.arange(256, dtype=np.float32) / 255.0 > threshold
    bright = np.where(table[brightest][..., None], arr, 0).astype(np.float32)
    size = radius * 2 + 1
    glow = cv2.GaussianBlur(bright, (size, size), max(1.0, radius / 3.0))
    return _to_uint8(arr + glow * (intensity * (1 + 0.5 * clock.swing())))


def rgb_glitch(
    arr: np.ndarray, h_offset: int = 3, glitch_intensity: float = 0.3, clock: Clock = STILL
) -> np.ndarray:
    """VHS mistracking: red and blue slide apart, some rows slip sideways."""
    height, width = arr.shape[:2]
    burst = clock.burst()
    if burst:
        h_offset = round(h_offset * (1 + clock.motion))
    out = _split_channels(arr, h_offset)
    if glitch_intensity <= 0:
        return out

    # The pattern is held during a burst: one burst = one flash.
    rng = np.random.default_rng([clock.seed, burst] if clock.seed or burst else 0)
    reach = int(width * 0.05 * glitch_intensity)
    for row in rng.choice(height, size=max(1, int(height * glitch_intensity * 0.15)), replace=False):
        out[row] = np.roll(out[row], int(rng.integers(-reach, reach + 1)), axis=0)
    if burst:       # whole bands on top of the single rows
        for _ in range(2 + round(4 * glitch_intensity)):
            top = int(rng.integers(0, height))
            band = slice(top, top + int(rng.integers(1, max(2, height // 12))))
            slip = int(rng.integers(-2 * reach - 2, 2 * reach + 3) * clock.motion)
            out[band] = np.roll(out[band], slip, axis=1)
    return out


def _split_channels(arr: np.ndarray, offset: int) -> np.ndarray:
    """Red to the right, blue to the left. Wraps around."""
    out = arr.copy()
    offset %= arr.shape[1]
    if offset:
        out[:, offset:, 0], out[:, :offset, 0] = arr[:, :-offset, 0], arr[:, -offset:, 0]
        out[:, :-offset, 2], out[:, -offset:, 2] = arr[:, offset:, 2], arr[:, :offset, 2]
    return out


def chromatic_aberration(arr: np.ndarray, offset: int = 4, clock: Clock = STILL) -> np.ndarray:
    """Color fringes on edges, as from a cheap lens."""
    return _split_channels(arr, round(offset * (1 + 0.75 * clock.swing())))


def ghost_trail(
    arr: np.ndarray, offset_x: int = 6, offset_y: int = 2, alpha: float = 0.25,
    clock: Clock = STILL, tint: tuple = (0, 220, 255), n_ghosts: int = 2,
) -> np.ndarray:
    """Faint shifted copies on top, like slow phosphor."""
    swing = clock.swing()
    offset_x, offset_y = round(offset_x * (1 - 1.5 * swing)), round(offset_y * (1 - 2 * swing))
    height, width = arr.shape[:2]
    values = np.arange(256, dtype=np.float32)
    tint_part = np.array(tint, dtype=np.float32) / 255.0 * 255.0 * 0.4
    out = arr.astype(np.float32)
    for i in range(1, n_ghosts + 1):
        # All math depends on one byte, so it becomes a 256-entry table.
        table = (values[:, None] * (1 - 0.4) + tint_part) * (alpha * 0.6 ** (i - 1))
        ghost = np.roll(arr, (offset_y * i % height, offset_x * i % width), axis=(0, 1))
        for c in range(3):
            out[..., c] += table[:, c].astype(np.float32)[ghost[..., c]]
    return _to_uint8(out)


def vignette(
    arr: np.ndarray, intensity: float = 0.5, radius: float = 0.75, soft: float = 0.5
) -> np.ndarray:
    """Darken the corners. The only effect that never moves."""
    mask = _vignette_mask(arr.shape[0], arr.shape[1], intensity, radius, soft)
    # Through float32 on purpose: that's how v1.3 rounded.
    return (arr * mask).astype(np.float32).astype(np.uint8)


@lru_cache(maxsize=4)
def _vignette_mask(height, width, intensity, radius, soft) -> np.ndarray:
    x = (np.arange(width) - width / 2.0) / (width / 2.0)
    y = (np.arange(height) - height / 2.0) / (height / 2.0)
    distance = np.sqrt(x[None, :] ** 2 + y[:, None] ** 2)
    falloff = np.clip((distance - radius * (1 - soft)) / soft, 0, 1)
    return (1.0 - (falloff ** 2) * intensity)[..., None]


def film_grain(arr: np.ndarray, intensity: float = 0.08, clock: Clock = STILL) -> np.ndarray:
    """Tape grain on flat areas."""
    rng = np.random.default_rng([clock.seed, clock.tick] if clock.seed or clock.tick else 0)
    noise = rng.uniform(-intensity * 255, intensity * 255, arr.shape).astype(np.float32)
    return _to_uint8(arr + noise)


def vhs_tape(
    arr: np.ndarray, intensity: float = 0.5, clock: Clock = STILL, scale: float = 1.0
) -> np.ndarray:
    """
    What a worn VHS tape does to a picture.

    VHS stores brightness fairly sharp and color very coarsely, so the effect
    has to split the two (YCrCb) and treat them differently: color is smeared
    and arrives late, brightness gets overshoot at edges. Then the mechanics:
    lines that don't start in the same place, the torn strip at the bottom where
    the heads switch, and white specks where the tape lost its coating.

    scale: size of a tape line in picture pixels.
    """
    height, width = arr.shape[:2]
    line = max(1, round(2 * scale))
    rows = height // line + 1
    rng = np.random.default_rng([clock.seed, clock.tick, 86])

    ycc = cv2.cvtColor(arr, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    smear = max(1, round(width * 0.02 * intensity))
    color = cv2.blur(ycc[..., 1:], (2 * smear + 1, 1), borderType=cv2.BORDER_REPLICATE)
    delay = np.clip(np.arange(width) - smear // 2 - 1, 0, width - 1)
    color = color[:, delay]
    luma = ycc[..., 0]
    soft = cv2.blur(luma, (2 * line + 1, 1), borderType=cv2.BORDER_REPLICATE)
    luma = luma + (luma - soft) * intensity

    # Side-to-side wobble per tape line: two slow waves plus a little chance.
    number = np.arange(rows)
    wave = 2 * math.pi * clock.phase if clock.motion else 0.0
    wobble = (np.sin(number * 0.09 + wave) * 0.5 + np.sin(number * 0.31 + 2 * wave) * 0.25
              + rng.uniform(-0.5, 0.5, rows)) * intensity * 0.004 * width
    torn = max(1, round(rows * 0.035))
    wobble[rows - torn:] += np.linspace(0, 0.12 * width * intensity, torn)
    source = np.arange(width)[None, :] - np.rint(np.repeat(wobble, line)[:height, None]).astype(int)
    source = np.clip(source, 0, width - 1)
    luma = np.take_along_axis(luma, source, axis=1)
    color = np.take_along_axis(color, source[..., None], axis=1)

    # Noise is drawn as short horizontal dashes, never as single dots.
    dash = max(1, 3 * line)
    speckle = rng.normal(0, 1, (rows, width // dash + 1)).astype(np.float32)
    speckle = np.repeat(np.repeat(speckle, line, 0)[:height], dash, 1)[:, :width]
    strength = np.full(height, 9.0 * intensity, dtype=np.float32)
    strength[(rows - torn) * line:] = 70 * intensity
    luma = luma + speckle * strength[:, None]
    for _ in range(rng.integers(1, 3 + round(5 * intensity))):
        top, left = int(rng.integers(0, height)), int(rng.integers(0, width))
        length = int(width * rng.uniform(0.02, 0.10))
        spot = luma[top:top + line, left:left + length]
        spot += (235 - spot) * np.linspace(0.9 * intensity, 0, spot.shape[1], dtype=np.float32)

    out = np.dstack([luma * (1 - 0.06 * intensity) + 8 * intensity, color])
    return cv2.cvtColor(_to_uint8(out), cv2.COLOR_YCrCb2RGB)


def apply_fx(
    arr: np.ndarray, fx: FXConfig, clock: Clock = STILL, scale: float = 1.0, check=lambda: None
) -> np.ndarray:
    """
    The whole chain on one picture.

    scale: how much larger the blocks are drawn than in the still RESULT, so a
           loop exported at another size has the same look.
    check: called between effects; may raise to cancel.
    """
    fx = fx.at_scale(scale)
    # VHS comes first: the tape was recorded before the TV showed it.
    chain = (
        (fx.vhs_enabled, lambda a: vhs_tape(a, fx.vhs_intensity, clock, scale)),
        (fx.scanlines_enabled,
         lambda a: crt_scanlines(a, fx.scanlines_intensity, fx.scanlines_spacing, clock)),
        (fx.bloom_enabled, lambda a: bloom(a, fx.bloom_radius, fx.bloom_intensity, clock=clock)),
        (fx.glitch_enabled, lambda a: rgb_glitch(a, fx.glitch_h_offset, fx.glitch_intensity, clock)),
        (fx.chroma_ab_enabled, lambda a: chromatic_aberration(a, fx.chroma_ab_offset, clock)),
        (fx.ghost_enabled,
         lambda a: ghost_trail(a, fx.ghost_offset_x, fx.ghost_offset_y, fx.ghost_alpha, clock)),
        (fx.vignette_enabled, lambda a: vignette(a, fx.vignette_intensity)),
        (fx.noise_enabled, lambda a: film_grain(a, fx.noise_intensity, clock)),
    )
    for enabled, effect in chain:
        if enabled:
            arr = effect(arr)
            check()
    return arr


# ─── Color grading ───────────────────────────────────────────────────────────

def color_grade(image: Image.Image, saturation: float = 1.0, contrast: float = 1.0) -> Image.Image:
    """Contrast around mid gray, then saturation around luminance."""
    arr = np.array(image.convert("RGB"), dtype=np.float32)
    return Image.fromarray(_to_uint8(_grade(arr, 0, contrast, saturation)))


def adjust(rgb: np.ndarray, brightness: float = 0, contrast: float = 1, saturation: float = 1) -> np.ndarray:
    """
    Tune the block colors BEFORE the palette is chosen. The result still only
    has palette colors, so this steers which ones a surface lands on.
    """
    if (brightness, contrast, saturation) == (0, 1, 1):
        return rgb
    return _to_uint8(np.rint(_grade(rgb.astype(np.float32), brightness, contrast, saturation)))


def _grade(arr, brightness, contrast, saturation):
    arr = (arr + brightness - 128.0) * contrast + 128.0
    if saturation != 1.0:
        luma = (arr @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32))[..., None]
        arr = luma + saturation * (arr - luma)
    return arr
