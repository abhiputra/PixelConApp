import numpy as np
import pytest
from PIL import Image

from core.vn_dialog import animate_vn, render_vn_dialog, render_vn_overlay

CONFIG = {"name": "Misato", "text": "Boku wa koko ni iru. " * 6}


def box(overlay):
    return np.array(overlay.getbbox())


@pytest.mark.parametrize("position", ["top", "middle", "bottom"])
@pytest.mark.parametrize("scale", [0.5, 2, 2.75])
def test_layout_is_the_same_at_every_scale(position, scale):
    config = {**CONFIG, "position": position}
    small = render_vn_overlay((640, 480), config)
    big = render_vn_overlay((int(640 * scale), int(480 * scale)), config, scale)
    assert np.abs(box(big) / scale - box(small)).max() <= 6


def test_dialog_is_the_overlay_on_the_picture():
    picture = Image.new("RGB", (640, 480), (90, 160, 230))
    result = np.array(render_vn_dialog(picture, CONFIG))
    empty = np.array(render_vn_overlay(picture.size, CONFIG).getchannel("A")) == 0
    assert (result[empty] == (90, 160, 230)).all() and (result[~empty] != (90, 160, 230)).any()


@pytest.mark.parametrize("font_size", [8, 14, 21, 28])
@pytest.mark.parametrize("scale", [0.3, 0.63, 1.25, 1.5, 1.69, 2.4])
def test_text_stays_inside_the_box(font_size, scale):
    """Lebar huruf dibulatkan ke pixel, jadi teks bisa melar melebihi kotaknya."""
    config = {
        "text": "Sekarang dialognya ikut ke animasi, dan kotaknya tetap diam. " * 3,
        "font_size": font_size, "border_style": "none", "opacity": 0,
    }   # tanpa kotak dan garis: yang tersisa cuma teks
    size = (int(640 * scale), int(480 * scale))
    left, _, right, _ = render_vn_overlay(size, config, scale).getbbox()
    edge = round(16 * scale) + round(14 * scale)
    assert left >= edge - 2 and right <= size[0] - edge + 2


def ink(image):
    """Jumlah pixel berwarna teks."""
    return int((np.array(image)[..., :3] == (255, 255, 0)).all(-1).sum())


TYPED = {**CONFIG, "text_color": (255, 255, 0), "typewriter": True, "arrow": True}


@pytest.mark.parametrize("fps, frames", [(12.5, 20), (25, 10), (10, 60)])
def test_typing_grows_then_holds_with_a_blinking_arrow(fps, frames):
    repeats, overlay = animate_vn(TYPED, fps, frames, 640)
    draw = overlay((640, 480))
    pictures = [draw(i) for i in range(frames * repeats)]
    typing = int(np.ceil(len(TYPED["text"].replace(" ", "")) / 20 * fps))
    amounts = [ink(p) for p in pictures]
    assert amounts[0] == 0
    assert amounts[:typing] == sorted(amounts[:typing])
    assert len({p.getbbox() for p in pictures}) == 1   # kotaknya tidak berubah ukuran
    hold = amounts[typing:]
    assert len(hold) >= 2 * fps
    assert set(hold) == {min(hold), min(hold) + 16 * 4}   # segitiga 16 blok 2x2
    assert hold[0] > min(hold) and sum(a != b for a, b in zip(hold, hold[1:])) >= 3
    assert np.array_equal(pictures[0], draw(frames * repeats))   # sambungannya mulus

    full = render_vn_overlay((640, 480), {**TYPED, "arrow": True})
    assert np.array_equal(pictures[typing], full)


def test_long_text_is_typed_faster_and_empty_text_is_fine():
    repeats, _ = animate_vn({**TYPED, "text": "aku " * 2000}, 25, 20, 640)
    assert repeats * 20 / 25 < 18
    repeats, overlay = animate_vn({**TYPED, "text": ""}, 25, 20, 640)
    assert repeats == 1 and overlay((640, 480))(0).getbbox()


def test_without_animation_the_dialog_is_drawn_once():
    repeats, overlay = animate_vn(CONFIG, 12.5, 20, 640)
    draw = overlay((640, 480))
    assert repeats == 1 and draw(0) is draw(19)
