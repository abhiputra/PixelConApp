"""
core/palette_io.py
------------------
Palette file import / export for PixelForge.

Supports three formats:
  GPL  — GIMP Palette (.gpl)  : human-readable text, most compatible
  HEX  — Hex list (.hex/.txt) : one #RRGGBB per line, minimal
  ASE  — Adobe Swatch Exchange (.ase) : binary, used by Photoshop/Illustrator

Reading any of these gives you a list of (R, G, B) tuples.
Writing any gives you the file bytes/string ready to save.

The ASE format is Adobe's binary spec (big-endian, FourCC chunks).
We implement a subset: RGB color entries only, no CMYK/LAB.
"""

from __future__ import annotations
import struct
import re
import os
from typing import List, Tuple

Color = Tuple[int, int, int]


# ─── GPL — GIMP Palette ───────────────────────────────────────────────────────

def load_gpl(path: str) -> list[Color]:
    """Parse a GIMP .gpl palette file."""
    colors = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    if not lines or not lines[0].strip().startswith("GIMP Palette"):
        raise ValueError("Not a valid GIMP palette file")

    for line in lines[3:]:   # skip header, Name:, Columns:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 3:
            try:
                r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
                colors.append((r, g, b))
            except ValueError:
                continue

    return colors


def save_gpl(colors: list[Color], name: str = "PixelForge Palette") -> str:
    """Serialize a palette to GIMP .gpl format string."""
    n_cols = min(16, len(colors))
    lines = [
        "GIMP Palette",
        f"Name: {name}",
        f"Columns: {n_cols}",
        "#",
    ]
    for r, g, b in colors:
        # Format: R G B  ColorName
        hex_name = f"#{r:02X}{g:02X}{b:02X}"
        lines.append(f"{r:3d} {g:3d} {b:3d}\t{hex_name}")

    return "\n".join(lines) + "\n"


# ─── HEX — Simple hex list ───────────────────────────────────────────────────

def load_hex(path: str) -> list[Color]:
    """Parse a plain .hex file: one #RRGGBB or RRGGBB per line."""
    colors = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip().lstrip("#")
            if len(line) == 6:
                try:
                    r = int(line[0:2], 16)
                    g = int(line[2:4], 16)
                    b = int(line[4:6], 16)
                    colors.append((r, g, b))
                except ValueError:
                    continue
    return colors


def save_hex(colors: list[Color]) -> str:
    """Serialize palette to plain hex list."""
    return "\n".join(f"#{r:02X}{g:02X}{b:02X}" for r, g, b in colors) + "\n"


# ─── ASE — Adobe Swatch Exchange ────────────────────────────────────────────

_ASE_MAGIC  = b"ASEF"
_ASE_VER    = b"\x00\x01\x00\x00"
_BLOCK_COLOR = 0x0001
_BLOCK_END   = 0xC002


def load_ase(path: str) -> list[Color]:
    """
    Parse an Adobe Swatch Exchange (.ase) binary file.
    Extracts RGB color entries only (skips CMYK, LAB, Gray).
    """
    with open(path, "rb") as f:
        data = f.read()

    if data[:4] != _ASE_MAGIC:
        raise ValueError("Not a valid .ase file")

    # major.minor, n_blocks
    n_blocks = struct.unpack_from(">I", data, 8)[0]
    pos = 12
    colors = []

    for _ in range(n_blocks):
        if pos + 6 > len(data):
            break
        block_type = struct.unpack_from(">H", data, pos)[0]
        block_len  = struct.unpack_from(">I", data, pos + 2)[0]
        pos += 6

        if block_type == _BLOCK_COLOR:
            # Name length (uint16) + name (UTF-16 BE, null terminated)
            name_len = struct.unpack_from(">H", data, pos)[0]
            pos += 2 + name_len * 2  # skip name

            # Color model: 4-char ASCII
            color_model = data[pos:pos+4]
            pos += 4

            if color_model == b"RGB ":
                r_f, g_f, b_f = struct.unpack_from(">fff", data, pos)
                colors.append((
                    int(r_f * 255), int(g_f * 255), int(b_f * 255)
                ))
                pos += 12 + 2  # 3 floats + color_type (uint16)
            else:
                # Skip non-RGB blocks (CMYK = 16 bytes, LAB = 12, Gray = 4)
                skip_map = {b"CMYK": 18, b"LAB ": 14, b"Gray": 6}
                pos += skip_map.get(color_model, 6)

        else:
            pos += block_len

    return colors


