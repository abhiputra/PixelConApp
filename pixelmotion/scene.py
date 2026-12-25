"""Input: gambar jadi Scene (background + karakter) di grid asli, dan Settings."""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np
from PIL import Image

from . import layers

# GIF menyimpan delay per 10 ms, jadi hanya fps ini yang durasinya bisa tepat.
FPS_CHOICES = (10.0, 12.5, 20.0, 25.0)

# Batas WCAG 2.3.1: maksimal 3 kilatan per detik.
MAX_BURSTS_PER_SECOND = 3


@dataclass(frozen=True)
class Settings:
    bob: int = 2            # tinggi gerak naik-turun, dalam pixel grid asli (0-8)
    ghosting: float = 0.0   # jejak di belakang karakter
    echo: float = 0.0       # bayangan horizontal seluruh gambar, ala sinyal TV
    glitch: float = 0.0     # potongan baris geser + channel warna terpisah
    crt: float = 0.0        # scanline, vignette, flicker
    fps: float = 12.5
    frames: int = 20        # panjang satu loop, dalam frame
    seed: int = 0           # ganti angka ini untuk pola glitch yang lain

    def __post_init__(self):
        if self.fps not in FPS_CHOICES:
            raise ValueError(f"fps must be one of {FPS_CHOICES}, got {self.fps}")
        if not (isinstance(self.bob, int) and 0 <= self.bob <= 8):
            raise ValueError(f"bob must be a whole number from 0 to 8, got {self.bob}")
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name in ("ghosting", "echo", "glitch", "crt") and not 0 <= value <= 1:
                raise ValueError(f"{f.name} must be between 0 and 1, got {value}")
        shortest = math.ceil(0.4 * self.fps)
        if self.frames < shortest:
            raise ValueError(
                f"loop too short: at least {shortest} frames needed at {self.fps:g} fps"
            )

    @property
    def duration(self) -> float:
        """Durasi satu loop dalam detik."""
        return self.frames / self.fps


@dataclass(frozen=True)
class Scene:
    background: np.ndarray              # (H, W, 3) uint8
    character: np.ndarray | None = None  # (H, W, 4) uint8, alpha cuma 0 atau 255

    @property
    def size(self) -> tuple[int, int]:
        """(lebar, tinggi) dalam pixel grid asli."""
        return self.background.shape[1], self.background.shape[0]

    @classmethod
    def from_image(cls, image, mask=None, pixel_size: int = 1) -> "Scene":
        """Satu gambar + mask seleksi (True = karakter).

        Mask boleh seukuran gambar atau seukuran grid asli. Tanpa mask, seluruh
        gambar jadi background dan bob/ghosting tidak berpengaruh.
        """
        rgba = load_rgba(image)
        full_size = rgba.shape[:2]
        rgb = flatten(to_grid(rgba, pixel_size))
        if mask is None:
            return cls(rgb)

        mask = np.asarray(mask, dtype=bool)
        if mask.shape == full_size:
            mask = to_grid(mask, pixel_size)
        elif mask.shape != rgb.shape[:2]:
            raise ValueError(
                f"mask size {mask.shape[::-1]} matches neither the image "
                f"{full_size[::-1]} nor the grid {rgb.shape[1::-1]}"
            )
        return cls(layers.fill_hole(rgb, mask), layers.cut_out(rgb, mask))

    @classmethod
    def from_layers(cls, background, character, pixel_size: int = 1) -> "Scene":
        """Dua gambar berukuran sama. Karakter wajib punya area transparan."""
        bg, char = load_rgba(background), load_rgba(character)
        if bg.shape != char.shape:
            raise ValueError(
                f"background {bg.shape[1::-1]} and character "
                f"{char.shape[1::-1]} must be the same size"
            )
        char = to_grid(char, pixel_size)
        opaque = char[..., 3] >= 128
        if opaque.all():
            raise ValueError("character image has no transparent area")
        if not opaque.any():
            raise ValueError("character image is fully transparent")
        return cls(flatten(to_grid(bg, pixel_size)), layers.cut_out(char[..., :3], opaque))


def load_rgba(image) -> np.ndarray:
    """Path, PIL Image, atau array numpy jadi array RGBA uint8."""
    if isinstance(image, (str, Path)):
        with Image.open(image) as opened:
            return np.array(opened.convert("RGBA"))
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    return np.array(image.convert("RGBA"))


def flatten(rgba: np.ndarray) -> np.ndarray:
    """Buang alpha: area transparan jadi hitam."""
    alpha = rgba[..., 3:].astype(np.uint16)
    return ((rgba[..., :3] * alpha + 127) // 255).astype(np.uint8)


def to_grid(array: np.ndarray, pixel_size: int) -> np.ndarray:
    """Kecilkan ke grid asli dengan mengambil titik tengah tiap sel.

    Kebalikan dari core.pixelate: kalau ukuran gambar tidak habis dibagi
    pixel_size, PixelForge meratakan sisanya, jadi lebar sel tidak seragam.
    """
    height, width = array.shape[:2]
    if pixel_size < 1 or pixel_size > min(height, width):
        raise ValueError(f"pixel_size {pixel_size} makes no sense for {width}x{height}")
    grid_h, grid_w = height // pixel_size, width // pixel_size
    rows = ((np.arange(grid_h) + 0.5) * height / grid_h).astype(int)
    cols = ((np.arange(grid_w) + 0.5) * width / grid_w).astype(int)
    return array[rows][:, cols]


def detect_pixel_size(*images) -> int:
    """Tebak berapa kali gambar sudah diperbesar, dari jarak antar batas warna.

    Hanya akurat untuk PNG yang diperbesar nearest-neighbor. JPEG atau gambar
    yang di-blur menghasilkan 1.
    """
    size = 0
    for image in images:
        array = load_rgba(image).astype(np.int16)
        size = math.gcd(size, *array.shape[:2])
        for axis in (0, 1):
            other = tuple(i for i in range(3) if i != axis)
            edges = np.flatnonzero(np.diff(array, axis=axis).any(axis=other)) + 1
            size = math.gcd(size, *edges.tolist())
    # Gambar satu warna polos tidak punya batas warna untuk diukur.
    return size if size < min(array.shape[:2]) else 1
