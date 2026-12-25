"""
ui/animation_editor.py
----------------------
The ANIMATE mode of the main window — turns the pixelated picture into a short
seamless loop and saves it as GIF or MP4.

AnimationEditor itself is the center view (canvas + status). Its sliders and
save buttons live in `AnimationEditor.controls`, a separate widget that
MainWindow puts in the right-hand panel.

Two views share one canvas:
  SELECT  still picture, paint which blocks belong to the character
  PLAY    the animated loop

No image logic lives here: core/animation.py builds the picture and runs the
FX, pixelmotion/ does the selection, movement and export.

Threading: all heavy work runs in one background job at a time. Asking for
more work while a job is busy just marks it as wanted, and it starts when the
current job has fully stopped (same rule as MainWindow: never drop a QThread
that is still running).
"""

import copy
import os
import threading
import warnings
from dataclasses import replace

import numpy as np
from PIL import Image
from PySide6.QtCore import QRect, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from core.animation import AnimationBase, animate, build_base
from core.pipeline import PipelineCancelled, PipelineConfig
from core.vn_dialog import animate_vn
from pixelmotion import (
    CANVAS_PRESETS, FPS_CHOICES, Selection, Settings, save_gif, save_mp4,
)
from ui.panels.controls_panel import Divider, SectionHeader, SliderRow
from ui.panels.preview_panel import pil_to_qpixmap
from ui.style import (
    BW, ERR_BG, ERR_FG, INK, LINE, PAPER, title_bar_css, title_bar_html,
)

HIGHLIGHT = np.array([255, 0, 160], dtype=np.uint16)   # tint over selected blocks

FRAME_CHOICES = {
    "Story 1080×1920": CANVAS_PRESETS["story"],
    "Portrait 1080×1350": CANVAS_PRESETS["portrait"],
    "Square 1080×1080": CANVAS_PRESETS["square"],
    "No frame": None,
}


# ─── Background job ───────────────────────────────────────────────────────────

class Job(QThread):
    """Runs work(job) off the UI thread. `work` should poll job.cancelled."""
    done     = Signal(object)
    failed   = Signal(str)
    progress = Signal(int, int)

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self._work = work
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def report(self, step: int, total: int):
        """Progress callback for exports; doubles as the cancellation point."""
        if self.cancelled():
            raise PipelineCancelled("export")
        self.progress.emit(step, total)

    def run(self):
        try:
            result = self._work(self)
        except PipelineCancelled:
            return
        except Exception as e:
            if not isinstance(e, ValueError):   # ValueErrors are messages for the user
                import traceback
                print(f"[AnimationEditor]\n{traceback.format_exc()}")
            self.failed.emit(str(e) or type(e).__name__)
        else:
            if not self.cancelled():
                self.done.emit(result)


def render_loop(base, mask, settings, fx_motion, vn, cancelled):
    """The animation. `vn` is (dialog config, still picture width) or None."""
    anim = animate(base, mask, settings, fx_motion, cancelled)
    if vn is not None:
        config, still_width = vn
        repeats, overlay = animate_vn(config, settings.fps, settings.frames, still_width)
        anim = replace(anim, overlay=overlay, repeats=repeats)
    return anim


# ─── Canvas ───────────────────────────────────────────────────────────────────

