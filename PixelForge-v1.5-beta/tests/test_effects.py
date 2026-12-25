import numpy as np
import pytest

from pixelmotion import FPS_CHOICES, Settings, render_frames
from pixelmotion.effects import bob_offset, glitch_bursts
from pixelmotion.render import render_grid_frame

ALL_ON = dict(bob=3, ghosting=0.8, echo=0.5, glitch=0.8, crt=0.7)


def colors(frames):
    return {tuple(c) for f in frames for c in np.unique(f.reshape(-1, 3), axis=0)}


@pytest.mark.parametrize("effect", ["bob", "ghosting", "echo", "glitch"])
def test_each_effect_moves_and_loops(scene, effect):
    s = Settings(**{"bob": 0, effect: ALL_ON[effect]} | ({"bob": 2} if effect == "ghosting" else {}))
    frames = render_frames(scene, s).frames
    assert any(not np.array_equal(frames[0], f) for f in frames[1:])
    for i, frame in enumerate(frames):
        assert np.array_equal(frame, render_grid_frame(scene, s, i + s.frames))


def test_render_is_deterministic(scene):
    s = Settings(**ALL_ON)
    first, second = (list(render_frames(scene, s).at_scale(4)) for _ in range(2))
    assert all(np.array_equal(a, b) for a, b in zip(first, second, strict=True))


def test_effects_off_returns_original(art, scene):
    for frame in render_frames(scene, Settings(bob=0)).frames:
        assert np.array_equal(frame, art[0])


@pytest.mark.parametrize("bob", range(9))
def test_bob_reaches_full_height_in_whole_pixels(bob):
    offsets = [bob_offset(i, Settings(bob=bob)) for i in range(20)]
    assert (max(offsets), min(offsets)) == (0, -bob)


def test_bob_and_ghosting_add_no_colors(art, scene):
    frames = render_frames(scene, Settings(bob=4, ghosting=1.0, echo=1.0)).frames
    assert colors(frames) <= colors([art[0]])


def test_echo_never_darkens_the_original(art, scene):
    for frame in render_frames(scene, Settings(bob=0, echo=1.0)).frames:
        assert (frame.sum(-1, dtype=int) >= art[0].sum(-1, dtype=int)).all()


def test_blocks_stay_solid_without_crt(scene):
    for frame in render_frames(scene, Settings(**ALL_ON | {"crt": 0})).at_scale(5):
        blocks = frame.reshape(40, 5, 48, 5, 3)
        assert (blocks == blocks[:, :1, :, :1]).all()


def test_ghosting_is_visible_next_to_character(scene):
    plain = render_frames(scene, Settings(bob=2)).frames
    ghosted = render_frames(scene, Settings(bob=2, ghosting=0.6)).frames
    changed = [np.any(a != b, axis=-1).sum() for a, b in zip(plain, ghosted)]
    assert max(changed) >= 10


@pytest.mark.parametrize("fps", FPS_CHOICES)
@pytest.mark.parametrize("glitch", [0.05, 0.5, 1.0])
def test_glitch_flashes_at_most_three_times_per_second(scene, fps, glitch):
    for count in (Settings(fps=fps, frames=25).frames, 60, 10):
        s = Settings(bob=0, glitch=glitch, fps=fps, frames=count)
        frames = render_frames(scene, s).frames
        clean = [np.array_equal(f, scene_original(scene)) for f in frames]
        assert not all(clean)
        # Rentangkan beberapa loop, lalu hitung awal burst di tiap jendela 1 detik.
        starts = [i for i in range(1, count * 8) if clean[(i - 1) % count] and not clean[i % count]]
        assert all(sum(a <= b < a + fps for b in starts) <= 3 for a in starts)
        for burst in glitch_bursts(s):
            assert burst.stop <= count
            assert all(np.array_equal(frames[burst.start], frames[i]) for i in burst)


def scene_original(scene):
    return render_frames(scene, Settings(bob=0)).frames[0]


def test_crt_flicker_stays_below_flash_threshold(scene):
    frames = list(render_frames(scene, Settings(bob=0, crt=1.0)).at_scale(4))

    def luminance(frame):
        c = frame / 255
        linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        return linear @ [0.2126, 0.7152, 0.0722]

    levels = [luminance(f) for f in frames]
    change = max(np.abs(a - b).max() for a, b in zip(levels, levels[1:]))
    assert 0 < change < 0.10


def test_crt_darkens_scanlines(scene):
    plain = next(render_frames(scene, Settings(bob=0)).at_scale(8))
    crt = next(render_frames(scene, Settings(bob=0, crt=1.0)).at_scale(8))
    center = np.s_[160:168, 190]
    assert np.array_equal(crt[center][0], plain[center][0])
    assert crt[center][-1].sum() < plain[center][-1].sum()
