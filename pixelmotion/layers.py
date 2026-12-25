"""Memisahkan karakter dari background, dan menggesernya."""

from __future__ import annotations

import numpy as np


def cut_out(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Ambil karakter saja. Alpha 0 atau 255, tanpa tepi setengah transparan."""
    if not mask.any():
        raise ValueError("character selection is empty")
    alpha = np.where(mask, 255, 0).astype(np.uint8)
    return np.dstack([np.where(mask[..., None], rgb, 0).astype(np.uint8), alpha])


def fill_hole(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Tambal area karakter dengan pixel background terdekat.

    Karakter hanya bergeser beberapa pixel, jadi yang terlihat cuma strip tipis di
    tepinya. Isian merambat dari tepi ke dalam. Kiri/kanan didahulukan supaya
    garis horizontal (lantai, cakrawala) tetap nyambung.
    """
    if mask.all():
        raise ValueError("the whole image is selected, no background left")
    out = rgb.copy()
    empty = mask.copy()
    while empty.any():
        source, was_empty = out.copy(), empty.copy()
        # (tujuan, asal): tiap pixel kosong mengambil warna dari tetangganya.
        for to, frm in (
            (np.s_[:, 1:], np.s_[:, :-1]),
            (np.s_[:, :-1], np.s_[:, 1:]),
            (np.s_[1:], np.s_[:-1]),
            (np.s_[:-1], np.s_[1:]),
        ):
            take = empty[to] & ~was_empty[frm]
            out[to][take] = source[frm][take]
            empty[to] &= ~take
    return out


def shift(layer: np.ndarray, dx: int = 0, dy: int = 0) -> np.ndarray:
    """Geser layer. Baris/kolom tepi diulang untuk mengisi sisi yang kosong.

    Kalau karakter terpotong tepi gambar, tubuhnya jadi memanjang, bukan bolong.
    Kalau tidak menyentuh tepi, yang diulang adalah pixel transparan.
    """
    height, width = layer.shape[:2]
    rows = np.clip(np.arange(height) - dy, 0, height - 1)
    cols = np.clip(np.arange(width) - dx, 0, width - 1)
    return layer[rows][:, cols]


def paste(base: np.ndarray, layer: np.ndarray, where: np.ndarray | None = None) -> np.ndarray:
    """Tempel layer RGBA di atas base RGB. `where` membatasi pixel yang ditempel."""
    visible = layer[..., 3] > 0
    if where is not None:
        visible &= where
    return np.where(visible[..., None], layer[..., :3], base)
