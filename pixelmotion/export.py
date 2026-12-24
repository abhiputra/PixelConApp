"""Menyimpan animasi ke GIF dan MP4."""

from __future__ import annotations

import itertools
import math
import subprocess
import tempfile
import warnings
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image

from .render import Animation

CANVAS_PRESETS = {
    "story": (1080, 1920),
    "portrait": (1080, 1350),
    "square": (1080, 1080),
}


# --- GIF ---------------------------------------------------------------------


def save_gif(anim: Animation, path, scale: int | None = None, on_progress=None) -> Path:
    """Simpan GIF yang loop terus. Lossless selama total warnanya <= 256.

    on_progress(selesai, total) boleh melempar exception untuk membatalkan.
    """
    path = Path(path)
    if scale is None:
        # Sebesar mungkin sampai sisi terpanjang 800 px. CRT butuh minimal 2x.
        scale = max(2 if anim.settings.crt else 1, 800 // max(anim.size))
    elif scale < 1:
        raise ValueError("scale must be at least 1")

    # Satu palet untuk semua frame, supaya warna tidak berkedip antar frame.
    # Frame dibuat dua kali (hitung warna, lalu simpan) supaya hemat memori.
    counts: dict[int, int] = {}
    for number, frame in enumerate(anim.at_scale(scale), 1):
        for color, count in zip(*np.unique(_pack(frame), return_counts=True)):
            counts[int(color)] = counts.get(int(color), 0) + int(count)
        if on_progress:
            on_progress(number, 2 * anim.length)
    colors = np.array(sorted(counts), dtype=np.uint32)
    palette, index_of = _build_palette(colors, np.array([counts[int(c)] for c in colors]))
    if len(colors) > 256:
        warnings.warn(
            f"{len(colors)} colors reduced to 256 for GIF. MP4 keeps them all.",
            stacklevel=2,
        )

    images = []
    for number, frame in enumerate(anim.at_scale(scale), 1):
        image = Image.fromarray(index_of[np.searchsorted(colors, _pack(frame))])
        image.putpalette(palette.tobytes())
        images.append(image)
        if on_progress:
            on_progress(anim.length + number, 2 * anim.length)
    images[0].save(
        path,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=round(1000 / anim.settings.fps),
        loop=0,
        optimize=False,
    )
    return path


def _pack(rgb: np.ndarray) -> np.ndarray:
    """RGB jadi satu angka per pixel, supaya menghitung warna unik jadi cepat."""
    r, g, b = (rgb[..., c].astype(np.uint32) for c in range(3))
    return r << 16 | g << 8 | b


def _unpack(packed: np.ndarray) -> np.ndarray:
    return np.stack([packed >> 16, packed >> 8 & 255, packed & 255], axis=-1).astype(np.uint8)


def _build_palette(colors: np.ndarray, counts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Palet maksimal 256 warna, plus nomor palet untuk tiap warna."""
    rgb = _unpack(colors)
    if len(colors) <= 256:
        return rgb, np.arange(len(colors), dtype=np.uint8)

    # 128 warna tersering dipertahankan persis. Sisanya diringkas median cut.
    order = np.argsort(-counts, kind="stable")
    common, rest = rgb[order[:128]], rgb[order[128:]]
    summary = Image.fromarray(rest[None]).quantize(128, dither=Image.Dither.NONE)
    reduced = np.array(summary.convert("RGB"))[0]
    palette = np.unique(np.concatenate([common, reduced]), axis=0)

    nearest = np.empty(len(rgb), dtype=np.uint8)
    for start in range(0, len(rgb), 4096):
        chunk = rgb[start : start + 4096].astype(np.int32)
        distance = ((chunk[:, None] - palette[None].astype(np.int32)) ** 2).sum(-1)
        nearest[start : start + 4096] = distance.argmin(1)
    return palette, nearest


# --- MP4 ---------------------------------------------------------------------


def largest_even_scale(size: tuple[int, int], canvas: tuple[int, int]) -> int:
    """Skala genap terbesar yang muat di canvas."""
    scale = min(canvas[0] // size[0], canvas[1] // size[1]) // 2 * 2
    if scale < 2:
        raise ValueError(
            f"grid {size[0]}x{size[1]} is too big for a {canvas[0]}x{canvas[1]} frame "
            f"(max {canvas[0] // 2}x{canvas[1] // 2}). Use a larger pixel_size."
        )
    return scale


def save_mp4(
    anim: Animation,
    path,
    canvas: tuple[int, int] | None = (1080, 1920),
    scale: int | None = None,
    min_seconds: float = 6.0,
    pad_color: tuple[int, int, int] = (0, 0, 0),
    on_progress=None,
) -> Path:
    """Simpan MP4 (H.264). Loop diulang utuh sampai minimal `min_seconds`.

    MP4 menyimpan satu sampel warna untuk tiap blok 2x2, jadi skala dan posisi
    gambar harus genap. Kalau ganjil, warna di tepi tiap pixel art bocor.
    `canvas=None` berarti tanpa bingkai.

    on_progress(selesai, total) dipanggil per frame. Kalau callback ini melempar
    exception, ffmpeg dihentikan dan file setengah jadi dihapus.
    """
    path = Path(path)
    width, height = anim.size
    if canvas is not None and (canvas[0] % 2 or canvas[1] % 2):
        raise ValueError(f"canvas size must be even, got {canvas[0]}x{canvas[1]}")
    if scale is None:
        if canvas:
            scale = largest_even_scale(anim.size, canvas)
        else:
            scale = max(2, 1080 // max(anim.size) // 2 * 2)
    elif scale < 2 or scale % 2:
        raise ValueError(f"MP4 scale must be an even number, at least 2, got {scale}")
    art_w, art_h = width * scale, height * scale
    out_w, out_h = canvas or (art_w, art_h)
    if art_w > out_w or art_h > out_h:
        raise ValueError(f"scale {scale} is too big for a {out_w}x{out_h} canvas")
    left, top = (out_w - art_w) // 4 * 2, (out_h - art_h) // 4 * 2

    def one_loop():
        for art in anim.at_scale(scale):
            full = np.empty((out_h, out_w, 3), dtype=np.uint8)
            full[:] = pad_color
            full[top : top + art_h, left : left + art_w] = art
            yield full.tobytes()

    passes = max(1, math.ceil(min_seconds / anim.duration))
    if anim.repeats == 1:   # pendek: cukup dibuat sekali
        loops = [list(one_loop())] * passes
    else:                   # bisa ratusan frame: buat sambil jalan, hemat memori
        loops = (one_loop() for _ in range(passes))
    unfinished = path.with_name(path.name + ".part")
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{out_w}x{out_h}",
        "-r", f"{anim.settings.fps:g}", "-i", "-",
        # "area" merata-ratakan persis satu blok 2x2. Filter bawaan ikut mengambil
        # blok tetangga, dan itu bikin warna bocor.
        "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=area,format=yuv420p,"
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709",
        "-c:v", "libx264", "-crf", "14", "-preset", "medium",
        "-movflags", "+faststart", "-f", "mp4", str(unfinished),
    ]
    try:
        # stderr ke file, bukan pipe, supaya ffmpeg tidak macet saat log penuh.
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stderr=log,
                # Tanpa ini, app Windows memunculkan jendela konsol hitam sekejap.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            total = passes * anim.length
            try:
                for number, frame in enumerate(itertools.chain.from_iterable(loops), 1):
                    process.stdin.write(frame)
                    if on_progress:
                        on_progress(number, total)
                process.stdin.close()
            except OSError:
                pass  # ffmpeg berhenti duluan; penyebabnya ada di log
            except BaseException:
                process.kill()
                process.wait()
                raise
            if process.wait() != 0:
                log.seek(0)
                message = log.read().decode(errors="replace").strip()
                raise RuntimeError(f"ffmpeg failed: {message}")
        unfinished.replace(path)
    finally:
        unfinished.unlink(missing_ok=True)
    return path
