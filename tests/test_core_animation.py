from dataclasses import fields, replace

import numpy as np
import pytest
from PIL import Image

from core.animation import MAX_GRID, animate, build_base
from core.dither import DITHER_MODES
from core.pipeline import (
    ColorGradeConfig, FXConfig, PipelineCancelled, PipelineConfig, run_pipeline,
)
from pixelmotion import Settings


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


ALL_FX = FXConfig(**{f.name: True for f in fields(FXConfig) if f.name.endswith("_enabled")})
INVERT = "def process(arr, p, h):\n    return h.clamp(255 - arr)\n"


@pytest.mark.parametrize("motion", [0.0, 1.0])
def test_first_frame_is_the_still_picture(photo, motion):
    """STILL dan ANIMATE = satu jalur. Termasuk semua FX, color grade, dan shader."""
    config = PipelineConfig(
        fx=ALL_FX, color_grade=ColorGradeConfig(True, 1.3, 1.1),
        shader_enabled=True, shader_source=INVERT,
    )
    still, _ = run_pipeline(photo, config)
    mask = np.zeros((150 // 8, 203 // 8), bool)
    mask[5:12, 8:14] = True
    frames = list(animate(build_base(photo, config), mask, Settings(bob=3), motion).at_scale(8))
    assert np.array_equal(frames[0], np.array(still))
    assert any(not np.array_equal(frames[0], f) for f in frames)


def test_frames_do_not_depend_on_threads_or_order(photo):
    base = build_base(photo, PipelineConfig(fx=ALL_FX))
    anim = animate(base, None, Settings())
    alone = replace(anim, workers=1)
    assert all(np.array_equal(a, b) for a, b in zip(anim.at_scale(4), alone.at_scale(4)))


def test_shader_gets_the_loop_phase_and_must_keep_the_size(photo):
    source = "def process(arr, p, h):\n    return arr * 0 + h.t * 200\n"
    config = PipelineConfig(shader_enabled=True, shader_source=source)
    frames = list(animate(build_base(photo, config), None, Settings()).at_scale(2))
    assert [f[0, 0, 0] for f in frames] == [int(i / 20 * 200) for i in range(20)]
    config = replace(config, shader_source="def process(arr, p, h):\n    return arr[::2]\n")
    with pytest.raises(ValueError, match="picture size"):
        list(animate(build_base(photo, config), None, Settings()).at_scale(2))


def test_fx_cancel_while_rendering(photo):
    asked = []

    def cancelled():
        asked.append(1)
        return len(asked) > 20

    anim = animate(build_base(photo, PipelineConfig(fx=ALL_FX)), None, Settings(), 1, cancelled)
    with pytest.raises(PipelineCancelled):
        list(anim.at_scale(4))
    assert len(asked) <= 20 + 20    # sisanya berhenti di pertanyaan pertama, satu per frame


def test_custom_palette_is_used(photo):
    red = PipelineConfig(custom_palette=[(255, 0, 0)])
    assert (build_base(photo, red).flat == (255, 0, 0)).all()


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
