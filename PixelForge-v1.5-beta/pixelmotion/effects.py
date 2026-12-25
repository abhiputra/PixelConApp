"""Efek visual.

Aturan utama: semua efek dihitung dari nomor frame `i` saja, bukan dari frame
sebelumnya. Karena `i` berulang tiap satu loop, frame terakhir selalu menyambung
ke frame pertama.

Bob, ghosting, echo, dan glitch bekerja di grid asli. CRT bekerja setelah gambar
diperbesar, karena scanline lebih tipis dari satu pixel art.
"""

from __future__ import annotations

import math

import numpy as np

from .layers import paste, shift
from .scene import MAX_BURSTS_PER_SECOND, Scene, Settings

# Urutan menyala pola dither Bayer 4x4, dinormalkan ke 0..1.
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16

# WCAG menghitung perubahan luminance >=10% sebagai kilatan. Redup 4% di nilai
# sRGB setara sekitar 9% luminance, jadi masih di bawah batas itu.
MAX_FLICKER = 0.04


def dither(shape: tuple[int, int], density: float) -> np.ndarray:
    """Pola titik dengan kepadatan 0..1, pengganti transparansi ala 8-bit."""
    height, width = shape
    tiled = np.tile(BAYER, (height // 4 + 1, width // 4 + 1))[:height, :width]
    return tiled < density


# --- Bob ---------------------------------------------------------------------


def bob_offset(i: int, s: Settings) -> int:
    """Posisi vertikal karakter di frame i: 0 (diam) sampai -bob (paling atas)."""
    wave = (1 - math.cos(2 * math.pi * (i % s.frames) / s.frames)) / 2
    return -math.floor(round(s.bob * wave, 6) + 0.5)


# --- Ghosting ----------------------------------------------------------------


def compose(scene: Scene, s: Settings, i: int) -> np.ndarray:
    """Background, lalu jejak ghosting, lalu karakter."""
    frame = scene.background
    if scene.character is None:
        return frame.copy()

    trails = math.ceil(s.ghosting * 3)
    lag = max(1, round(s.frames / 10))
    spread = max(1, round(scene.size[0] / 48))
    for k in range(trails, 0, -1):  # jejak terjauh digambar duluan
        # Jejak = posisi karakter beberapa frame lalu, sambil melayang ke samping.
        sway = round(spread * k * math.sin(2 * math.pi * (i % s.frames - k * lag) / s.frames))
        ghost = shift(scene.character, dx=sway, dy=bob_offset(i - k * lag, s))
        density = (0.35 + 0.4 * s.ghosting) * (1 - (k - 1) / 4)
        frame = paste(frame, ghost, where=dither(frame.shape[:2], density))
    return paste(frame, shift(scene.character, dy=bob_offset(i, s)))


# --- Echo --------------------------------------------------------------------


def echo(frame: np.ndarray, s: Settings, i: int) -> np.ndarray:
    """Salinan samar seluruh gambar, bergeser ke kanan seperti pantulan sinyal TV."""
    if s.echo == 0:
        return frame
    distance = max(2, round(frame.shape[1] * 0.06))
    drift = round(math.sin(2 * math.pi * (i % s.frames) / s.frames))
    copy = shift(frame, dx=distance + drift)
    # Pantulan menambah cahaya, jadi hanya muncul di atas area yang lebih gelap.
    brighter = copy.sum(-1, dtype=np.int32) > frame.sum(-1, dtype=np.int32)
    visible = brighter & dither(frame.shape[:2], 0.5 * s.echo)
    return np.where(visible[..., None], copy, frame)


# --- Glitch ------------------------------------------------------------------


def glitch_bursts(s: Settings) -> list[range]:
    """Jadwal burst dalam satu loop.

    Jarak antar awal burst minimal 1/3 detik, termasuk saat loop berulang, supaya
    tidak pernah lebih dari 3 kilatan per detik.
    """
    if s.glitch == 0:
        return []
    min_gap = math.ceil(s.fps / MAX_BURSTS_PER_SECOND)
    wanted = 1 + round(s.glitch * 1.5 * s.duration)
    count = min(wanted, s.frames // min_gap)
    length = max(1, round(0.16 * s.fps))
    # Mulai agak ke belakang supaya frame pertama (thumbnail) tetap bersih.
    starts = [(2 * k + 1) * s.frames // (2 * count) for k in range(count)]
    return [range(start, start + length) for start in starts]


def glitch(frame: np.ndarray, s: Settings, i: int) -> np.ndarray:
    i %= s.frames
    for number, burst in enumerate(glitch_bursts(s)):
        if i in burst:
            # Polanya ditahan selama satu burst: satu burst = satu kilatan.
            return _tear(frame, s, np.random.default_rng([s.seed, number]))
    return frame


def _tear(frame: np.ndarray, s: Settings, rng: np.random.Generator) -> np.ndarray:
    height, width = frame.shape[:2]
    split = max(1, round(width * 0.03 * s.glitch))
    out = frame.copy()
    out[..., 0] = shift(frame, dx=split)[..., 0]
    out[..., 2] = shift(frame, dx=-split)[..., 2]

    reach = max(2, round(width * 0.2 * s.glitch))
    for _ in range(2 + round(4 * s.glitch)):
        thickness = int(rng.integers(1, max(2, height // 10) + 1))
        top = int(rng.integers(0, max(1, height - thickness)))
        distance = int(rng.integers(1, reach + 1)) * int(rng.choice([-1, 1]))
        band = np.s_[top : top + thickness]
        out[band] = np.roll(out[band], distance, axis=1)
    return out


# --- CRT ---------------------------------------------------------------------


def crt_shade(size: tuple[int, int], scale: int, strength: float) -> np.ndarray:
    """Peta kecerahan (H*scale, W*scale) untuk scanline + vignette. 1.0 = tetap."""
    width, height = size
    # Vignette dihitung per pixel art dan dibuat 4 tingkat, jadi tetap kotak-kotak.
    y = (np.arange(height) + 0.5) / height * 2 - 1
    x = (np.arange(width) + 0.5) / width * 2 - 1
    corner = np.hypot(*np.meshgrid(x, y)) / math.sqrt(2)
    steps = np.clip(np.floor((corner - 0.55) / 0.15) + 1, 0, 3)
    shade = np.repeat(np.repeat(1 - 0.12 * strength * steps, scale, 0), scale, 1)

    # Satu garis gelap di bawah tiap baris pixel art.
    if scale >= 2:
        dark_rows = np.arange(height * scale) % scale >= scale - max(1, scale // 4)
        shade[dark_rows] *= 1 - 0.5 * strength
    return shade


def crt(big: np.ndarray, shade: np.ndarray, s: Settings, i: int) -> np.ndarray:
    flicker = 1 - MAX_FLICKER * s.crt * (i % s.frames % 2)
    return np.rint(big * (shade * flicker)[..., None]).astype(np.uint8)
