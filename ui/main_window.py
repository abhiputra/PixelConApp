"""
ui/main_window.py
-----------------
PixelForge main app window — the coordinator.

yadayada, isinya cuma UI elements aja, gaada business logic. gausah baca ini, ga penting.
cuma panel design, tools, slider, everything in UI elements aja, might tinker with this
to find a good layout. Pindah ke folder sebelah kalau mau ngatur yang lain


New since v1.0:
  - Shader Editor integration (Ctrl+Shift+S)
  - Palette Editor integration (Ctrl+Shift+P)
  - Drag-and-drop image import
  - 8-stage pipeline progress bar
  - Tool windows are persistent non-modal dialogs (stay open across imports)
  - Keyboard shortcuts for all major actions (F1 for reference)

Layout:
  ┌─────────────────────────────────────────────────────────────────┐
  │  MENU BAR                                                       │
  ├────────────┬──────────────────────────────────┬────────────────┤
  │  IMPORT    │                                  │  PROCESSING    │
  │  PANEL     │       [ STILL | ANIMATE ]        │  ENGINE        │
  │            │   ORIGINAL  │  RESULT            │  CONTROLS      │
  │  [ info ]  │                                  │  [ shader ]    │
  │  [ quick ] │                                  │  [ export ]    │
  │  [ load ]  │                                  │                │
  ├────────────┴──────────────────────────────────┴────────────────┤
  │  STATUS ········· PROGRESS  [VN] [PALETTE] [SHADER] [EXPORT]   │
  └─────────────────────────────────────────────────────────────────┘

  STILL    before/after preview, EXPORT saves an image
  ANIMATE  the center becomes the animation canvas, the right panel gets a
           third tab (PIXEL | FX | MOTION), EXPORT saves a GIF or MP4

  PIXEL and FX belong to both modes: a loop is the still picture that moves.
"""

import copy
import os
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QFrame, QLabel, QPushButton, QFileDialog,
    QProgressBar, QSizePolicy, QMessageBox, QApplication,
    QButtonGroup, QStackedWidget, QTabWidget,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QDragEnterEvent, QDropEvent

from PIL import Image

from core.pipeline import PipelineConfig, make_pixel_art
from core.pixelate import get_pixel_resolution
from ui.style import (
    STYLESHEET, INK, MID, ACCENT, THEME, THEMES, DIVIDER_HEIGHT, SEL_BG, SEL_FG,
    title_bar_css, title_bar_html, small_button_css, divider_css, save_theme,
)
from ui.panels.controls_panel import ControlsPanel
from ui.panels.preview_panel import PreviewPanel
from ui.worker import ProcessingWorker
from ui.dialog_overlay import VNDialogEditor
from ui.shader_editor import ShaderEditor
from ui.palette_editor import PaletteEditor
from ui.animation_editor import AnimationEditor


# ─── Import panel ─────────────────────────────────────────────────────────────

