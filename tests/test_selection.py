import numpy as np
import pytest

from pixelmotion import Selection


def test_wand_stops_at_color_border(art):
    rgb, mask = art
    sel = Selection(rgb)
    sel.wand(24, 25)  # baju
    assert sel.mask.sum() == 13 * 12
    assert not (sel.mask & ~mask).any()


def test_select_background_then_invert(art):
    rgb, mask = art
    sel = Selection(rgb)
    sel.wand(0, 0)
    sel.wand(0, 39)
    sel.invert()
    assert np.array_equal(sel.mask, mask)


def test_wand_tolerance_and_contiguity():
    rgb = np.zeros((1, 5, 3), np.uint8)
    rgb[0, :, 0] = [0, 10, 200, 0, 0]
    sel = Selection(rgb)
    sel.wand(0, 0, tolerance=5)
    assert sel.mask[0].tolist() == [True, False, False, False, False]
    sel.wand(0, 0, tolerance=10, mode="replace")
    assert sel.mask[0].tolist() == [True, True, False, False, False]
    sel.wand(-1, 0)
    sel.wand(0, 9)
    assert sel.mask.sum() == 2


def test_add_subtract_and_undo(art):
    sel = Selection(art[0])
    sel.rectangle(9, 9, 5, 5)
    assert sel.mask.sum() == 25
    sel.brush([(7, 7)], radius=0, mode="subtract")
    assert sel.mask.sum() == 24
    assert sel.undo() and sel.mask.sum() == 25
    assert sel.undo() and sel.mask.sum() == 0
    assert not sel.undo()


def test_rectangle_outside_the_image(art):
    sel = Selection(art[0])
    sel.rectangle(-9, -9, -2, 100)
    assert not sel.mask.any()
    sel.rectangle(-9, -9, 1, 2)
    assert sel.mask.sum() == 6


def test_one_drag_is_one_undo_without_gaps(art):
    sel = Selection(art[0])
    sel.brush([(0, 0)])
    sel.brush([(0, 0), (20, 10)], new_stroke=False)
    assert sel.mask[:, :21].any(axis=0).all()
    sel.undo()
    assert not sel.mask.any()


def test_unknown_mode(art):
    with pytest.raises(ValueError):
        Selection(art[0]).rectangle(0, 0, 1, 1, mode="x")
