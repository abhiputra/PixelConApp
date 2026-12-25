import math

import numpy as np
import pytest
from PIL import Image

import fx_v13_reference as v13
from core import fx
from core.fx import STILL, Clock, FXConfig, apply_fx, apply_grid_fx

FPS, FRAMES = 12.5, 20
PALETTE = [(20, 12, 28), (68, 36, 52), (208, 70, 72), (89, 125, 206), (109, 170, 44), (222, 238, 214)]
FULL_SIZE = ["vhs", "scanlines", "bloom", "glitch", "chroma_ab", "ghost", "vignette", "noise"]
ON_GRID = ["palette_cycle", "dither_fade"]


@pytest.fixture(scope="module")
def picture():
    rng = np.random.default_rng(0)
    grid = np.array(PALETTE, np.uint8)[rng.integers(0, len(PALETTE), (30, 41))]
    return grid.repeat(6, 0).repeat(6, 1)


def only(name, **values):
    return FXConfig(**{f"{name}_enabled": True}, **values)


def clocks(motion=1.0, frames=FRAMES, seed=0):
    return [Clock(i, frames, FPS, motion, seed) for i in range(frames)]


@pytest.mark.parametrize("name, values, old", [
    ("scanlines", dict(scanlines_intensity=0.7), lambda im: v13.crt_scanlines(im, 0.7, 2)),
    ("bloom", dict(bloom_intensity=1.1), lambda im: v13.bloom(im, 8, 1.1)),
    ("glitch", dict(glitch_h_offset=5), lambda im: v13.rgb_glitch(im, 5, 0, True, 0.3)),
    ("chroma_ab", dict(chroma_ab_offset=7), lambda im: v13.chromatic_aberration(im, 7)),
    ("ghost", dict(ghost_alpha=0.45), lambda im: v13.ghost_trail(im, 6, 2, 0.45)),
    ("vignette", dict(vignette_intensity=0.8), lambda im: v13.vignette(im, 0.8)),
    ("noise", dict(noise_intensity=0.12), lambda im: v13.pixelate_noise(im, 0.12)),
])
def test_still_effects_are_unchanged_since_v13(picture, name, values, old):
    noise = np.random.default_rng(1).integers(0, 256, (101, 77, 3)).astype(np.uint8)
    for arr in (picture, noise):
        expected = np.array(old(Image.fromarray(arr)))
        assert np.array_equal(apply_fx(arr, only(name, **values)), expected)


def test_whole_still_chain_is_unchanged_since_v13(picture):
    config = FXConfig(**{f"{n}_enabled": True for n in FULL_SIZE if n != "vhs"})
    im = v13.crt_scanlines(Image.fromarray(picture), 0.4, 2)
    im = v13.chromatic_aberration(v13.rgb_glitch(v13.bloom(im, 8, 0.4), 3, 0, True, 0.3), 4)
    im = v13.pixelate_noise(v13.vignette(v13.ghost_trail(im, 6, 2, 0.25), 0.5), 0.06)
    assert np.array_equal(apply_fx(picture, config), np.array(im))


def run(name, picture, clock):
    if name in ON_GRID:
        return apply_grid_fx(picture[::6, ::6], PALETTE, only(name), clock)
    return apply_fx(picture, only(name), clock)


@pytest.mark.parametrize("name", FULL_SIZE + ON_GRID)
def test_loop_starts_at_the_still_moves_and_repeats(picture, name):
    still = run(name, picture, STILL)
    frames = [run(name, picture, c) for c in clocks()]
    assert np.array_equal(frames[0], still)
    moved = any(not np.array_equal(still, f) for f in frames[1:])
    assert moved == (name != "vignette")
    for i in (0, 7):
        assert np.array_equal(frames[i], run(name, picture, Clock(i + FRAMES, FRAMES, FPS, 1.0)))


@pytest.mark.parametrize("name", FULL_SIZE + ON_GRID)
def test_no_motion_means_a_frozen_effect(picture, name):
    still = run(name, picture, STILL)
    assert all(np.array_equal(still, run(name, picture, c)) for c in clocks(motion=0.0))