class ImportPanel(QFrame):
    """Left sidebar: file import, image metadata, quick presets."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidePanel")
        # Widened from 200 -> 250px. The old width was tuned for the previous
        # smaller font; JetBrains Mono at the current bumped sizes (bold 24px
        # title, 13px import button + letter-spacing) genuinely needs the
        # extra room — verified by measuring actual QFontMetrics text widths,
        # not by eyeballing it. See v1.1 changelog in README for the numbers.
        self.setFixedWidth(250)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 14, 12, 14)
        layout.setSpacing(8)

        # App identity block
        title = QLabel("PIXEL\nFORGE")
        title.setStyleSheet(
            "font: bold 24px 'JetBrains Mono';"
            f"color: {ACCENT}; letter-spacing: 4px;"
        )
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        sub = QLabel("pixel engine buat anime lu")
        sub.setStyleSheet(
            "font: 10px 'JetBrains Mono';"
            f"color: {INK}; letter-spacing: 0.5px;"
        )
        sub.setAlignment(Qt.AlignCenter)
        layout.addWidget(sub)

        self._hdiv(layout)

        # Import button
        self.import_btn = QPushButton("◈ IMPORT IMAGE")
        self.import_btn.setObjectName("importBtn")
        self.import_btn.setToolTip("Import source image  (Ctrl+O)")
        layout.addWidget(self.import_btn)

        drag_hint = QLabel("or drag & drop anywhere")
        drag_hint.setStyleSheet(
            f"font: 11px 'JetBrains Mono'; color: {MID};"
        )
        drag_hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(drag_hint)

        self._hdiv(layout)

        # Image info table
        info_hdr = QLabel("◈  IMAGE INFO")
        info_hdr.setObjectName("sectionHeader")
        layout.addWidget(info_hdr)

        self._info: dict[str, QLabel] = {}
        for key in ["File", "Source", "Blocks", "Output", "Palette"]:
            row = QHBoxLayout()
            k = QLabel(f"{key}:")
            k.setObjectName("dimLabel")
            k.setFixedWidth(82)
            v = QLabel("—")
            v.setObjectName("statusLabel")
            v.setWordWrap(True)
            row.addWidget(k)
            row.addWidget(v)
            layout.addLayout(row)
            self._info[key] = v

        layout.addStretch()
        self._hdiv(layout)

        # Quick preset loader
        preset_hdr = QLabel("◈  QUICK PRESET")
        preset_hdr.setObjectName("sectionHeader")
        layout.addWidget(preset_hdr)

        self._preset_btns = []
        for name in ["Anime Retro", "Vaporwave", "PICO-8", "Gameboy", "Muted Ghibli"]:
            btn = QPushButton(name)
            btn.setProperty("presetName", name)
            btn.setStyleSheet(small_button_css())
            layout.addWidget(btn)
            self._preset_btns.append(btn)

    def _hdiv(self, layout):
        f = QFrame()
        f.setFrameShape(QFrame.HLine)
        f.setFixedHeight(DIVIDER_HEIGHT)
        f.setStyleSheet(divider_css("3px 0"))
        layout.addWidget(f)

    def update_info(self,
                    source: "Image.Image | None" = None,
                    output: "Image.Image | None" = None,
                    palette_n: int = 0,
                    blocks: "tuple[int, int] | None" = None):
        if source is None:
            for v in self._info.values():
                v.setText("—")
            return
        fname = os.path.basename(getattr(source, "_source_path", "untitled"))
        if len(fname) > 18:
            fname = fname[:15] + "…"
        self._info["File"].setText(fname)
        self._info["Source"].setText(f"{source.width}×{source.height}")
        self._info["Blocks"].setText(f"{blocks[0]}×{blocks[1]}" if blocks else "—")
        if output:
            self._info["Output"].setText(f"{output.width}×{output.height}")
        if palette_n:
            self._info["Palette"].setText(f"{palette_n} colors")


# ─── Bottom action bar ────────────────────────────────────────────────────────

class BottomBar(QFrame):
    """Status label + pipeline progress bar + action buttons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("statusBar")
        self.setFixedHeight(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)

        self._status = QLabel("◈  READY — Import an image to begin")
        self._status.setObjectName("statusLabel")
        layout.addWidget(self._status)

        layout.addStretch()

        # Progress bar (hidden until processing starts)
        self._progress = QProgressBar()
        self._progress.setFixedWidth(160)
        self._progress.setVisible(False)
        self._progress.setRange(0, 8)
        layout.addWidget(self._progress)

        # Action buttons — enabled only after first successful process
        for label, attr_name, obj_name in [
            ("◈ VN",      "vn_btn",      "dialogBtn"),
            ("◈ PALETTE", "palette_btn", "dialogBtn"),
            ("◈ SHADER",  "shader_btn",  "dialogBtn"),
            ("◈ EXPORT",  "export_btn",  "exportBtn"),
        ]:
            btn = QPushButton(label)
            btn.setObjectName(obj_name)
            btn.setEnabled(False)
            btn.setFixedHeight(30)
            setattr(self, attr_name, btn)
            layout.addWidget(btn)

    def set_status(self, text: str):
        self._status.setText(f"◈  {text}")

    def show_progress(self, step: int, total: int, label: str):
        self._progress.setVisible(True)
        self._progress.setMaximum(total)
        self._progress.setValue(step)
        self.set_status(label)

    def hide_progress(self):
        self._progress.setVisible(False)

    def set_tools_enabled(self, enabled: bool):
        for attr in ("vn_btn", "palette_btn", "shader_btn", "export_btn"):
            getattr(self, attr).setEnabled(enabled)


