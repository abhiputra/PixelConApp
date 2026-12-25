import re
import subprocess
from dataclasses import replace

import imageio_ffmpeg
import numpy as np
import pytest
from PIL import Image

from pixelmotion import CANVAS_PRESETS, FPS_CHOICES, Scene, Settings, render_frames, save_gif, save_mp4
from pixelmotion.cli import main
from pixelmotion.export import largest_even_scale


def read_gif(path):
    """[(frame, durasi ms)]"""
    out = []
    with Image.open(path) as gif:
        for i in range(gif.n_frames):
            gif.seek(i)
            out.append((np.array(gif.convert("RGB")), gif.info["duration"]))
        return out, gif.info.get("loop")


def read_mp4(path, size):
    run = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path), "-vf", "scale=in_color_matrix=bt709:flags=neighbor",
         "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
        capture_output=True, check=True)
    return np.frombuffer(run.stdout, np.uint8).reshape(-1, size[1], size[0], 3), run.stderr.decode()


def test_gif_is_lossless_and_loops_forever(scene, tmp_path):
    anim = render_frames(scene, Settings(bob=3, ghosting=0.5))
    frames, loop = read_gif(save_gif(anim, tmp_path / "a.gif", scale=3))
    assert loop == 0
    # Pillow boleh menggabung frame kembar jadi satu frame berdurasi lebih lama.
    played = [frame for frame, ms in frames for _ in range(round(ms / 80))]
    expected = list(anim.at_scale(3))
    assert len(played) == len(expected)
    assert all(np.array_equal(a, b) for a, b in zip(played, expected))


@pytest.mark.parametrize("fps", FPS_CHOICES)
def test_gif_duration_is_exact(scene, tmp_path, fps):
    frames, _ = read_gif(save_gif(render_frames(scene, Settings(fps=fps)), tmp_path / "a.gif"))
    assert sum(ms for _, ms in frames) == round(20 / fps * 1000)


def test_gif_warns_and_stays_close_above_256_colors(tmp_path):
    rng = np.random.default_rng(0)
    anim = render_frames(Scene.from_image(rng.integers(0, 256, (40, 40, 3), dtype=np.uint8)), Settings(frames=5))
    with pytest.warns(UserWarning, match="256"):
        frames, _ = read_gif(save_gif(anim, tmp_path / "a.gif", scale=1))
    assert np.abs(frames[0][0].astype(int) - anim.frames[0]).mean() < 20


@pytest.mark.parametrize("fps", [12.5, 25.0])
def test_mp4_keeps_colors_size_and_whole_loops(scene, tmp_path, fps):
    anim = render_frames(scene, Settings(bob=3, ghosting=0.5, glitch=0.5, fps=fps))
    canvas = CANVAS_PRESETS["square"]
    path = save_mp4(anim, tmp_path / "a.mp4", canvas, min_seconds=2)
    video, log = read_mp4(path, canvas)
    assert float(re.search(r"([\d.]+) fps", log)[1]) == fps
    assert "yuv420p(tv, bt709, progressive)" in log
    assert len(video) % 20 == 0 and len(video) / fps >= 2

    scale = largest_even_scale(anim.size, canvas)
    assert scale == 22
    w, h = 48 * scale, 40 * scale
    left, top = (canvas[0] - w) // 4 * 2, (canvas[1] - h) // 4 * 2
    for got, want in zip(video, anim.at_scale(scale)):
        art = got[top : top + h, left : left + w].astype(int)
        assert (np.abs(art - want).max(-1) > 24).mean() < 0.01
        assert got[:top].max() <= 24
    assert list(tmp_path.iterdir()) == [path]


def test_mp4_rejects_bad_sizes(scene, tmp_path):
    anim = render_frames(scene)
    with pytest.raises(ValueError, match="even"):
        save_mp4(anim, tmp_path / "a.mp4", scale=3)
    with pytest.raises(ValueError, match="pixel_size"):
        save_mp4(anim, tmp_path / "a.mp4", canvas=(60, 60))
    with pytest.raises(ValueError, match="too big"):
        save_mp4(anim, tmp_path / "a.mp4", canvas=(100, 100), scale=4)
    assert not list(tmp_path.iterdir())


def test_mp4_can_be_cancelled_from_progress(scene, tmp_path):
    seen = []

    def stop_at_three(done, total):
        seen.append((done, total))
        if done == 3:
            raise KeyError("stop")

    with pytest.raises(KeyError):
        save_mp4(render_frames(scene), tmp_path / "a.mp4", canvas=None, on_progress=stop_at_three)
    assert seen == [(1, 80), (2, 80), (3, 80)]
    assert not list(tmp_path.iterdir())


def test_mp4_failure_reports_ffmpeg_message(scene, tmp_path):
    with pytest.raises(RuntimeError, match="ffmpeg"):
        save_mp4(render_frames(scene), tmp_path / "tidak_ada" / "a.mp4", canvas=None)


def test_cli_with_mask_and_with_character(art, tmp_path, capsys):
    rgb, mask = art
    big, big_mask = (a.repeat(8, 0).repeat(8, 1) for a in (rgb, mask))
    Image.fromarray(big).save(tmp_path / "art.png")
    Image.fromarray(big_mask.astype(np.uint8) * 255).save(tmp_path / "mask.png")
    alpha = big_mask.astype(np.uint8)[..., None] * 255
    Image.fromarray(np.dstack([big, alpha])).save(tmp_path / "char.png")

    base = ["render", str(tmp_path / "art.png")]
    assert main([*base, "--mask", str(tmp_path / "mask.png"), "-o", str(tmp_path / "a.gif"),
                 "-o", str(tmp_path / "a.mp4"), "--canvas", "none", "--min-seconds", "1"]) == 0
    assert "grid 48x40 (pixel size 8)" in capsys.readouterr().out
    assert main([*base, "--character", str(tmp_path / "char.png"), "-o", str(tmp_path / "b.gif")]) == 0
    assert all((tmp_path / n).stat().st_size for n in ("a.gif", "a.mp4", "b.gif"))
    assert main([*base, "-o", str(tmp_path / "a.webm")]) == 1
    assert "error:" in capsys.readouterr().err


def test_overlay_longer_than_the_motion(scene, tmp_path):
    """Gerakan 10 frame diulang 3x di bawah overlay yang berubah tiap frame."""
    def overlay(size):
        def draw(i):
            image = Image.new("RGBA", size)
            image.paste((i * 8, 255, 0, 255), (0, 0, 8, 8))
            return image
        return draw

    motion = render_frames(scene, Settings(frames=10))
    anim = replace(motion, overlay=overlay, repeats=3)
    assert anim.length == 30
    expected = list(anim.at_scale(4))
    assert len(expected) == 30
    plain = list(motion.at_scale(4))
    for i, frame in enumerate(expected):
        assert (frame[:8, :8] == (i * 8, 255, 0)).all()
        assert np.array_equal(frame[8:], plain[i % 10][8:])

    seen = []
    frames, _ = read_gif(save_gif(anim, tmp_path / "a.gif", 4, lambda *p: seen.append(p)))
    assert len(frames) == 30 and all(np.array_equal(a, b) for (a, _), b in zip(frames, expected))
    assert seen[-1] == (60, 60)

    save_mp4(anim, tmp_path / "a.mp4", canvas=None, scale=4, min_seconds=3)
    video, _ = read_mp4(tmp_path / "a.mp4", (48 * 4, 40 * 4))
    assert len(video) == 60   # 2.4 detik per putaran, jadi 2 putaran utuh
    assert np.abs(video[59][2:6, 2:6].astype(int) - (29 * 8, 255, 0)).max() < 25
