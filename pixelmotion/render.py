"""Menjalankan efek untuk satu loop penuh."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from . import effects
from .scene import Scene, Settings


@dataclass(frozen=True)
class Animation:
    """Satu loop di grid asli. Tampilan akhirnya baru dibuat lewat at_scale()."""

    frames: list[np.ndarray]
    settings: Settings
    # Gambar RGBA di atas semua efek (misal kotak dialog): overlay(ukuran)(i).
    # Pakai ukuran output, supaya teksnya digambar tajam dan bukan hasil pembesaran.
    overlay: Callable[[tuple[int, int]], Callable[[int], Image.Image]] | None = None
    # Overlay boleh lebih panjang dari gerakannya: `repeats` loop gerakan utuh.
    repeats: int = 1
    # Pengganti pembesaran biasa: look(frame grid, i, skala) -> gambar besar.
    # Dipanggil dari beberapa thread, jadi hasilnya cuma boleh tergantung `i`.
    look: Callable[[np.ndarray, int, int], np.ndarray] | None = None
    workers: int = 1
    # Hasil render skala terakhir. GIF membaca semua frame dua kali.
    _rendered: dict[int, list[np.ndarray]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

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
        """Frame siap tampil: diperbesar + `look`, CRT kalau aktif, lalu overlay."""
        draw = self.overlay((self.size[0] * scale, self.size[1] * scale)) if self.overlay else None
        for i, big in enumerate(self._motion_at_scale(scale)):
            if draw is not None:
                top = draw(i)
                image = Image.fromarray(big)
                image.paste(top, mask=top.getchannel("A"))
                big = np.array(image)
            yield big

    def _motion_at_scale(self, scale: int) -> Iterator[np.ndarray]:
        done = self._rendered.get(scale)
        if done is None:
            done = []
            for big in self._render(scale):     # langsung diteruskan, supaya progress jalan
                done.append(big)
                yield big
            self._rendered.clear()
            self._rendered[scale] = done
        else:
            yield from done
        for _ in range(self.repeats - 1):
            yield from done

    def _render(self, scale: int) -> Iterator[np.ndarray]:
        s = self.settings
        shade = effects.crt_shade(self.size, scale, s.crt) if s.crt else None

        def one(i: int) -> np.ndarray:
            if self.look is None:
                big = self.frames[i].repeat(scale, axis=0).repeat(scale, axis=1)
            else:
                big = self.look(self.frames[i], i, scale)
            return big if shade is None else effects.crt(big, shade, s, i)

        if self.workers == 1:
            yield from map(one, range(len(self.frames)))
            return
        with ThreadPoolExecutor(self.workers) as pool:
            jobs = deque(pool.submit(one, i) for i in range(len(self.frames)))
            try:
                while jobs:
                    yield jobs.popleft().result()
            finally:    # dibatalkan atau error: jangan kerjakan sisanya
                for job in jobs:
                    job.cancel()


def render_grid_frame(scene: Scene, settings: Settings, i: int) -> np.ndarray:
    frame = effects.compose(scene, settings, i)
    frame = effects.echo(frame, settings, i)
    return effects.glitch(frame, settings, i)


def render_frames(scene: Scene, settings: Settings | None = None) -> Animation:
    settings = settings or Settings()
    frames = [render_grid_frame(scene, settings, i) for i in range(settings.frames)]
    return Animation(frames, settings)
