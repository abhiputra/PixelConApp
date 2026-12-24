import numpy as np
import pytest
from PIL import Image

from core.animation import MAX_GRID, build_base
from core.dither import DITHER_MODES
from core.pipeline import FXConfig, PipelineCancelled, PipelineConfig


@pytest.fixture
def photo():
    """Gradien berisik 203x150, supaya dither punya pekerjaan. Tidak habis dibagi 8."""
    x, y = np.meshgrid(np.linspace(0, 255, 203), np.linspace(0, 255, 150))
    noise = np.random.default_rng(0).normal(0, 10, (150, 203))
    return Image.fromarray(np.clip(np.dstack([x, y, 128 + noise]), 0, 255).astype(np.uint8))


@pytest.fixture
def character():
    rgba = np.zeros((150, 203, 4), np.uint8)
    rgba[40:120, 80:130] = (250, 20, 60, 255)
    return Image.fromarray(rgba)


@pytest.mark.parametrize("mode", DITHER_MODES.values())
def test_one_color_per_block_from_the_chosen_palette(photo, mode):
    config = PipelineConfig(palette_mode="preset", preset_palette_name="PICO-8", dither_mode=mode)
    from core.palette import PRESET_PALETTES

    flat = build_base(photo, config).flat
    assert flat.shape == (150 // 8, 203 // 8, 3)
    used = {tuple(int(v) for v in c) for c in np.unique(flat.reshape(-1, 3), axis=0)}
    assert used <= {tuple(c) for c in PRESET_PALETTES["PICO-8"]}


def test_static_fx_and_export_scale_are_ignored_and_config_untouched(photo):
    fx = FXConfig(scanlines_enabled=True, bloom_enabled=True, noise_enabled=True)
    config = PipelineConfig(fx=fx, export_scale=4)
    assert np.array_equal(build_base(photo, config).flat, build_base(photo, PipelineConfig()).flat)
    assert config.pixel_size == 8 and config.export_scale == 4 and config.fx is fx


def test_shader_and_custom_palette_are_used(photo):
    red = PipelineConfig(custom_palette=[(255, 0, 0)])
    assert (build_base(photo, red).flat == (255, 0, 0)).all()
    invert = "def process(arr, p, h):\n    return h.clamp(255 - arr)\n"
    shaded = PipelineConfig(custom_palette=[(255, 0, 0)], shader_enabled=True, shader_source=invert)
    assert (build_base(photo, shaded).flat == (0, 255, 255)).all()


def test_character_png_makes_two_layers_with_one_palette(photo, character):
    base = build_base(photo, PipelineConfig(n_colors=16), character)
    scene = base.scene()
    ys, xs = np.nonzero(base.mask)
    assert (ys.min(), ys.max(), xs.min(), xs.max()) == (5, 13, 10, 15)
    assert np.array_equal(scene.character[..., 3] > 0, base.mask)
    assert scene.character[10, 12, 0] > 200 and scene.character[10, 12, 1] < 80
    # Background di belakang karakter tetap gradien, bukan merah.
    behind = scene.background[base.mask]
    assert not ((behind[:, 0] > 200) & (behind[:, 1] < 80)).any()
    colors = np.concatenate([base.flat.reshape(-1, 3), scene.background.reshape(-1, 3)])
    assert len(np.unique(colors, axis=0)) <= 16


def test_character_size_rules(photo, character):
    smaller = character.resize((406, 300))
    assert build_base(photo, PipelineConfig(), smaller).mask.any()
    with pytest.raises(ValueError, match="same proportions"):
        build_base(photo, PipelineConfig(), character.resize((100, 100)))
    with pytest.raises(ValueError, match="no transparent"):
        build_base(photo, PipelineConfig(), photo.convert("RGBA"))
    with pytest.raises(ValueError, match="empty"):
        build_base(photo, PipelineConfig(), Image.new("RGBA", photo.size))


def test_too_detailed_grid_names_a_pixel_size_that_works():
    image = Image.new("RGB", (2048, 1365))
    with pytest.raises(ValueError, match="Block Size to 4 or more"):
        build_base(image, PipelineConfig(pixel_size=2))
    assert max(build_base(image, PipelineConfig(pixel_size=4)).flat.shape) <= MAX_GRID


@pytest.mark.parametrize("method", ["median_cut", "octree", "kmeans"])
def test_picture_with_fewer_colors_than_the_palette(art, method):
    """Dulu bikin seluruh pipeline crash dengan IndexError."""
    config = PipelineConfig(pixel_size=1, n_colors=32, quantize_method=method, dither_mode="none")
    assert np.array_equal(build_base(Image.fromarray(art[0]), config).flat, art[0])


def test_cancel(photo):
    with pytest.raises(PipelineCancelled):
        build_base(photo, PipelineConfig(), should_cancel=lambda: True)