@pytest.mark.parametrize("fps", [10, 12.5, 20, 25])
@pytest.mark.parametrize("motion", [0.1, 0.5, 1.0])
def test_glitch_bursts_at_most_three_times_per_second(fps, motion):
    for frames in (10, 20, 60):
        busy = [Clock(i, frames, fps, motion).burst() > 0 for i in range(frames * 6)]
        assert any(busy) and not busy[0]
        starts = [i for i in range(1, len(busy)) if busy[i] and not busy[i - 1]]
        assert all(sum(a <= b < a + fps for b in starts) <= 3 for a in starts)


def test_scanlines_and_bloom_never_flash():
    """Relative luminance may not jump 10% between frames (WCAG 2.3.1)."""
    gray = np.full((120, 120, 3), 200, np.uint8)
    for name in ("scanlines", "bloom"):
        levels = [(run(name, gray, c) / 255.0) ** 2.2 for c in clocks()]
        mean = [level.reshape(12, 10, 120, 3).mean((1, 2, 3)) for level in levels]
        assert max(np.abs(a - b).max() for a, b in zip(mean, mean[1:] + mean[:1])) < 0.10


@pytest.mark.parametrize("shift", [1, 4, 8])
@pytest.mark.parametrize("frames", [10, 20, 60])
def test_palette_cycle_flashes_at_most_three_times_per_second(shift, frames):
    # Worst case: neighbours on the hue ring alternate between bright and dark.
    ring = [(255, 60, 60), (90, 80, 10), (60, 255, 60), (10, 80, 90), (90, 90, 255), (90, 10, 80)]
    levels = []
    for clock in clocks(frames=frames) * 3:
        color = fx.palette_cycle(np.full((1, 1, 3), ring[0], np.uint8), ring, shift, clock)[0, 0]
        levels.append(float(color @ [0.2126, 0.7152, 0.0722]))
    changes = [(i, np.sign(b - a)) for i, (a, b) in enumerate(zip(levels, levels[1:])) if a != b]
    turns = [i for (_, before), (i, now) in zip(changes, changes[1:]) if before != now]
    assert all(sum(a <= b < a + FPS for b in turns) <= 2 * 3 + 1 for a in turns)


def test_palette_cycle_uses_only_palette_colors_and_keeps_ink_and_white(picture):
    grid = picture[::6, ::6]
    out = fx.palette_cycle(grid, PALETTE, 1)
    assert {tuple(int(v) for v in c) for c in np.unique(out.reshape(-1, 3), axis=0)} <= set(PALETTE)
    for steady in (PALETTE[0], PALETTE[-1]):
        same = (grid == steady).all(-1)
        assert np.array_equal(same, (out == steady).all(-1))


def test_seed_gives_another_glitch(picture):
    a, b = (apply_fx(picture, only("glitch"), Clock(5, 20, FPS, 1.0, seed)) for seed in (0, 3))
    assert not np.array_equal(a, b)


def test_effect_sizes_follow_the_block_size(picture):
    config = FXConfig(chroma_ab_offset=4, ghost_offset_x=6, scanlines_spacing=2)
    double = config.at_scale(2)
    assert (double.chroma_ab_offset, double.ghost_offset_x, double.scanlines_spacing) == (8, 12, 4)
    assert config.at_scale(0.25).scanlines_spacing == 2
    # Twice the blocks with twice the fringe is the same picture, enlarged.
    big = picture.repeat(2, 0).repeat(2, 1)
    small = apply_fx(picture, only("chroma_ab"))
    assert np.array_equal(apply_fx(big, only("chroma_ab"), scale=2), small.repeat(2, 0).repeat(2, 1))


def test_adjust_defaults_do_nothing(picture):
    assert fx.adjust(picture) is picture
    assert fx.adjust(picture, brightness=30).mean() > picture.mean()
    gray = fx.adjust(picture, saturation=0)
    assert np.ptp(gray.astype(int), axis=-1).max() <= 1