# ─── Main window ──────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    """
    PixelForge main application window.

    Owns all tool windows as persistent non-modal dialogs.
    They stay alive across imports and receive updated images
    whenever the pipeline finishes a run.
    """

    def __init__(self):
        super().__init__()

        # ── State ─────────────────────────────────────────────────────────
        self._source_image:  "Image.Image | None" = None
        self._result_image:  "Image.Image | None" = None
        self._last_palette:  list                 = []
        self._worker:        "ProcessingWorker | None" = None
        self._run_config = PipelineConfig()     # settings of the current / last run

        # Set when settings change WHILE a worker is already running.
        # Rather than orphaning the live thread to start a new one (the
        # root cause of the old "QThread: Destroyed while thread is still
        # running" crash), we just flag that we owe the user a fresh run
        # and act on it once the current worker actually finishes/cancels.
        self._rerun_pending: bool = False
        self._closing = False       # a closed window must not start new work

        self._vn_config: "dict | None" = None   # active VN dialog, None = off

        # Tool windows — created lazily on first open, never destroyed
        self._vn_editor:      "VNDialogEditor | None" = None
        self._shader_editor:  "ShaderEditor   | None" = None
        self._palette_editor: "PaletteEditor  | None" = None

        # ── Debounce ──────────────────────────────────────────────────────
        # Wait 400ms after the last slider move before triggering a pipeline run.
        # Without this, every tick of every slider spawns a new worker.
        self._debounce = QTimer()
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(400)
        self._debounce.timeout.connect(self._run_processing)

        self._setup_window()
        self._setup_menu()
        self._build_ui()
        self._wire_signals()

    # ── Window setup ──────────────────────────────────────────────────────

    def _setup_window(self):
        self.setWindowTitle("PixelForge")
        self.setMinimumSize(1120, 700)
        self.resize(1360, 820)
        self.setStyleSheet(STYLESHEET)
        self.setAcceptDrops(True)

        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)

    def _setup_menu(self):
        bar = self.menuBar()

        # FILE
        fm = bar.addMenu("FILE")
        self._act(fm, "Import Image…",  self._open_image,   "Ctrl+O")
        fm.addSeparator()
        self._act(fm, "Export Result…", self._export_image, "Ctrl+S")
        self._act(fm, "Export 1:1 Grid…", self._export_grid, "Ctrl+Shift+G")
        fm.addSeparator()
        self._act(fm, "Quit",           QApplication.quit,  "Ctrl+Q")

        # VIEW
        vm = bar.addMenu("VIEW")
        for mode in ("ORIGINAL", "RESULT", "SPLIT"):
            a = vm.addAction(mode)
            a.triggered.connect(lambda _, m=mode: self._show_still(m))
        vm.addSeparator()
        self._act(vm, "Reset Zoom / Pan", self._preview_reset_zoom, "Ctrl+0")

        # Theme picker — saved to QSettings, applied on next launch
        vm.addSeparator()
        theme_menu = vm.addMenu("THEME")
        group = QActionGroup(self)
        group.setExclusive(True)
        for key, label in THEMES.items():
            a = theme_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(key == THEME)
            a.triggered.connect(lambda _, k=key: self._choose_theme(k))
            group.addAction(a)

        # PROCESS
        pm = bar.addMenu("PROCESS")
        self._act(pm, "Re-process Now", self._run_processing, "F5")

        # TOOLS
        tm = bar.addMenu("TOOLS")
        self._act(tm, "VN Dialog Editor…", self._open_vn_editor,      "Ctrl+Shift+V")
        tm.addSeparator()
        self._act(tm, "Shader Editor…",    self._open_shader_editor,  "Ctrl+Shift+S")
        self._act(tm, "Palette Editor…",   self._open_palette_editor, "Ctrl+Shift+P")
        self._act(tm, "Still / Animate Mode", self._toggle_mode, "Ctrl+Shift+A")

        # HELP
        hm = bar.addMenu("HELP")
        self._act(hm, "Keyboard Shortcuts", self._show_shortcuts, "F1")
        self._act(hm, "About PixelForge",   self._show_about)

    def _choose_theme(self, key: str):
        save_theme(key)
        if key == THEME:
            return
        QMessageBox.information(
            self, "Theme",
            f"{THEMES[key]} theme saved.\nRestart PixelForge to apply it.",
        )

    def _act(self, menu, label: str, slot, shortcut: str = "") -> QAction:
        a = QAction(label, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    # ── UI layout ─────────────────────────────────────────────────────────

    def _build_ui(self):
        central = self.centralWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 6, 8, 0)
        root.setSpacing(0)

        # Middle row: left panel | preview | right controls
        middle = QWidget()
        mid = QHBoxLayout(middle)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(6)

        self._import_panel = ImportPanel()
        mid.addWidget(self._import_panel)

        # Center: STILL | ANIMATE switch on top of the matching view
        center = QWidget()
        center_v = QVBoxLayout(center)
        center_v.setContentsMargins(0, 0, 0, 0)
        center_v.setSpacing(4)

        switch = QHBoxLayout()
        switch.setSpacing(4)
        self._still_btn   = QPushButton("STILL")
        self._animate_btn = QPushButton("ANIMATE")
        self._mode_group  = QButtonGroup(self)   # exclusive by default
        for btn, tip in (
            (self._still_btn,   "Edit the picture"),
            (self._animate_btn, "Turn the picture into a loop  (Ctrl+Shift+A)"),
        ):
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.setStyleSheet(
                small_button_css()
                + f"QPushButton:checked {{ background: {SEL_BG}; color: {SEL_FG}; }}"
                + f"QPushButton:disabled {{ color: {MID}; }}"
            )
            self._mode_group.addButton(btn)
            switch.addWidget(btn, 1)
        self._still_btn.setChecked(True)
        self._animate_btn.setEnabled(False)   # until an image is loaded
        center_v.addLayout(switch)

        self._preview = PreviewPanel()
        self._animation_editor = AnimationEditor()
        self._views = QStackedWidget()
        self._views.addWidget(self._preview)
        self._views.addWidget(self._animation_editor)
        center_v.addWidget(self._views, 1)
        mid.addWidget(center, 1)

        ctrl_frame = QFrame()
        ctrl_frame.setObjectName("sidePanel")
        # Widened from 290 -> 360px. This isn't cosmetic: at the new 13px
        # base font, the widest combo box entries ("Generate (Auto)",
        # "Floyd–Steinberg") need ~188px of functional width, and that has
        # to coexist with a 136px label column in the same row. Verified via
        # QFontMetrics, not guessed — see v1.1 changelog in README.
        ctrl_frame.setFixedWidth(360)
        ctrl_v = QVBoxLayout(ctrl_frame)
        ctrl_v.setContentsMargins(0, 0, 0, 0)
        ctrl_v.setSpacing(0)

        # Classic Mac title bar: horizontal stripes, title knocked out in white
        ctrl_hdr = QLabel(title_bar_html("PROCESSING ENGINE"))
        ctrl_hdr.setTextFormat(Qt.RichText)
        ctrl_hdr.setFixedHeight(24)
        ctrl_hdr.setStyleSheet(
            "font: bold 11px 'JetBrains Mono'; letter-spacing: 2px;"
            + title_bar_css()
        )
        ctrl_hdr.setAlignment(Qt.AlignCenter)
        ctrl_v.addWidget(ctrl_hdr)

        self._controls = ControlsPanel()
        self._tabs = QTabWidget()
        self._tabs.addTab(self._controls, "PIXEL")
        self._tabs.addTab(self._controls.fx_page, "FX")
        self._motion_tab = self._tabs.addTab(self._animation_editor.controls, "MOTION")
        self._tabs.setTabVisible(self._motion_tab, False)   # only in ANIMATE mode
        ctrl_v.addWidget(self._tabs)
        mid.addWidget(ctrl_frame)

        root.addWidget(middle, 1)

        self._bottom = BottomBar()
        root.addWidget(self._bottom)

    # ── Signal wiring ─────────────────────────────────────────────────────

    def _wire_signals(self):
        # Import panel
        self._import_panel.import_btn.clicked.connect(self._open_image)
        for btn in self._import_panel._preset_btns:
            btn.clicked.connect(self._apply_quick_preset)

        # Controls → pipeline re-run (debounced)
        self._controls.settings_changed.connect(self._debounce.start)

        # Controls → open tool windows
        self._controls.open_shader_editor.connect(self._open_shader_editor)
        self._controls.open_palette_editor.connect(self._open_palette_editor)
        self._controls.export_grid.connect(self._export_grid)

        # Bottom bar buttons
        self._bottom.export_btn.clicked.connect(self._export_image)
        self._bottom.vn_btn.clicked.connect(self._open_vn_editor)
        self._bottom.shader_btn.clicked.connect(self._open_shader_editor)
        self._bottom.palette_btn.clicked.connect(self._open_palette_editor)

        # STILL | ANIMATE
        self._animate_btn.toggled.connect(self._on_mode_changed)

    # ── Drag-and-drop ─────────────────────────────────────────────────────

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            exts = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tiff", ".gif")
            if any(u.toLocalFile().lower().endswith(exts)
                   for u in event.mimeData().urls()):
                event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if urls:
            self._load_image_from_path(urls[0].toLocalFile())

    # ── Image loading ─────────────────────────────────────────────────────

    def _open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Image",
            os.path.expanduser("~"),
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.tiff *.gif);;All (*.*)",
        )
        if path:
            self._load_image_from_path(path)

    def _load_image_from_path(self, path: str):
        try:
            img = Image.open(path).convert("RGB")
            img._source_path = path

            # Hard cap: dithering loops scale O(W*H), keep it sane
            max_dim = 2048
            if img.width > max_dim or img.height > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            self._source_image = img
            self._controls.set_source_size(*img.size)
            self._result_image = None
            self._preview.set_original(img)
            self._preview.clear_result()
            self._import_panel.update_info(source=img)
            self._bottom.set_tools_enabled(False)
            self._animate_btn.setEnabled(True)
            self._sync_animation()   # don't keep playing the previous picture
            self._bottom.set_status(
                f"Loaded: {os.path.basename(path)}  ({img.width}×{img.height})"
            )
            self._run_processing()

        except Exception as e:
            self._bottom.set_status(f"Load error: {e}")

    def _apply_quick_preset(self):
        name = self.sender().property("presetName")
        cfg = self._controls.config
        cfg.palette_mode         = "preset"
        cfg.preset_palette_name  = name
        cfg.custom_palette       = []
        self._controls._palette_mode.setCurrentIndex(1)
        self._controls._preset_combo.setCurrentText(name)
        self._controls._custom_palette_lbl.setText("Using: preset")
        self._run_processing()

    # ── Processing ────────────────────────────────────────────────────────

    def _run_processing(self):
        """
        Entry point for "please process the image now" — called by the
        debounce timer, F5, a preset click, or a fresh image import.

        IMPORTANT: if a worker is already running, we do NOT cancel it and
        immediately spin up a replacement. That's what used to cause
        "QThread: Destroyed while thread is still running" — wait() had a
        short fixed timeout, its result was never checked, and the old
        (possibly still-alive) thread object got dropped and garbage
        collected anyway. Instead we just ask it to cancel and remember
        that a fresh run is owed; _start_worker() only ever runs once the
        previous thread has actually finished.
        """
        if self._source_image is None or self._closing:
            return

        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._rerun_pending = True
            return

        self._start_worker()

    def _start_worker(self):
        """
        Actually create and start a ProcessingWorker. Only ever called when
        no other worker is alive — either directly from _run_processing(),
        or from _maybe_rerun() once the previous thread has fully stopped.
        """
        # Belt-and-suspenders: if this is ever reached while a thread is
        # somehow still alive, don't orphan it — just queue and bail.
        if self._worker is not None and self._worker.isRunning():
            self._rerun_pending = True
            return

        # The controls keep changing their config while the worker reads it.
        self._run_config = copy.deepcopy(self._controls.config)
        self._worker = ProcessingWorker(self._source_image, self._run_config)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_processing_done)
        self._worker.cancelled.connect(self._on_processing_cancelled)
        self._worker.error.connect(self._on_processing_error)
        self._worker.start()

        self._bottom.set_tools_enabled(False)

    def _maybe_rerun(self):
        """
        Called after a worker thread has fully stopped (success or
        cancellation). If settings changed again while it was busy,
        kick off the next run now that it's safe to do so.

        QTimer.singleShot(0, ...) defers to the next event-loop tick
        rather than calling _run_processing() inline from inside a
        signal handler — gives Qt a beat to finish tearing down the
        just-finished QThread before we touch self._worker again.
        """
        # The worker reports its result just before its thread ends. In that gap
        # it still counts as running, and a rerun would wait for a second report
        # that never comes.
        self._worker.wait()
        if self._rerun_pending:
            self._rerun_pending = False
            QTimer.singleShot(0, self._run_processing)

    # ── Worker callbacks ──────────────────────────────────────────────────

    def _on_progress(self, step: int, total: int, label: str):
        self._bottom.show_progress(step, total, label)

    def _on_processing_cancelled(self):
        """
        The worker stopped early because cancel() was honored mid-pipeline.
        This is the routine, expected outcome of dragging a slider while a
        previous run was still in flight — not an error, nothing to show
        the user beyond just... starting the next run.
        """
        self._bottom.hide_progress()
        self._maybe_rerun()

    def _on_processing_done(self, result: "Image.Image", palette: list):
        self._result_image  = result
        self._last_palette  = palette

        cfg    = self._run_config
        blocks = get_pixel_resolution(self._source_image, cfg.pixel_size)
        self._preview.set_result(result, max(1, cfg.pixel_size) * cfg.export_scale)
        self._controls.update_palette_swatch(palette)
        self._import_panel.update_info(
            source=self._source_image,
            output=result,
            palette_n=len(palette),
            blocks=blocks,
        )
        self._bottom.hide_progress()

        # Build status string
        notes = []
        if cfg.shader_enabled and cfg.shader_source:
            notes.append("shader ON")
        if cfg.custom_palette:
            notes.append(f"custom pal {len(cfg.custom_palette)}c")
        note_str = ("  |  " + "  |  ".join(notes)) if notes else ""

        self._bottom.set_status(
            f"Done  {result.width}×{result.height}"
            f"  |  {blocks[0]}×{blocks[1]} blocks"
            f"  |  {len(palette)} colors"
            f"  |  dither: {cfg.dither_mode}"
            f"{note_str}"
        )
        self._bottom.set_tools_enabled(True)

        # Push fresh result to all open tool windows
        for editor in (self._vn_editor, self._shader_editor, self._palette_editor):
            if editor is not None and editor.isVisible():
                editor.set_base_image(result)
        self._sync_animation()

        # Rare race: settings changed again right as this run was finishing
        # up (between its last checkpoint and emitting `finished`). Make
        # sure that request doesn't get silently dropped.
        self._maybe_rerun()

    def _on_processing_error(self, message: str):
        self._bottom.hide_progress()
        self._bottom.set_status("Processing error — see console")
        print(f"[PixelForge ERROR]\n{message}")
        QMessageBox.critical(
            self, "Processing Error",
            f"Pipeline failed:\n\n{message[:500]}"
        )
        # Don't auto-rerun on error — if the current settings (e.g. a buggy
        # custom shader) caused this, retrying immediately would just spam
        # the same error dialog. Drop the pending flag; the user's next
        # control tweak will naturally trigger a fresh attempt.
        self._rerun_pending = False

    # ── Export ────────────────────────────────────────────────────────────

    def _export_image(self):
        if self._animating():
            self._animation_editor.ask_export()
            return
        if self._result_image is None:
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Image",
            os.path.join(os.path.expanduser("~"), "pixelforge_export.png"),
            "PNG (*.png);;JPEG (*.jpg);;BMP (*.bmp)",
        )
        if not path:
            return

        try:
            export_img = self._preview.get_result_image() or self._result_image
            export_img.save(path)
            kb = os.path.getsize(path) // 1024
            self._bottom.set_status(
                f"Exported → {os.path.basename(path)}"
                f"  ({export_img.width}×{export_img.height},  {kb} KB)"
            )
        except Exception as e:
            self._bottom.set_status(f"Export failed: {e}")

    def _export_grid(self):
        """One pixel per block: small, exact, and without the FX."""
        if self._result_image is None:
            self._bottom.set_status("Import an image before exporting its grid")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export 1:1 Grid",
            os.path.join(os.path.expanduser("~"), "pixelforge_grid.png"),
            "PNG (*.png)",      # the only lossless choice, JPEG would smear every block
        )
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        try:
            image = make_pixel_art(self._source_image, self._run_config).image()
            image.save(path)
            self._bottom.set_status(
                f"Exported → {os.path.basename(path)}  ({image.width}×{image.height}, 1 px = 1 block)"
            )
        except Exception as e:
            self._bottom.set_status(f"Export failed: {e}")

    # ── Tool windows ──────────────────────────────────────────────────────

    def _open_vn_editor(self):
        if self._result_image is None:
            self._bottom.set_status("Run the pipeline first before opening VN Dialog")
            return

        if self._vn_editor is None:
            self._vn_editor = VNDialogEditor(self._result_image, self)
            self._vn_editor.setStyleSheet(STYLESHEET)
            self._vn_editor.accepted.connect(self._on_vn_accepted)
            self._vn_editor.rejected.connect(self._on_vn_rejected)
        else:
            self._vn_editor.set_base_image(self._result_image)

        self._vn_editor.show()
        self._vn_editor.raise_()
        self._vn_editor.activateWindow()

    def _on_vn_accepted(self):
        if self._vn_editor:
            cfg = self._vn_editor.get_config()
            self._set_vn_config(cfg)
            status = (
                "VN Dialog ACTIVE — will composite on export" if cfg
                else "VN Dialog disabled"
            )
            if cfg and self._animating() and not self._animation_editor.is_playing():
                status = "VN Dialog ACTIVE — press PLAY LOOP to see it"
            self._bottom.set_status(status)

    def _on_vn_rejected(self):
        if self._vn_editor and self._vn_editor.get_config() is None:
            self._set_vn_config(None)

    def _set_vn_config(self, cfg: "dict | None"):
        self._vn_config = cfg
        self._preview.set_vn_config(cfg)
        self._sync_vn_dialog()

    def _open_shader_editor(self):
        """
        Open the Shader Script Editor.

        If a result image exists, the editor uses it as the base for
        live shader preview. If only a source image exists (pre-pipeline),
        we use that instead — so users can even prototype shaders before
        importing a proper image.
        """
        base = self._result_image or self._source_image
        if base is None:
            self._bottom.set_status("Import an image before opening the Shader Editor")
            return

        if self._shader_editor is None:
            self._shader_editor = ShaderEditor(base, self)
            self._shader_editor.setStyleSheet(STYLESHEET)
            self._shader_editor.shader_applied.connect(self._on_shader_applied)
        else:
            self._shader_editor.set_base_image(base)

        self._shader_editor.show()
        self._shader_editor.raise_()
        self._shader_editor.activateWindow()

    def _on_shader_applied(self, result_image: "Image.Image"):
        """
        Fired when user clicks APPLY in the Shader Editor.

        Workflow:
          1. Pull the shader source + current param values from the editor.
          2. Push them into the pipeline config via controls panel.
          3. Show the shader output immediately in the preview
             (no need to wait for a full pipeline re-run).
          4. The pipeline will include the shader on all subsequent runs
             automatically because it's now in PipelineConfig.
        """
        if self._shader_editor is None:
            return

        source = self._shader_editor._editor.toPlainText().strip()
        params = self._shader_editor._param_controls.get_values()
        name   = (
            self._shader_editor._compiled.name
            if self._shader_editor._compiled else "Custom"
        )

        # Wire into the pipeline config (also auto-enables the shader stage)
        self._controls.set_active_shader(name, source, params)

        # Instant preview — skip the full pipeline re-run for this update
        self._result_image = result_image
        self._preview.set_result(result_image)

        self._bottom.set_status(
            f"Shader '{name}' applied to pipeline  ✓  "
            f"(re-runs will include it automatically)"
        )

    def _open_palette_editor(self):
        """
        Open the Palette Editor.

        Pre-populates with the current custom palette if set,
        or the last auto-generated palette if not.
        """
        base = self._result_image or self._source_image
        initial = self._controls.config.custom_palette or self._last_palette

        if self._palette_editor is None:
            self._palette_editor = PaletteEditor(
                initial_palette=initial or None,
                base_image=base,
                parent=self,
            )
            self._palette_editor.setStyleSheet(STYLESHEET)
            self._palette_editor.palette_applied.connect(self._on_palette_applied)
        else:
            if base:
                self._palette_editor.set_base_image(base)
            if initial:
                self._palette_editor.set_palette(initial)

        self._palette_editor.show()
        self._palette_editor.raise_()
        self._palette_editor.activateWindow()

    def _on_palette_applied(self, colors: list):
        """
        Fired when user clicks 'Send to Pipeline' in the Palette Editor.

        Injects the custom palette into PipelineConfig.
        set_custom_palette() emits settings_changed, which triggers
        the debounce timer, which triggers _run_processing().
        No extra call needed here.
        """
        self._controls.set_custom_palette(colors)
        self._bottom.set_status(
            f"Custom palette  ({len(colors)} colors)  sent to pipeline"
        )

    # ── STILL | ANIMATE ───────────────────────────────────────────────────

    def _animating(self) -> bool:
        return self._animate_btn.isChecked()

    def _toggle_mode(self):
        if self._source_image is None:
            self._bottom.set_status("Import an image before switching to ANIMATE")
            return
        (self._still_btn if self._animating() else self._animate_btn).setChecked(True)

    def _show_still(self, mode: str):
        """VIEW menu: ORIGINAL / RESULT / SPLIT only exist in STILL mode."""
        self._still_btn.setChecked(True)
        self._preview._set_mode(mode)

    def _on_mode_changed(self, animate: bool):
        self._sync_animation()
        self._views.setCurrentWidget(self._animation_editor if animate else self._preview)
        self._tabs.setTabVisible(self._motion_tab, animate)
        if animate:
            self._tabs.setCurrentIndex(self._motion_tab)

    def _sync_animation(self):
        """
        Give the animation the current picture and settings. Does nothing in
        STILL mode, so the animation costs no time while it isn't shown.

        It gets the SOURCE image plus the pipeline settings, not the result:
        things have to move on the pixel grid, below the FX. See core/animation.py.
        """
        if self._animating():
            self._sync_vn_dialog()
            self._animation_editor.set_source(self._source_image, self._controls.config)

    def _sync_vn_dialog(self):
        if self._animating():
            still = self._result_image or self._source_image
            self._animation_editor.set_vn_dialog(self._vn_config, still.width)

    def _preview_reset_zoom(self):
        self._preview._reset_zoom()

    # ── Help dialogs ──────────────────────────────────────────────────────

    def _show_shortcuts(self):
        html = f"""
