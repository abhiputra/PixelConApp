"""Menjalankan efek untuk satu loop penuh."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
from PIL import Image

from . import effects
from .scene import Scene, Settings


@dataclass(frozen=True)
class Animation:
    """Satu loop di grid asli. CRT baru dipasang saat diperbesar lewat at_scale()."""

    frames: list[np.ndarray]
    settings: Settings
    # Gambar RGBA di atas semua efek (misal kotak dialog): overlay(ukuran)(i).
    # Pakai ukuran output, supaya teksnya digambar tajam dan bukan hasil pembesaran.
    overlay: Callable[[tuple[int, int]], Callable[[int], Image.Image]] | None = None
    # Overlay boleh lebih panjang dari gerakannya: `repeats` loop gerakan utuh.
    repeats: int = 1

    @property
    def length(self) -> int:
        """Jumlah frame sampai semuanya berulang."""
        return len(self.frames) * self.repeats

    @property
    def duration(self) -> float:
        return self.length / self.settings.fps

    @property
    def size(self) -> tuple[int, int]:
        return self.frames[0].shape[1], self.frames[0].shape[0]

    def at_scale(self, scale: int) -> Iterator[np.ndarray]:
        """Frame siap tampil: diperbesar nearest-neighbor, CRT kalau aktif, lalu overlay."""
        draw = self.overlay((self.size[0] * scale, self.size[1] * scale)) if self.overlay else None
        motion = self._motion_at_scale(scale)
        if self.repeats > 1:
            motion = itertools.chain.from_iterable(itertools.repeat(list(motion), self.repeats))
        for i, big in enumerate(motion):
            if draw is not None:
                top = draw(i)
                image = Image.fromarray(big)
                image.paste(top, mask=top.getchannel("A"))
                big = np.array(image)
            yield big

    def _motion_at_scale(self, scale: int) -> Iterator[np.ndarray]:
        s = self.settings
        shade = effects.crt_shade(self.size, scale, s.crt) if s.crt else None
        for i, frame in enumerate(self.frames):
            big = frame.repeat(scale, axis=0).repeat(scale, axis=1)
            yield big if shade is None else effects.crt(big, shade, s, i)


def render_grid_frame(scene: Scene, settings: Settings, i: int) -> np.ndarray:
    frame = effects.compose(scene, settings, i)
    frame = effects.echo(frame, settings, i)
    return effects.glitch(frame, settings, i)


def render_frames(scene: Scene, settings: Settings | None = None) -> Animation:
    settings = settings or Settings()
    frames = [render_grid_frame(scene, settings, i) for i in range(settings.frames)]
    return Animation(frames, settings)
