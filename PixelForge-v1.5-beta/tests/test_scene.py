import numpy as np
import pytest
from PIL import Image

from conftest import GROUND, SKY
from core.pixelate import pixelate
from pixelmotion import Scene, Settings, detect_pixel_size
from pixelmotion.layers import shift
from pixelmotion.scene import to_grid


def enlarge(array, n):
    return array.repeat(n, 0).repeat(n, 1)


def test_pixel_size_restores_native_grid(art):
    rgb, mask = art
    big = Scene.from_image(enlarge(rgb, 7), enlarge(mask, 7), pixel_size=7)
    small = Scene.from_image(rgb, mask)
    assert big.size == (48, 40)
    assert np.array_equal(big.background, small.background)
    assert np.array_equal(big.character, small.character)


@pytest.mark.parametrize("size", [(100, 75), (96, 80), (101, 67)])
def test_to_grid_undoes_core_pixelate(size):
    """Termasuk ukuran yang tidak habis dibagi pixel_size."""
    rng = np.random.default_rng(1)
    image = Image.fromarray(rng.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8))
    grid = image.resize((size[0] // 7, size[1] // 7), Image.Resampling.BOX)
    assert np.array_equal(to_grid(np.array(pixelate(image, 7)), 7), np.array(grid))


@pytest.mark.parametrize("n", [1, 3, 8])
def test_detect_pixel_size(art, n):
    assert detect_pixel_size(enlarge(art[0], n)) == n


def test_detect_pixel_size_solid_color():
    assert detect_pixel_size(np.zeros((64, 64, 3), np.uint8)) == 1


def test_hole_is_filled_with_background_only(art):
    rgb, mask = art
    background = Scene.from_image(rgb, mask).background
    assert np.array_equal(background[~mask], rgb[~mask])
    # Horizon di baris 28 harus tetap lurus di belakang karakter.
    assert (background[:28] == SKY).all() and (background[28:] == GROUND).all()


def test_shift_repeats_edge_when_character_is_cropped():
    layer = np.zeros((6, 4, 4), np.uint8)
    layer[2:, 1:3] = (9, 9, 9, 255)
    moved = shift(layer, dy=-2)
    assert (moved[:, 1:3, 3] == 255).all()
    assert (moved[:, 0, 3] == 0).all()


def test_from_layers_makes_alpha_binary(art):
    rgb, mask = art
    char = np.dstack([rgb, np.where(mask, 200, 60).astype(np.uint8)])
    scene = Scene.from_layers(rgb, char)
    assert set(np.unique(scene.character[..., 3])) == {0, 255}


def test_input_errors(art):
    rgb, mask = art
    opaque = Image.fromarray(rgb)
    with pytest.raises(ValueError, match="no transparent"):
        Scene.from_layers(opaque, opaque)
    with pytest.raises(ValueError, match="same size"):
        Scene.from_layers(opaque, opaque.resize((10, 10)))
    with pytest.raises(ValueError, match="empty"):
        Scene.from_image(rgb, np.zeros_like(mask))
    with pytest.raises(ValueError, match="whole image"):
        Scene.from_image(rgb, np.ones_like(mask))
    with pytest.raises(ValueError, match="mask"):
        Scene.from_image(rgb, mask[:5])


@pytest.mark.parametrize(
    "bad", [{"fps": 12}, {"bob": 9}, {"bob": 1.5}, {"crt": 1.2}, {"glitch": -1}, {"frames": 3}]
)
def test_settings_errors(bad):
    with pytest.raises(ValueError):
        Settings(**bad)
