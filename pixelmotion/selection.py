"""Seleksi karakter di grid asli. Tidak bergantung ke GUI apa pun."""

from __future__ import annotations

from collections import deque

import numpy as np

MODES = ("replace", "add", "subtract")


class Selection:
    def __init__(self, rgb: np.ndarray):
        self.rgb = np.asarray(rgb)[..., :3]
        self.mask = np.zeros(self.rgb.shape[:2], dtype=bool)
        self._history: list[np.ndarray] = []

    def wand(self, x: int, y: int, tolerance: float = 24, mode: str = "add") -> None:
        """Seleksi area bersebelahan yang warnanya mirip titik (x, y).

        tolerance: selisih terbesar yang diizinkan di tiap channel (0-255).
        """
        height, width = self.mask.shape
        if not (0 <= x < width and 0 <= y < height):
            return
        difference = np.abs(self.rgb.astype(np.int16) - self.rgb[y, x].astype(np.int16))
        similar = difference.max(-1) <= tolerance
        area = np.zeros_like(self.mask)
        area[y, x] = True
        queue = deque([(y, x)])
        while queue:
            row, col = queue.popleft()
            for r, c in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
                if 0 <= r < height and 0 <= c < width and similar[r, c] and not area[r, c]:
                    area[r, c] = True
                    queue.append((r, c))
        self._apply(area, mode)

    def brush(
        self,
        points: list[tuple[int, int]],
        radius: int = 0,
        mode: str = "add",
        new_stroke: bool = True,
    ) -> None:
        """Sapuan lewat titik-titik (x, y). radius 0 = satu pixel.

        new_stroke=False menyambung sapuan sebelumnya, jadi satu tarikan mouse
        dibatalkan dengan satu undo.
        """
        area = np.zeros_like(self.mask)
        rows, cols = np.ogrid[: area.shape[0], : area.shape[1]]
        for (x0, y0), (x1, y1) in zip(points, points[1:] or points):
            steps = max(abs(x1 - x0), abs(y1 - y0), 1)
            for step in range(steps + 1):
                x = round(x0 + (x1 - x0) * step / steps)
                y = round(y0 + (y1 - y0) * step / steps)
                area |= (cols - x) ** 2 + (rows - y) ** 2 <= radius**2
        self._apply(area, mode, remember=new_stroke)

    def rectangle(self, x0: int, y0: int, x1: int, y1: int, mode: str = "add") -> None:
        """Kotak, kedua sudutnya ikut terseleksi."""
        area = np.zeros_like(self.mask)
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        area[max(top, 0) : max(bottom + 1, 0), max(left, 0) : max(right + 1, 0)] = True
        self._apply(area, mode)

    def invert(self) -> None:
        """Berguna untuk: pilih background pakai wand, lalu balik."""
        self._apply(~self.mask, "replace")

    def clear(self) -> None:
        self._apply(np.zeros_like(self.mask), "replace")

    def undo(self) -> bool:
        """Batalkan langkah terakhir. False kalau tidak ada yang bisa dibatalkan."""
        if not self._history:
            return False
        self.mask = self._history.pop()
        return True

    def _apply(self, area: np.ndarray, mode: str, remember: bool = True) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        if remember:
            self._history.append(self.mask)
            del self._history[:-50]
        if mode == "replace":
            self.mask = area
        elif mode == "add":
            self.mask = self.mask | area
        else:
            self.mask = self.mask & ~area
