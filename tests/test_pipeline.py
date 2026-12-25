import copy

import numpy as np
import pytest
from PIL import Image

from core import pipeline
from core.dither import DITHER_MODES, _thresholds, quantize_grid
from core.palette import PRESET_PALETTES, TONE_PALETTES, kmeans_palette, quantize_palette
from core.pipeline import AdjustConfig, FXConfig, PipelineCancelled, PipelineConfig, make_pixel_art, run_pipeline
from core.shader_engine import BUILTIN_SHADERS, compile_shader

DITHERS = [m for m in DITHER_MODES.values() if m != "none"]
BLACK_WHITE = [(0, 0, 0), (255, 255, 255)]


@pytest.fixture
def photo():
    x, y = np.meshgrid(np.linspace(0, 255, 203), np.linspace(0, 255, 150))
    noise = np.random.default_rng(0).normal(0, 10, (150, 203))
    return Image.fromarray(np.clip(np.dstack([x, y, 128 + noise]), 0, 255).astype(np.uint8))


# --- Urutan tahap ---------------------------------------------------------------


@pytest.mark.parametrize("mode", DITHER_MODES.values())
@pytest.mark.parametrize("scale", [1, 2])
def test_every_block_is_one_palette_color(photo, mode, scale):
    """v1.3 mendither SETELAH dibesarkan, jadi kotaknya pecah."""
    result, palette = run_pipeline(photo, PipelineConfig(pixel_size=6, dither_mode=mode,
                                                         dither_intensity=1, export_scale=scale))
    arr, size = np.array(result), 6 * scale
    assert arr.shape == (150 // 6 * size, 203 // 6 * size, 3)
    assert np.array_equal(arr, arr[::size, ::size].repeat(size, 0).repeat(size, 1))
    assert {tuple(int(v) for v in c) for c in np.unique(arr.reshape(-1, 3), axis=0)} <= set(palette)


@pytest.mark.parametrize("mode", DITHERS)
def test_dithering_really_changes_the_picture(photo, mode):
    """v1.3: Floyd–Steinberg mengubah 0.0% pixel, karena warnanya sudah di-snap duluan."""
    grids = [make_pixel_art(photo, PipelineConfig(
        pixel_size=2, dither_mode=m, dither_intensity=1, palette_mode="preset",
        preset_palette_name="PICO-8")).grid for m in ("none", mode)]
    assert (grids[0] != grids[1]).any(-1).mean() > 0.10


def test_adjust_steers_colors_but_stays_in_the_palette(photo):
    config = PipelineConfig(palette_mode="preset", preset_palette_name="PICO-8")
    normal = make_pixel_art(photo, config).grid
    config = copy.deepcopy(config)
    config.adjust = AdjustConfig(brightness=50, saturation=0.5)
    tuned = make_pixel_art(photo, config).grid
    assert tuned.mean() > normal.mean() + 10
    assert {tuple(int(v) for v in c) for c in np.unique(tuned.reshape(-1, 3), axis=0)} <= set(PRESET_PALETTES["PICO-8"])


# --- Ingatan --------------------------------------------------------------------


def test_fx_changes_reuse_the_blocks_and_nothing_goes_stale(photo, monkeypatch):
    calls = []
    real = pipeline.sample_cells
    monkeypatch.setattr(pipeline, "sample_cells", lambda *a, **k: calls.append(1) or real(*a, **k))
    first, _ = run_pipeline(photo, PipelineConfig())
    for config in (
        PipelineConfig(fx=FXConfig(bloom_enabled=True)), PipelineConfig(n_colors=5),
        PipelineConfig(dither_intensity=1.0), PipelineConfig(adjust=AdjustConfig(contrast=1.5)),
        PipelineConfig(custom_palette=BLACK_WHITE), PipelineConfig(clean_strays=False, dither_mode="none"),
    ):
        result, _ = run_pipeline(photo, config)
        assert not np.array_equal(np.array(result), np.array(first))
        fresh, _ = run_pipeline(photo.copy(), config)
        assert np.array_equal(np.array(result), np.array(fresh))
        calls.pop()             # hanya salinan "fresh" yang disampel ulang
    assert len(calls) == 1
    assert np.array_equal(np.array(run_pipeline(photo, PipelineConfig())[0]), np.array(first))


def test_progress_and_cancel(photo):
    steps = []
    config = PipelineConfig(fx=FXConfig(bloom_enabled=True, noise_enabled=True))
    run_pipeline(photo, config, on_progress=lambda *step: steps.append(step))
    assert [s[0] for s in steps] == list(range(1, 9)) and steps[-1] == (8, 8, "Done.")
    for allowed in range(12):
        asked = []
        with pytest.raises(PipelineCancelled):
            run_pipeline(photo.copy(), config, should_cancel=lambda: asked.append(1) or len(asked) > allowed)


def test_broken_shader_is_skipped(photo, capsys):
    plain, _ = run_pipeline(photo, PipelineConfig())
    broken = PipelineConfig(shader_enabled=True, shader_source="def process(arr, p, h):\n    return nope\n")
    assert np.array_equal(np.array(run_pipeline(photo, broken)[0]), np.array(plain))
    assert "NameError" in capsys.readouterr().out


@pytest.mark.parametrize("name", BUILTIN_SHADERS)
def test_builtin_shaders_run(photo, name):
    result = compile_shader(BUILTIN_SHADERS[name]).run(photo, {})
    assert result.size == photo.size and not np.array_equal(np.array(result), np.array(photo))


# --- Palet ----------------------------------------------------------------------


def test_the_original_palettes_are_still_there():
    assert list(PRESET_PALETTES)[:7] == [
        "Gameboy", "CGA (4-color)", "PICO-8", "NES (subset)", "Anime Retro", "Vaporwave", "Muted Ghibli"]
    assert TONE_PALETTES <= set(PRESET_PALETTES)
    for colors in PRESET_PALETTES.values():
        assert len(set(colors)) == len(colors) >= 4


def test_kmeans_is_closer_than_median_cut_and_keeps_a_small_accent():
    rng = np.random.default_rng(0)
    ramp = np.linspace(0, 200, 6000)[:, None] * [0.6, 0.8, 1.0] + rng.normal(0, 6, (6000, 3))
    rgb = np.clip(ramp, 0, 255).astype(np.uint8)
    rgb[:90] = (220, 30, 40)     # syal merah: 1.5% gambar
    rgb = rgb.reshape(60, 100, 3)

    def error(palette):
        diff = rgb.reshape(-1, 1, 3).astype(float) - np.array(palette)[None]
        return (diff ** 2).sum(-1).min(1).mean()

    palettes = {m: quantize_palette(Image.fromarray(rgb), 8, m)[1] for m in ("kmeans", "median_cut")}
    assert error(palettes["kmeans"]) < error(palettes["median_cut"])
    assert min(np.abs(np.array(c) - (220, 30, 40)).max() for c in palettes["kmeans"]) < 12
    assert kmeans_palette(rgb, 8) == kmeans_palette(rgb, 8)


# --- Dither ---------------------------------------------------------------------


@pytest.mark.parametrize("mode", DITHERS)
def test_gray_becomes_the_right_share_of_white(mode):
    gray = np.full((64, 64, 3), 64, np.uint8)
    share = quantize_grid(gray, BLACK_WHITE, mode, 1.0).mean()
    assert share == pytest.approx(0.25, abs=0.05)
    assert quantize_grid(gray, BLACK_WHITE, mode, 0.0).mean() == 0


@pytest.mark.parametrize("mode", DITHERS)
def test_palette_colors_are_never_dithered(art, mode):
    palette = [tuple(int(v) for v in c) for c in np.unique(art[0].reshape(-1, 3), axis=0)]
    index = quantize_grid(art[0], palette, mode, 1.0)
    assert np.array_equal(np.array(palette)[index], art[0])


def test_more_intensity_means_more_dots():
    ramp = np.repeat(np.linspace(0, 255, 128)[None, :, None], 32, 0).repeat(3, 2).astype(np.uint8)
    flat = quantize_grid(ramp, BLACK_WHITE, "none")
    changed = [(quantize_grid(ramp, BLACK_WHITE, "bayer_4x4", s) != flat).mean() for s in (0.2, 0.5, 1)]
    assert 0 < changed[0] < changed[1] < changed[2]


@pytest.mark.parametrize("name", sorted(TONE_PALETTES))
def test_tone_palettes_use_every_shade_in_order(name):
    ramp = np.repeat(np.linspace(0, 255, 256)[None, :, None], 8, 0).repeat(3, 2).astype(np.uint8)
    palette = PRESET_PALETTES[name]
    luma = np.array(palette) @ [0.2126, 0.7152, 0.0722]
    index = quantize_grid(ramp, palette, "none", tone=True)
    assert set(np.unique(index)) == set(range(len(palette)))
    assert (np.diff(luma[index[0]]) >= 0).all()


def test_clean_removes_blended_strays_but_keeps_details():
    palette = [(20, 20, 20), (130, 130, 130), (240, 240, 240), (230, 30, 40)]
    index = np.zeros((9, 12), int)
    index[:, 6:] = 2
    index[4, 6] = 1         # sisa anti-alias di antara hitam dan putih
    index[2, 9] = 3         # detail merah, bukan campuran tetangganya
    cleaned = quantize_grid(np.array(palette, np.uint8)[index], palette, "none", clean=True)
    assert cleaned[4, 6] in (0, 2) and cleaned[2, 9] == 3


def test_blue_noise_has_no_visible_pattern():
    tile = _thresholds("blue_noise")
    assert len(np.unique(tile)) == tile.size
    power = np.abs(np.fft.fft2(tile - tile.mean())) ** 2
    y, x = np.meshgrid(*[np.minimum(np.arange(32), 32 - np.arange(32))] * 2)
    radius = np.hypot(x, y)
    assert power[(radius > 0) & (radius < 5)].mean() < 0.05 * power[radius > 12].mean()