def save_ase(colors: list[Color], palette_name: str = "PixelForge") -> bytes:
    """
    Serialize palette to Adobe Swatch Exchange (.ase) binary format.
    """
    blocks = []

    for r, g, b in colors:
        r_f = r / 255.0
        g_f = g / 255.0
        b_f = b / 255.0

        # Color name as UTF-16 BE + null terminator
        name = f"#{r:02X}{g:02X}{b:02X}"
        name_encoded = (name + "\x00").encode("utf-16-be")
        name_len = len(name) + 1  # include null

        # Color data: model (4) + 3 floats (12) + color_type (2) = 18 bytes
        color_data = struct.pack(">H", name_len) + name_encoded
        color_data += b"RGB "
        color_data += struct.pack(">fff", r_f, g_f, b_f)
        color_data += struct.pack(">H", 0)  # global color type

        block = struct.pack(">HI", _BLOCK_COLOR, len(color_data)) + color_data
        blocks.append(block)

    n_blocks = len(blocks)
    body = b"".join(blocks)
    header = _ASE_MAGIC + _ASE_VER + struct.pack(">I", n_blocks)
    return header + body


# ─── Unified dispatch ─────────────────────────────────────────────────────────

EXT_LOADERS = {
    ".gpl": load_gpl,
    ".hex": load_hex,
    ".txt": load_hex,
    ".ase": load_ase,
}

EXT_SAVERS = {
    ".gpl": (save_gpl, "str"),
    ".hex": (save_hex, "str"),
    ".ase": (save_ase, "bytes"),
}


def load_palette_file(path: str) -> list[Color]:
    """Load a palette from file, dispatching by extension."""
    ext = os.path.splitext(path)[1].lower()
    loader = EXT_LOADERS.get(ext)
    if loader is None:
        raise ValueError(
            f"Unsupported format: '{ext}'. "
            f"Supported: {', '.join(EXT_LOADERS.keys())}"
        )
    colors = loader(path)
    if not colors:
        raise ValueError(f"No colors found in '{os.path.basename(path)}'")
    return colors


def save_palette_file(colors: list[Color], path: str, name: str = "PixelForge Palette"):
    """Save a palette to file, dispatching by extension."""
    ext = os.path.splitext(path)[1].lower()
    saver_info = EXT_SAVERS.get(ext)
    if saver_info is None:
        raise ValueError(f"Unsupported format: '{ext}'")

    saver, mode = saver_info
    if ext == ".gpl":
        data = saver(colors, name)
    else:
        data = saver(colors)

    write_mode = "w" if mode == "str" else "wb"
    with open(path, write_mode, encoding="utf-8" if mode == "str" else None) as f:
        f.write(data)


# ─── Palette utilities ────────────────────────────────────────────────────────

def sort_palette(colors: list[Color], key: str = "hue") -> list[Color]:
    """
    Sort palette colors by a given criterion.
    key: "hue" | "brightness" | "saturation" | "red" | "green" | "blue"
    """
    import colorsys

    def hue_key(c):
        h, s, v = colorsys.rgb_to_hsv(c[0]/255, c[1]/255, c[2]/255)
        return h

    def brightness_key(c):
        return 0.2126*c[0] + 0.7152*c[1] + 0.0722*c[2]

    def saturation_key(c):
        _, s, _ = colorsys.rgb_to_hsv(c[0]/255, c[1]/255, c[2]/255)
        return s

    sorters = {
        "hue":        hue_key,
        "brightness": brightness_key,
        "saturation": saturation_key,
        "red":        lambda c: c[0],
        "green":      lambda c: c[1],
        "blue":       lambda c: c[2],
    }

    fn = sorters.get(key, hue_key)
    return sorted(colors, key=fn)


def deduplicate_palette(colors: list[Color], threshold: int = 8) -> list[Color]:
    """
    Remove near-duplicate colors (Euclidean distance < threshold in RGB space).
    Keeps the first occurrence.
    """
    import numpy as np
    if not colors:
        return colors

    result = [colors[0]]
    for c in colors[1:]:
        arr_c = np.array(c, dtype=float)
        diffs = [np.linalg.norm(arr_c - np.array(r)) for r in result]
        if min(diffs) >= threshold:
            result.append(c)

    return result
