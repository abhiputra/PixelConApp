"""Menjalankan jendela PySide6 sungguhan, tanpa layar (offscreen)."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.dither import DITHER_MODES  # noqa: E402
from core.pipeline import FXConfig, PipelineConfig  # noqa: E402
from ui.animation_editor import AnimationEditor  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.panels.controls_panel import ALGORITHMS  # noqa: E402
from ui.panels.preview_panel import ImageCanvas  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timeout"
        QApplication.processEvents()
        time.sleep(0.005)


def idle(editor):
    wait_until(lambda: editor._job is None and not editor._wanted and not editor._debounce.isActive())


def config(**kwargs):
    return PipelineConfig(pixel_size=8, dither_mode="none", **kwargs)


@pytest.fixture
def picture(art):
    return Image.fromarray(art[0].repeat(8, 0).repeat(8, 1))


@pytest.fixture
def editor(app, picture):
    editor = AnimationEditor(picture, config())
    editor.show()
    idle(editor)
    yield editor
    editor.shutdown()
    editor.close()


def mouse(editor, x, y):
    """Titik layar di tengah kotak (x, y)."""
    target, size = editor._canvas._target(), editor._canvas.block_size()
    return QPoint(int(target.x()) + x * size + size // 2, int(target.y()) + y * size + size // 2)


def click(editor, x, y):
    QTest.mouseClick(editor._canvas, Qt.LeftButton, pos=mouse(editor, x, y))


def drag(editor, start, end):
    QTest.mousePress(editor._canvas, Qt.LeftButton, pos=mouse(editor, *start))
    QTest.mouseMove(editor._canvas, mouse(editor, *end))
    QTest.mouseRelease(editor._canvas, Qt.LeftButton, pos=mouse(editor, *end))


def test_wand_on_background_then_invert_selects_character(editor, art):
    click(editor, 0, 0)
    click(editor, 0, 39)
    editor._edit("invert")
    assert np.array_equal(editor._selection.mask, art[1])


def test_brush_and_box(editor):
    editor._tool.setCurrentText("Brush")
    editor._brush.set_value(0)
    drag(editor, (2, 2), (9, 2))
    assert editor._selection.mask.sum() == 8
    editor._edit("undo")
    assert not editor._selection.mask.any()

    editor._tool.setCurrentText("Box")
    drag(editor, (5, 5), (7, 8))
    assert editor._selection.mask.sum() == 12
    editor._erase.setChecked(True)
    drag(editor, (5, 5), (5, 8))
    assert editor._selection.mask.sum() == 8


def test_play_animates_and_follows_sliders(editor, art):
    editor._selection.mask = art[1]
    editor._toggle_play()
    idle(editor)
    assert len(editor._frames) == 20 and editor._player.interval() == 80
    images = {bytes(f.toImage().constBits()) for f in editor._frames}
    assert len(images) == 3   # bob 2 blok = 3 posisi

    editor._fps.setCurrentText("25")
    editor._sliders["frames"].set_value(10)
    idle(editor)
    assert len(editor._frames) == 10 and editor._player.interval() == 40
    click(editor, 0, 0)   # klik saat preview tidak mengubah seleksi
    assert np.array_equal(editor._selection.mask, art[1])
    editor._toggle_play()
    assert not editor._player.isActive()


@pytest.mark.parametrize("name", ["loop.gif", "loop.MP4"])
def test_export(editor, art, tmp_path, name):
    editor._selection.mask = art[1]
    editor._frame_combo.setCurrentText("No frame")
    editor.export(str(tmp_path / name))
    assert not editor._gif_btn.isEnabled()
    idle(editor)
    saved = list(tmp_path.iterdir())
    assert [p.name for p in saved] == [name.lower()] and saved[0].stat().st_size
    assert "Saved" in editor._status_lbl.text() and editor._gif_btn.isEnabled()


def test_fx_tab_and_fx_motion_change_the_loop(editor, picture):
    def play():
        idle(editor)
        return [bytes(f.toImage().constBits()) for f in editor._frames]

    editor._toggle_play()
    assert len(set(play())) == 1    # tanpa karakter dan tanpa FX: diam
    editor.set_source(picture, config(fx=FXConfig(glitch_enabled=True, bloom_enabled=True)))
    moving = play()
    assert len(set(moving)) > 3
    editor._fx_motion.set_value(0)
    still = play()
    assert len(set(still)) == 1 and still[0] == moving[0]


def test_new_settings_replace_a_running_preview(editor):
    editor._toggle_play()
    for frames in (60, 50, 40, 30):     # tiap permintaan membatalkan yang sebelumnya
        editor._sliders["frames"].set_value(frames)
        editor._request("preview")
        QApplication.processEvents()
    idle(editor)
    assert len(editor._frames) == 30


def test_playing_without_a_character_explains_why_nothing_bobs(editor, art):
    editor._toggle_play()
    idle(editor)
    assert "No character selected" in editor._status_lbl.text()
    editor._toggle_play()
    editor._selection.mask = art[1]
    editor._toggle_play()
    idle(editor)
    assert "No character selected" not in editor._status_lbl.text()


def test_export_failure_is_reported_and_editor_stays_usable(editor, tmp_path):
    editor.export(str(tmp_path / "missing" / "loop.gif"))
    idle(editor)
    assert "Export failed" in editor._status_lbl.text() and editor._gif_btn.isEnabled()


def test_selecting_everything_shows_a_message(editor):
    editor._selection.rectangle(0, 0, 47, 39)
    editor._toggle_play()
    idle(editor)
    assert "whole image" in editor._status_lbl.text()


def test_character_png_and_back(editor, art, picture, tmp_path):
    alpha = art[1].repeat(8, 0).repeat(8, 1).astype(np.uint8)[..., None] * 255
    Image.fromarray(np.dstack([np.array(picture), alpha])).save(tmp_path / "char.png")
    editor.load_character(str(tmp_path / "char.png"))
    idle(editor)
    assert np.array_equal(editor._base.mask, art[1])
    click(editor, 0, 0)
    assert not editor._selection.mask.any()
    editor._toggle_character()
    idle(editor)
    assert editor._base.background is None


def test_selection_survives_palette_change_but_not_new_image(editor, art, picture):
    editor._selection.mask = art[1]
    editor.set_source(picture, config(palette_mode="preset", preset_palette_name="Gameboy"))
    idle(editor)
    assert np.array_equal(editor._selection.mask, art[1])
    editor.set_source(picture.copy(), config())
    idle(editor)
    assert not editor._selection.mask.any()


def test_too_detailed_picture_disables_export_until_fixed(app):
    big = Image.new("RGB", (1200, 900), (40, 80, 120))
    editor = AnimationEditor(big, PipelineConfig(pixel_size=1))
    idle(editor)
    assert "Block Size to 3" in editor._status_lbl.text() and not editor._mp4_btn.isEnabled()
    editor.set_source(big, config())
    idle(editor)
    assert editor._mp4_btn.isEnabled()
    editor.shutdown()


def test_shutdown_stops_a_running_export(editor, art, tmp_path):
    editor._selection.mask = art[1]
    editor._sliders["frames"].set_value(60)
    editor.export(str(tmp_path / "loop.mp4"))
    wait_until(lambda: editor._progress.isVisible())
    editor.shutdown()
    assert editor._job.isFinished()
    assert not list(tmp_path.iterdir())


@pytest.fixture
def window(app, picture, tmp_path):
    picture.save(tmp_path / "art.png")
    window = MainWindow()
    window.show()
    yield window
    window.close()


def load(window, path):
    window._load_image_from_path(str(path))
    wait_until(lambda: window._bottom.export_btn.isEnabled())


def test_animate_mode_lives_in_the_main_window(window, tmp_path):
    editor = window._animation_editor
    assert not window._animate_btn.isEnabled()
    window._toggle_mode()   # Ctrl+Shift+A tanpa gambar: tetap STILL
    assert not window._animating()

    load(window, tmp_path / "art.png")
    assert editor._base is None   # mode STILL tidak merender animasi
    window._animate_btn.click()
    idle(editor)
    assert editor.window() is window and editor.isVisible() and editor.controls.isVisible()
    assert not window._preview.isVisible() and window._tabs.isTabVisible(window._motion_tab)
    assert editor._base.flat.shape == (40, 48, 3)

    window._tabs.setCurrentIndex(0)   # ubah setting pixel sambil animasi jalan
    editor._toggle_play()
    window._controls.config.pixel_size = 16
    window._run_processing()
    wait_until(lambda: editor._base.flat.shape == (20, 24, 3))
    idle(editor)
    assert editor._playing and editor._player.isActive()

    window._still_btn.click()
    assert window._preview.isVisible() and window._controls.isVisible()
    assert not window._tabs.isTabVisible(window._motion_tab) and not editor._player.isActive()


def test_selection_survives_switching_modes(window, art, tmp_path):
    editor = window._animation_editor
    load(window, tmp_path / "art.png")
    window._toggle_mode()
    idle(editor)
    editor._selection.mask = art[1]
    window._toggle_mode()
    window._toggle_mode()
    idle(editor)
    assert np.array_equal(editor._selection.mask, art[1])


def test_importing_while_animating_replaces_the_picture(window, tmp_path):
    editor = window._animation_editor
    load(window, tmp_path / "art.png")
    window._toggle_mode()
    idle(editor)
    editor._toggle_play()
    Image.new("RGB", (160, 80), (200, 30, 30)).save(tmp_path / "other.png")
    load(window, tmp_path / "other.png")
    idle(editor)
    assert editor._base.flat.shape == (10, 20, 3) and not editor._playing


@pytest.mark.parametrize("chosen, saved", [("GIF (*.gif)", "loop.gif"), ("MP4 (*.mp4)", "loop.mp4")])
def test_export_button_follows_the_mode(window, tmp_path, monkeypatch, chosen, saved):
    editor = window._animation_editor
    load(window, tmp_path / "art.png")
    window._toggle_mode()
    idle(editor)
    monkeypatch.setattr(
        "ui.animation_editor.QFileDialog.getSaveFileName",
        lambda *_: (str(tmp_path / "loop"), chosen),
    )
    window._bottom.export_btn.click()
    idle(editor)
    assert (tmp_path / saved).stat().st_size


def test_vn_dialog_sits_still_on_top_of_the_loop(window, art, tmp_path):
    editor = window._animation_editor
    load(window, tmp_path / "art.png")
    window._toggle_mode()
    idle(editor)
    editor._selection.mask = art[1]
    editor._sliders["bob"].set_value(4)
    window._controls._fx_glitch.setChecked(True)
    window._controls._fx_scanlines.setChecked(True)
    window._run_processing()
    wait_until(lambda: editor._config.fx.scanlines_enabled)
    editor._toggle_play()
    idle(editor)

    def frames():
        editor._player.stop()
        images = []
        for editor._frame_no in range(editor._length):
            editor._next_frame()
            shot = editor._canvas.grab(editor._canvas._target().toRect()).toImage()
            images.append(shot.convertToFormat(QImage.Format_RGB888))
        return [np.array(i.constBits()).reshape(i.height(), -1)[:, : i.width() * 3] for i in images]

    before = frames()
    window._open_vn_editor()
    vn = window._vn_editor
    vn._enable_chk.setChecked(True)
    vn._opacity_slider.setValue(100)
    vn.accept()   # APPLY saat loop sedang jalan
    idle(editor)
    after = frames()
    bottom = slice(int(len(after[0]) * 0.87), int(len(after[0]) * 0.93))
    assert any(not np.array_equal(before[0][bottom], f[bottom]) for f in before)
    inside = slice(300, -300)
    assert all(np.array_equal(after[0][bottom, inside], f[bottom, inside]) for f in after)
    assert any(not np.array_equal(after[0], f) for f in after)   # sisanya tetap gerak

    vn._enable_chk.setChecked(False)
    vn.accept()
    idle(editor)
    assert all(np.array_equal(a, b) for a, b in zip(frames(), before))


@pytest.mark.parametrize("name", ["loop.gif", "loop.mp4"])
def test_typewriter_plays_and_exports(window, art, tmp_path, name):
    editor = window._animation_editor
    load(window, tmp_path / "art.png")
    window._open_vn_editor()
    vn = window._vn_editor
    vn._enable_chk.setChecked(True)
    vn._text_edit.setText("Boku wa koko ni iru " * 3)   # 45 huruf
    vn._typing_chk.setChecked(True)
    vn._typing_speed.setValue(30)
    vn._arrow_chk.setChecked(True)
    vn.accept()
    window._toggle_mode()
    idle(editor)
    editor._selection.mask = art[1]
    editor._toggle_play()
    idle(editor)
    # 1.5 detik mengetik + 2 detik baca = 44 frame, dibulatkan ke 3 loop gerakan
    assert len(editor._frames) == 20 and editor._length == 60
    assert "60 frames" in editor._status_lbl.text()
    for _ in range(70):   # lewat akhir loop, tidak error
        editor._next_frame()

    editor._frame_combo.setCurrentText("No frame")
    editor.export(str(tmp_path / name))
    idle(editor)
    assert "Saved" in editor._status_lbl.text()


def test_controls_drive_every_setting(window, tmp_path):
    c = window._controls
    load(window, tmp_path / "art.png")
    assert c._block_count.text() == "= 48×40 blocks"
    c._auto_btn.click()     # 384 px / 200 blok
    assert c.config.pixel_size == 2 and c._block_count.text() == "= 192×160 blocks"
    c._sampling.setCurrentText("Crisp")
    c._line_weight.set_value(2)
    c._adjust["contrast"].set_value(1.29)
    c._quant_method.setCurrentText("Octree")
    c._dither_mode.setCurrentText("Floyd–Steinberg")
    c._dither_intensity.set_value(0.29)
    c._fx_vhs.setChecked(True)
    c._cycle_shift.set_value(5)
    cfg = c.config
    assert (cfg.sampling, cfg.line_weight, cfg.quantize_method) == ("crisp", 2, "octree")
    assert (cfg.dither_mode, cfg.dither_intensity, cfg.adjust.contrast) == ("floyd_steinberg", 0.29, 1.29)
    assert cfg.fx.vhs_enabled and cfg.fx.palette_cycle_shift == 5
    assert c._dither_intensity.isEnabled() and not c._clean.isEnabled()


def test_controls_start_at_the_config_defaults(window):
    c, default = window._controls, PipelineConfig()
    assert c.config == default
    assert ALGORITHMS[c._quant_method.currentText()] == default.quantize_method
    assert DITHER_MODES[c._dither_mode.currentText()] == default.dither_mode
    assert c._dither_intensity.value() == default.dither_intensity


def test_settings_changed_during_a_run_do_not_leak_into_it(window, tmp_path):
    load(window, tmp_path / "art.png")
    window._controls.config.fx.bloom_enabled = True
    assert not window._run_config.fx.bloom_enabled and window._worker._config is window._run_config


def test_export_grid_saves_one_pixel_per_block(window, art, tmp_path, monkeypatch):
    load(window, tmp_path / "art.png")
    window._controls._fx_noise.setChecked(True)     # FX tidak ikut
    monkeypatch.setattr(
        "ui.main_window.QFileDialog.getSaveFileName", lambda *_: (str(tmp_path / "grid"), "")
    )
    window._export_grid()
    assert np.array_equal(np.array(Image.open(tmp_path / "grid.png")), art[0])


@pytest.mark.parametrize("size", [(500, 400), (333, 291), (211, 230)])
def test_preview_draws_every_block_equally_large(app, size):
    canvas = ImageCanvas()
    canvas.resize(*size)
    canvas.setMinimumSize(1, 1)
    checker = np.indices((20, 24)).sum(0) % 2 * 255
    image = Image.fromarray(checker.astype(np.uint8).repeat(13, 0).repeat(13, 1)).convert("RGB")
    canvas.set_image_from_pil(image, block=13)
    shot = canvas.grab().toImage().convertToFormat(QImage.Format_Grayscale8)
    pixels = np.array(shot.constBits()).reshape(shot.height(), -1)[:, : shot.width()]
    line = pixels[size[1] // 2 + 2].astype(int)
    block = int(canvas.screen_scale() * 13 + 0.5)
    left = (size[0] - 24 * block) // 2
    edges = np.flatnonzero(np.abs(np.diff(line)) > 200) + 1
    inside = edges[(edges > left + 3) & (edges < left + 24 * block - 3)]
    assert len(inside) == 23 and set(np.diff(inside)) == {block}


def test_closing_right_after_a_change_starts_nothing(window, tmp_path):
    """Dulu: proses baru mulai di jendela yang sudah ditutup, lalu app crash saat keluar."""
    load(window, tmp_path / "art.png")
    finished = window._worker
    window._controls._pixel_size.set_value(3)
    assert window._debounce.isActive()
    window.close()
    window._run_processing()
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert window._worker is finished and not finished.isRunning()