<b style="color:{ACCENT};font-family:JetBrains Mono;font-size:13px">
  PIXELFORGE — KEYBOARD SHORTCUTS
</b><br><br>
<table style="font-family:JetBrains Mono;font-size:11px;color:{INK};" cellspacing="5">
<tr><td><b>Ctrl+O</b></td><td>Import image</td></tr>
<tr><td><b>Ctrl+S</b></td><td>Export result (GIF / MP4 in ANIMATE)</td></tr>
<tr><td><b>Ctrl+Shift+G</b></td><td>Export 1:1 grid (1 px = 1 block)</td></tr>
<tr><td><b>F5</b></td><td>Re-process now</td></tr>
<tr><td><b>Ctrl+0</b></td><td>Reset zoom / pan</td></tr>
<tr><td colspan="2"><br></td></tr>
<tr><td><b>Ctrl+Shift+V</b></td><td>VN Dialog Editor</td></tr>
<tr><td><b>Ctrl+Shift+S</b></td><td>Shader Script Editor</td></tr>
<tr><td><b>Ctrl+Shift+P</b></td><td>Palette Editor</td></tr>
<tr><td><b>Ctrl+Shift+A</b></td><td>Switch STILL / ANIMATE</td></tr>
<tr><td colspan="2"><br></td></tr>
<tr><td colspan="2" style="color:{MID};">Inside Shader Editor:</td></tr>
<tr><td><b>Ctrl+Enter</b></td><td>Run shader</td></tr>
<tr><td colspan="2"><br></td></tr>
<tr><td><b>F1</b></td><td>This dialog</td></tr>
<tr><td><b>Ctrl+Q</b></td><td>Quit</td></tr>
</table>
        """.strip()

        box = QMessageBox(self)
        box.setWindowTitle("Keyboard Shortcuts — F1")
        box.setTextFormat(Qt.RichText)
        box.setText(html)
        box.setStyleSheet(STYLESHEET)
        box.exec()

    def _show_about(self):
        html = f"""