class GridCanvas(QWidget):
    """Shows one picture, whole blocks only, and reports the mouse in grid blocks."""
    pressed  = Signal(int, int)
    moved    = Signal(int, int)
    released = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pixmap = None
        self._overlay = None
        self._grid = (1, 1)
        self._box: "tuple[int, int, int, int] | None" = None
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.CrossCursor)

    def block_size(self) -> int:
        """Physical screen pixels per block; 0 if the picture must be shrunk to fit."""
        ratio = self.devicePixelRatioF()    # not 1 when display scaling is on
        return int(min(
            self.width() * ratio // self._grid[0], self.height() * ratio // self._grid[1]
        ))

    def set_picture(self, pixmap, grid: tuple[int, int], overlay=None):
        """`overlay` is a second, transparent picture on top (the VN dialog)."""
        self._pixmap, self._grid, self._overlay = pixmap, grid, overlay
        self.update()

    def set_box(self, box):
        """Rubber band as (x0, y0, x1, y1) in blocks, or None."""
        self._box = box
        self.update()

    def _target(self) -> QRectF:
        grid_w, grid_h = self._grid
        ratio = self.devicePixelRatioF()
        scale = self.block_size() or min(self.width() / grid_w, self.height() / grid_h) * ratio
        w, h = int(grid_w * scale), int(grid_h * scale)
        x, y = int(self.width() * ratio - w) // 2, int(self.height() * ratio - h) // 2
        return QRectF(x / ratio, y / ratio, w / ratio, h / ratio)

    def _block_at(self, event) -> tuple[int, int]:
        """Block under the mouse. May be outside the picture."""
        target, position = self._target(), event.position()
        return (
            int((position.x() - target.x()) * self._grid[0] // target.width()),
            int((position.y() - target.y()) * self._grid[1] // target.height()),
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(PAPER))
        if self._pixmap is not None:
            target = self._target()
            painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
            if self._overlay is not None:
                painter.drawPixmap(target, self._overlay, QRectF(self._overlay.rect()))
            if self._box:
                x0, y0, x1, y1 = self._box
                sx, sy = target.width() / self._grid[0], target.height() / self._grid[1]
                left, top = min(x0, x1), min(y0, y1)
                band = QRect(
                    int(target.x() + left * sx), int(target.y() + top * sy),
                    int((abs(x1 - x0) + 1) * sx), int((abs(y1 - y0) + 1) * sy),
                )
                painter.setPen(QPen(Qt.black, 3))
                painter.drawRect(band)
                painter.setPen(QPen(Qt.white, 1, Qt.DashLine))
                painter.drawRect(band)
        painter.setPen(QPen(QColor(LINE), BW))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._pixmap is not None:
            self.pressed.emit(*self._block_at(event))

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._pixmap is not None:
            self.moved.emit(*self._block_at(event))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pixmap is not None:
            self.released.emit(*self._block_at(event))


# ─── Editor ────────────────────────────────────────────────────────────

class AnimationEditor(QFrame):

    def __init__(
        self,
        source: "Image.Image | None" = None,
        config: "PipelineConfig | None" = None,
        parent=None,
    ):
        super().__init__(parent)
        self._source: "Image.Image | None" = None
        self._config = PipelineConfig()
        self._character: "Image.Image | None" = None
        self._vn: "tuple[dict, int] | None" = None   # see set_vn_dialog()
        self._base: "AnimationBase | None" = None
        self._selection: "Selection | None" = None

        self._playing = False
        self._frames: list = []              # one motion loop, without the dialog
        self._length = 0                     # frames until dialog and motion both repeat
        self._draw_vn = None                 # frame number -> dialog image, or None
        self._vn_picture = (None, None)      # last dialog image and its pixmap
        self._frame_no = 0
        self._last_block: "tuple[int, int] | None" = None   # set while dragging
        self._drag_start: "tuple[int, int] | None" = None

        self._job: "Job | None" = None
        self._job_name = ""
        self._wanted: set[str] = set()       # "build" | "preview" | "export"
        self._export_path = ""

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(lambda: self._request("preview"))

        self._player = QTimer(self)
        self._player.setTimerType(Qt.PreciseTimer)
        self._player.timeout.connect(self._next_frame)

        self._build_controls()
        self._build_view()
        self._update_mode()
        self._set_status("Import an image to animate it.")
        if source is not None:
            self.set_source(source, config or PipelineConfig())

    # ── UI ────────────────────────────────────────────────────────────────

    def _build_controls(self):
        """Sliders and save buttons, shown in the main window's right panel."""
        self.controls = QWidget()
        side_v = QVBoxLayout(self.controls)
        side_v.setContentsMargins(0, 0, 0, 0)
        side_v.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(12, 12, 12, 12)
        col.setSpacing(8)

        col.addWidget(SectionHeader("CHARACTER LAYER"))
        self._select_controls = QWidget()
        sel = QVBoxLayout(self._select_controls)
        sel.setContentsMargins(0, 0, 0, 0)
        sel.setSpacing(8)
        self._tool = self._combo(sel, "Tool", ["Magic wand", "Brush", "Box"])
        self._tolerance = self._slider(sel, "Wand Tolerance", 0, 128, 24)
        self._brush = self._slider(sel, "Brush Size", 0, 20, 2)
        self._erase = QCheckBox("Erase from selection")
        sel.addWidget(self._erase)
        row = QHBoxLayout()
        for label, action in (("INVERT", "invert"), ("CLEAR", "clear"), ("UNDO", "undo")):
            row.addWidget(self._button(label, lambda _=False, a=action: self._edit(a)))
        sel.addLayout(row)
        col.addWidget(self._select_controls)

        self._character_btn = self._button("LOAD CHARACTER PNG…", self._toggle_character)
        self._character_btn.setToolTip(
            "Use a separate transparent PNG as the character instead of selecting it"
        )
        col.addWidget(self._character_btn)
        col.addWidget(Divider())

        col.addWidget(SectionHeader("MOTION"))
        defaults = Settings()
        self._sliders = {
            "bob":      self._slider(col, "Bob (blocks)", 0, 8, defaults.bob),
            "ghosting": self._slider(col, "Ghosting", 0, 1, 0, 2),
            "echo":     self._slider(col, "TV Echo", 0, 1, 0, 2),
            "frames":   self._slider(col, "Loop (frames)", 10, 60, defaults.frames),
            "seed":     self._slider(col, "FX Variation", 0, 50, 0),
        }
        self._fx_motion = self._slider(col, "FX Motion", 0, 1, 1, 2)
        self._fx_motion.setToolTip("How much the effects from the FX tab move. 0 = like a still filter")
        for slider in (*self._sliders.values(), self._fx_motion):
            slider.value_changed.connect(self._on_settings_changed)
        self._fps = self._combo(col, "FPS", [f"{fps:g}" for fps in FPS_CHOICES])
        self._fps.setCurrentText(f"{defaults.fps:g}")
        self._fps.currentTextChanged.connect(self._on_settings_changed)
        note = QLabel("Everything from the PIXEL and FX tabs is used here too. "
                      "Glitch and CRT moved to the FX tab.")
        note.setObjectName("dimLabel")
        note.setWordWrap(True)
        col.addWidget(note)
        col.addStretch()
        scroll.setWidget(inner)
        side_v.addWidget(scroll, 1)

        # Outside the scroll area, so the save buttons are always in view.
        export = QWidget()
        export_v = QVBoxLayout(export)
        export_v.setContentsMargins(12, 0, 12, 12)
        export_v.setSpacing(8)
        export_v.addWidget(SectionHeader("EXPORT"))
        self._frame_combo = self._combo(export_v, "MP4 Frame", list(FRAME_CHOICES))
        row = QHBoxLayout()
        self._gif_btn = self._button("SAVE GIF", lambda: self._ask_export("gif"), "exportBtn")
        self._mp4_btn = self._button("SAVE MP4", lambda: self._ask_export("mp4"), "exportBtn")
        row.addWidget(self._gif_btn)
        row.addWidget(self._mp4_btn)
        export_v.addLayout(row)
        side_v.addWidget(export)

    def _build_view(self):
        """The canvas, its title bar and the status line."""
        self.setObjectName("previewContainer")
        view_v = QVBoxLayout(self)
        view_v.setContentsMargins(4, 4, 4, 4)
        view_v.setSpacing(4)

        top = QHBoxLayout()
        self._view_label = self._zone_label("")
        top.addWidget(self._view_label, 1)
        self._play_btn = self._button("", self._toggle_play)
        self._play_btn.setFixedWidth(170)
        top.addWidget(self._play_btn)
        view_v.addLayout(top)

        self._canvas = GridCanvas()
        self._canvas.pressed.connect(self._on_press)
        self._canvas.moved.connect(self._on_move)
        self._canvas.released.connect(self._on_release)
        view_v.addWidget(self._canvas, 1)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        view_v.addWidget(self._progress)
        self._status_lbl = QLabel()
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setMinimumHeight(30)
        view_v.addWidget(self._status_lbl)

        undo = QShortcut(QKeySequence.Undo, self)
        undo.activated.connect(lambda: self._edit("undo"))

    def _zone_label(self, text: str) -> QLabel:
        lbl = QLabel(title_bar_html(text))
        lbl.setTextFormat(Qt.RichText)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setFixedHeight(24)
        lbl.setStyleSheet(
            "font: bold 11px 'JetBrains Mono'; letter-spacing:2px;" + title_bar_css()
        )
        return lbl

    def _button(self, text: str, slot, object_name: str = "") -> QPushButton:
        btn = QPushButton(text)
        btn.setAutoDefault(False)   # Enter must not trigger a random button
        if object_name:
            btn.setObjectName(object_name)
        btn.clicked.connect(slot)
        return btn

    def _slider(self, layout, label, low, high, value, decimals=0) -> SliderRow:
        slider = SliderRow(label, low, high, value, decimals)
        layout.addWidget(slider)
        return slider

    def _combo(self, layout, label: str, items: list) -> QComboBox:
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setFixedWidth(136)
        lbl.setObjectName("dimLabel")
        combo = QComboBox()
        combo.addItems(items)
        row.addWidget(lbl)
        row.addWidget(combo, 1)
        layout.addLayout(row)
        return combo

    def _set_status(self, text: str, error: bool = False):
        fg, bg = (ERR_FG, ERR_BG) if error else (INK, PAPER)
        self._status_lbl.setStyleSheet(
            f"background:{bg}; color:{fg}; font:12px 'JetBrains Mono'; padding:4px 8px;"
        )
        self._status_lbl.setText(f"◈  {text}")

    def _update_mode(self):
        """Make buttons and labels match the current state."""
        ready = self._base is not None
        exporting = "export" in self._wanted or bool(self._export_path)
        self._view_label.setText(title_bar_html("LOOP PREVIEW" if self._playing else "SELECT CHARACTER"))
        self._play_btn.setText("■ BACK TO SELECT" if self._playing else "▶ PLAY LOOP")
        self._play_btn.setEnabled(ready)
        self._select_controls.setEnabled(ready and not self._playing and self._character is None)
        self._character_btn.setText(
            "LOAD CHARACTER PNG…" if self._character is None else "REMOVE CHARACTER PNG"
        )
        for btn in (self._gif_btn, self._mp4_btn):
            btn.setEnabled(ready and not exporting)

    # ── Background work ───────────────────────────────────────────────────

    def _request(self, name: str):
        self._wanted.add(name)
        # A running job that is about to be redone anyway only costs time.
        if self._job is not None and name in ("build", "preview"):
            if self._job_name in ("preview", name):
                self._job.cancel()
        self._start_next_job()

    def _start_next_job(self):
        if self._job is not None:
            return
        for name, start in (
            ("build", self._start_build),
            ("preview", self._start_preview),
            ("export", self._start_export),
        ):
            if name in self._wanted:
                self._wanted.discard(name)
                self._job_name = name
                start()
                return

    def _run_job(self, work, on_done, on_failed=None):
        self._job = Job(work, self)
        self._job.done.connect(on_done)
        self._job.failed.connect(on_failed or (lambda msg: self._set_status(msg, error=True)))
        self._job.progress.connect(self._on_progress)
        self._job.finished.connect(self._on_job_finished)
        self._job.start()

    def _on_job_finished(self):
        self._job.wait()   # `finished` fires a moment before the thread is really gone
        self._job.deleteLater()
        self._job = None
        self._start_next_job()

    def _start_build(self):
        source, config, character = self._source, self._config, self._character
        self._run_job(
            lambda job: build_base(source, config, character, job.cancelled),
            self._on_base_ready, self._on_base_failed,
        )

    def _on_base_ready(self, base: AnimationBase):
        if "build" in self._wanted:
            return   # outdated: source or settings changed while this was running
        self._base = base
        same_grid = (
            self._selection is not None and self._selection.mask.shape == base.flat.shape[:2]
        )
        if same_grid:
            self._selection.rgb = base.flat   # new colors, keep what was selected
        else:
            self._selection = Selection(base.flat)
        height, width = base.flat.shape[:2]
        self._set_status(
            f"{width}×{height} blocks. " + (
                "Character loaded from PNG." if self._character is not None else
                "Tip: click the background with the wand, then INVERT."
            )
        )
        self._update_mode()
        self._refresh()

    def _on_base_failed(self, message: str):
        if "build" in self._wanted:
            return
        self._base = None
        self._stop_playing()
        self._canvas.set_picture(None, (1, 1))
        self._set_status(message, error=True)

    def _settings(self) -> Settings:
        values = {name: slider.value() for name, slider in self._sliders.items()}
        for name in ("bob", "frames", "seed"):
            values[name] = int(values[name])
        return Settings(fps=float(self._fps.currentText()), **values)

    def _start_preview(self):
        if self._base is None or not self._playing:
            self._start_next_job()
            return
        base, mask, settings, vn = self._base, self._selection.mask, self._settings(), self._vn
        fx_motion = self._fx_motion.value()
        has_character = base.mask is not None or mask.any()
        height, width = base.flat.shape[:2]
        self._canvas._grid = (width, height)
        scale = max(1, self._canvas.block_size())

        def work(job):
            anim = render_loop(base, mask, settings, fx_motion, vn, job.cancelled)
            motion = list(replace(anim, overlay=None, repeats=1).at_scale(scale))
            # The dialog is drawn while playing: a pixmap for every typed
            # letter would take far too much memory.
            draw_vn = anim.overlay((width * scale, height * scale)) if anim.overlay else None
            return anim, motion, draw_vn, has_character

        self._run_job(work, self._on_preview_ready)

    def _on_preview_ready(self, result):
        anim, frames, draw_vn, has_character = result
        if not self._playing or self._base is None:
            return
        self._frames = [pil_to_qpixmap(Image.fromarray(frame)) for frame in frames]
        self._length, self._draw_vn = anim.length, draw_vn
        self._frame_no %= self._length
        self._player.start(round(1000 / anim.settings.fps))
        self._set_status(
            f"{anim.length} frames, {anim.duration:g} s loop." + (
                "" if has_character else
                " No character selected, so Bob and Ghosting have nothing to move."
            )
        )

    def _start_export(self):
        if self._base is None:
            self._on_export_failed("there is no picture to animate")
            self._start_next_job()
            return
        base, mask, settings, vn = self._base, self._selection.mask, self._settings(), self._vn
        fx_motion = self._fx_motion.value()
        path, canvas = self._export_path, FRAME_CHOICES[self._frame_combo.currentText()]

        def work(job):
            anim = render_loop(base, mask, settings, fx_motion, vn, job.cancelled)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", UserWarning)
                if path.endswith(".gif"):
                    save_gif(anim, path, on_progress=job.report)
                else:
                    save_mp4(anim, path, canvas, on_progress=job.report)
            return path, " ".join(str(w.message) for w in caught)

        self._set_status(f"Saving {os.path.basename(path)}…")
        self._run_job(work, self._on_export_done, self._on_export_failed)

    def _on_export_done(self, result):
        path, notes = result
        kb = os.path.getsize(path) // 1024
        self._export_path = ""
        self._progress.setVisible(False)
        self._set_status(f"Saved → {os.path.basename(path)} ({kb} KB). {notes}")
        self._update_mode()

    def _on_export_failed(self, message: str):
        self._export_path = ""
        self._progress.setVisible(False)
        self._set_status(f"Export failed: {message}", error=True)
        self._update_mode()

    def _on_progress(self, step: int, total: int):
        self._progress.setVisible(True)
        self._progress.setMaximum(total)
        self._progress.setValue(step)

    # ── Preview ───────────────────────────────────────────────────────────

    def _on_settings_changed(self, *_):
        if self._playing:
            self._debounce.start()

    def _toggle_play(self):
        if self._playing:
            self._stop_playing()
        else:
            self._playing = True
            self._update_mode()
        self._refresh()

    def _stop_playing(self):
        self._playing = False
        self._player.stop()
        self._frames = []
        self._draw_vn = None
        self._vn_picture = (None, None)
        self._frame_no = 0   # PLAY starts typing from the first letter
        self._update_mode()

    def _next_frame(self):
        height, width = self._base.flat.shape[:2]
        overlay = None
        if self._draw_vn is not None:
            image = self._draw_vn(self._frame_no)
            if image is not self._vn_picture[0]:
                self._vn_picture = image, QPixmap.fromImage(image.toqimage())
            overlay = self._vn_picture[1]
        frame = self._frames[self._frame_no % len(self._frames)]
        self._canvas.set_picture(frame, (width, height), overlay)
        self._frame_no = (self._frame_no + 1) % self._length

    def _refresh(self):
        """Redraw for the current mode."""
        if self._base is None:
            return
        if self._playing:
            self._request("preview")
            return
        picture = self._base.flat
        mask = self._selection.mask if self._character is None else self._base.mask
        if mask.any():
            picture = picture.copy()
            picture[mask] = (picture[mask].astype(np.uint16) + HIGHLIGHT) // 2
        height, width = mask.shape
        self._canvas.set_picture(pil_to_qpixmap(Image.fromarray(picture)), (width, height))

    # ── Selecting ─────────────────────────────────────────────────────────

    def _can_select(self) -> bool:
        return self._base is not None and not self._playing and self._character is None

    def _edit_mode(self) -> str:
        return "subtract" if self._erase.isChecked() else "add"

    def _edit(self, action: str):
        if self._can_select():
            getattr(self._selection, action)()
            self._refresh()

    def _on_press(self, x: int, y: int):
        if not self._can_select():
            return
        tool = self._tool.currentText()
        if tool == "Magic wand":
            self._selection.wand(x, y, self._tolerance.value(), self._edit_mode())
        else:
            self._drag_start = self._last_block = (x, y)
            if tool == "Brush":
                self._selection.brush([(x, y)], int(self._brush.value()), self._edit_mode())
            else:
                self._canvas.set_box((x, y, x, y))
        self._refresh()

    def _on_move(self, x: int, y: int):
        if self._drag_start is None or not self._can_select():
            return
        if self._tool.currentText() == "Box":
            self._canvas.set_box((*self._drag_start, x, y))
            return
        self._selection.brush(
            [self._last_block, (x, y)], int(self._brush.value()), self._edit_mode(),
            new_stroke=False,
        )
        self._last_block = (x, y)
        self._refresh()

    def _on_release(self, x: int, y: int):
        start, self._drag_start = self._drag_start, None
        self._canvas.set_box(None)
        if start and self._can_select() and self._tool.currentText() == "Box":
            self._selection.rectangle(*start, x, y, mode=self._edit_mode())
            self._refresh()

    # ── Files ─────────────────────────────────────────────────────────────

    def _toggle_character(self):
        if self._character is not None:
            self._character = None
            self._request("build")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Character", os.path.expanduser("~"), "Transparent PNG (*.png)"
        )
        if path:
            self.load_character(path)

    def load_character(self, path: str):
        try:
            with Image.open(path) as opened:
                self._character = opened.convert("RGBA")
        except OSError as e:
            self._set_status(f"Load error: {e}", error=True)
            return
        self._request("build")

    def ask_export(self):
        """Ctrl+S / EXPORT in the main window: one dialog for both formats."""
        if not self._gif_btn.isEnabled():
            return   # nothing to save yet, or already saving
        path, chosen = QFileDialog.getSaveFileName(
            self, "Export Animation",
            os.path.join(os.path.expanduser("~"), "pixelforge_loop"),
            "MP4 (*.mp4);;GIF (*.gif)",
        )
        if path:
            if not path.lower().endswith((".mp4", ".gif")):
                path += ".gif" if chosen.startswith("GIF") else ".mp4"
            self.export(path)

    def _ask_export(self, kind: str):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Animation",
            os.path.join(os.path.expanduser("~"), f"pixelforge_loop.{kind}"),
            f"{kind.upper()} (*.{kind})",
        )
        if path:
            if not path.lower().endswith(f".{kind}"):
                path += f".{kind}"
            self.export(path)

    def export(self, path: str):
        """Save to .gif or .mp4, chosen by the extension."""
        root, extension = os.path.splitext(path)
        self._export_path = root + extension.lower()
        self._request("export")
        self._update_mode()

    # ── Public API ────────────────────────────────────────────────────────

    def set_source(self, source: Image.Image, config: PipelineConfig):
        """New picture and/or new pipeline settings from the main window."""
        if source is not self._source:
            self._character = None
            self._selection = None
            self._base = None
            self._stop_playing()
        self._source = source
        self._config = copy.deepcopy(config)
        if self._base is None:
            self._canvas.set_picture(None, (1, 1))
            self._set_status("Preparing…")
        self._request("build")

    def set_vn_dialog(self, config: "dict | None", still_width: int):
        """
        VN dialog box on top of the loop, or None. The box doesn't move and
        isn't touched by the effects; its text can be typed. `still_width` is the width of the RESULT image:
        dialog sizes are in its pixels, so the box can be scaled to match.
        """
        vn = (config, still_width) if config else None
        if vn != self._vn:
            self._vn = vn
            self._frame_no = 0
            self._on_settings_changed()

    def is_playing(self) -> bool:
        return self._playing

    def shutdown(self):
        """Stop everything. Called once, when the app is closing."""
        self._wanted.clear()
        self._debounce.stop()
        self._player.stop()
        if self._job is not None:
            self._job.cancel()
            self._job.wait()

    # ── Qt overrides ──────────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._on_settings_changed()   # FX sizes depend on the block size on screen

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._playing:
            self._stop_playing()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()
