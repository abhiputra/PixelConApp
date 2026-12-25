"""Satu warna per kotak: di sinilah "kelihatan seperti pixel art beneran" ditentukan."""

import cv2
import numpy as np
import pytest

from core.cells import SAMPLING_MODES, sample_cells, thicken_lines

WALL, INK = (240, 200, 170), (20, 10, 30)


def drawing(angle_step, width, size=600):
    """Satu garis miring tipis, dengan tepi halus (anti-alias) seperti gambar asli."""
    image = np.full((size, size, 3), WALL, np.uint8)
    cv2.line(image, (60, 60), (size - 60, 60 + angle_step), INK, width, cv2.LINE_AA)
    return image


def ink_blocks(cells):
    return np.abs(cells.astype(int) - INK).sum(-1) < np.abs(cells.astype(int) - WALL).sum(-1)


@pytest.mark.parametrize("mode", SAMPLING_MODES.values())
@pytest.mark.parametrize("shape, grid", [((90, 120), (20, 15)), ((101, 77), (77, 101)), ((9, 7), (3, 2))])
def test_shape_and_flat_color(mode, shape, grid):
    out = sample_cells(np.full((*shape, 3), (10, 200, 90), np.uint8), grid, mode)
    assert out.shape == (grid[1], grid[0], 3) and out.dtype == np.uint8
    assert (out == (10, 200, 90)).all()


@pytest.mark.parametrize("mode", ["edge", "crisp"])
def test_pixel_art_comes_back_unchanged(art, mode):
    assert np.array_equal(sample_cells(art[0].repeat(8, 0).repeat(8, 1), (48, 40), mode), art[0])


def test_no_muddy_mixes_along_an_edge():
    """Batas dua warna tepat di tengah kotak: rata-rata bikin warna ketiga, yang lain memilih."""
    image = np.full((120, 120, 3), WALL, np.uint8)
    image[:, 45:] = INK      # kotak 10 px, batasnya di tengah kotak ke-4
    colors = {m: len(np.unique(sample_cells(image, (12, 12), m).reshape(-1, 3), axis=0))
              for m in SAMPLING_MODES.values()}
    assert colors == {"average": 3, "crisp": 2, "edge": 2}


@pytest.mark.parametrize("step", [70, 180, 330])
def test_edge_aware_keeps_a_thin_outline_in_one_piece(step):
    """Garis setebal 0.6 kotak. 8-connected, karena garis miring melangkah diagonal."""
    pieces = {}
    for mode in ("average", "edge"):
        cells = sample_cells(drawing(step, 6), (60, 60), mode)
        pieces[mode] = cv2.connectedComponents(ink_blocks(cells).astype(np.uint8), connectivity=8)[0] - 1
    assert pieces["edge"] == 1 <= pieces["average"]


def test_line_weight_saves_a_hairline_without_new_colors():
    image = np.full((600, 600, 3), WALL, np.uint8)
    image[298:300] = INK
    lost, kept = (ink_blocks(sample_cells(image, (60, 60), "edge", w)).any() for w in (0, 3))
    assert not lost and kept
    colors = np.random.default_rng(0).integers(0, 256, (40, 50, 3), dtype=np.uint8)
    before = {tuple(c) for c in colors.reshape(-1, 3)}
    assert {tuple(c) for c in thicken_lines(colors, 2).reshape(-1, 3)} <= before


def test_unknown_mode():
    with pytest.raises(ValueError, match="sampling"):
        sample_cells(np.zeros((8, 8, 3), np.uint8), (2, 2), "median")