<b style="color:{ACCENT};font-family:JetBrains Mono;font-size:15px">PIXELFORGE v1.5 beta</b><br>
<span style="font-family:JetBrains Mono;font-size:10px;color:{MID}">
Retro Anime Pixel Art Creative Workstation
</span><br><br>
<span style="font-family:JetBrains Mono;font-size:10px;color:{INK}">
Stack: Python · PySide6 · Pillow · NumPy · OpenCV · SciPy<br><br>
Pipeline stages:<br>
Sample blocks → Palette → Dither → Enlarge → FX → Shader → Export<br><br>
◈ No AI generation — 100% algorithmic image processing<br>
◈ Fully local — zero network dependency<br>
◈ Shader scripting via Python/NumPy DSL<br>
◈ GPL / HEX / ASE palette import &amp; export<br>
◈ VN dialog compositor for fake anime screenshots<br>
◈ Drag-and-drop image import
</span>
        """.strip()

        box = QMessageBox(self)
        box.setWindowTitle("About PixelForge")
        box.setTextFormat(Qt.RichText)
        box.setText(html)
        box.setStyleSheet(STYLESHEET)
        box.exec()

    # ── Window lifecycle ──────────────────────────────────────────────────

    def closeEvent(self, event):
        self._closing = True
        self._debounce.stop()
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            if not self._worker.wait(1500):
                # Cancellation checkpoints live BETWEEN pipeline stages and
                # BETWEEN individual FX passes — but a single custom shader
                # call (e.g. the builtin Halftone/Pixel Sorting shaders,
                # which are plain Python loops) isn't checkpointed inside
                # itself. If one of those is genuinely still grinding after
                # 1.5s, terminate() as a last-resort backstop rather than
                # hanging the app on quit. Unsafe in general, acceptable
                # here since the process is exiting regardless.
                print("[PixelForge] Worker didn't stop in time on close — terminating.")
                self._worker.terminate()
                self._worker.wait()
        for editor in (self._vn_editor, self._shader_editor, self._palette_editor):
            if editor:
                editor.close()
        self._animation_editor.shutdown()
        event.accept()
