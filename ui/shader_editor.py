"""
ui/shader_editor.py
-------------------
PixelForge Shader Script Editor

A QDialog split into three zones:
  LEFT   — Code editor (syntax-highlighted QPlainTextEdit)
  CENTER — Auto-generated parameter controls (built from @param annotations)
  RIGHT  — Live preview canvas

The editor compiles the shader on every change (debounced 600ms),
extracts @param annotations to build the controls panel dynamically,
then runs the shader against the current image for live feedback.

It's like a mini shadertoy.com, but running locally in numpy-space.
"""

from __future__ import annotations

import os
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QVBoxLayout, QSplitter,
    QPlainTextEdit, QLabel, QPushButton, QComboBox,
    QSlider, QCheckBox, QWidget, QScrollArea, QFrame,
    QSizePolicy, QFileDialog, QMessageBox, QSpinBox,
    QDoubleSpinBox, QColorDialog,
)
from PySide6.QtCore import Qt, QTimer, Signal, QThread
from PySide6.QtGui import (
    QFont, QColor, QSyntaxHighlighter, QTextCharFormat,
    QTextDocument, QKeySequence, QShortcut,
)

from PIL import Image
from core.shader_engine import (
    compile_shader, CompiledShader, ParamSpec,
    BUILTIN_SHADERS, ShaderHelpers,
)
from ui.panels.preview_panel import pil_to_qpixmap
from ui.style import (
    INK, PAPER, LINE, ACCENT, SEL_BG, SEL_FG, ERR_BG, ERR_FG, BW, RADIUS, SYNTAX,
    title_bar_css, title_bar_html,
)


# ─── Python syntax highlighter (retro-futurist palette) ──────────────────────

class PythonHighlighter(QSyntaxHighlighter):
    """
    Minimal Python syntax highlighting for the shader editor.
    Color scheme matches the PixelForge retro-futurist aesthetic.
    """

    def __init__(self, document: QTextDocument):
        super().__init__(document)
        self._rules: list[tuple] = []

        def fmt(color: str, bold: bool = False, italic: bool = False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:   f.setFontWeight(700)
            if italic: f.setFontItalic(True)
            return f

        import re

        # @param annotations — hot pink, stands out
        self._rules.append((
            re.compile(r"#\s*@param\b.*"),
            fmt(*SYNTAX["param"])
        ))

        # Keywords
        keywords = (
            r"\b(def|return|if|else|elif|for|while|in|not|and|or|is|"
            r"import|from|class|lambda|True|False|None|pass|break|"
            r"continue|with|as|try|except|finally|raise|yield)\b"
        )
        self._rules.append((re.compile(keywords), fmt(*SYNTAX["keyword"])))

        # Built-in functions
        builtins = r"\b(print|len|range|int|float|str|list|dict|tuple|bool|abs|min|max|sum|zip|enumerate|np|math)\b"
        self._rules.append((re.compile(builtins), fmt(*SYNTAX["builtin"])))

        # Strings
        self._rules.append((re.compile(r"'[^'\\]*(?:\\.[^'\\]*)*'"), fmt(*SYNTAX["string"])))
        self._rules.append((re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"'), fmt(*SYNTAX["string"])))
        self._rules.append((re.compile(r'"""[\s\S]*?"""'),            fmt(*SYNTAX["docstring"])))

        # Numbers
        self._rules.append((re.compile(r"\b\d+\.?\d*\b"), fmt(*SYNTAX["number"])))

        # Regular comments
        self._rules.append((re.compile(r"#[^@].*|#$"), fmt(*SYNTAX["comment"])))

        # Function definitions
        self._rules.append((re.compile(r"\bdef\s+(\w+)"), fmt(*SYNTAX["funcdef"])))

        # h. helper calls
        self._rules.append((re.compile(r"\bh\.(\w+)"), fmt(*SYNTAX["helper"])))

        # p['param'] accesses
        self._rules.append((re.compile(r"p\['\w+'\]"), fmt(*SYNTAX["paramaccess"])))

    def highlightBlock(self, text: str):
        for pattern, fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)


# ─── Shader runner thread ────────────────────────────────────────────────────

class ShaderRunner(QThread):
    """Runs the compiled shader on a background thread."""
    done  = Signal(object)   # PIL Image
    error = Signal(str)

    def __init__(self, shader: CompiledShader, image: Image.Image, params: dict):
        super().__init__()
        self._shader = shader
        self._image  = image
        self._params = params

    def run(self):
        try:
            result = self._shader.run(self._image, self._params)
            self.done.emit(result)
        except Exception as e:
            import traceback
            self.error.emit(f"{type(e).__name__}: {e}\n{traceback.format_exc()}")


# ─── Dynamic param control builder ──────────────────────────────────────────

class ParamControlWidget(QWidget):
    """
    Auto-generated controls panel built from a list of ParamSpec objects.
    When any control changes value, the `changed` signal fires with the
    full param dict.
    """
    changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._params: list[ParamSpec] = []
        self._widgets: dict[str, QWidget] = {}
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(8, 8, 8, 8)
        self._layout.setSpacing(6)
        self._layout.addStretch()

    def rebuild(self, params: list[ParamSpec]):
        """Destroy existing controls and rebuild from new param list."""
        # Clear
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self._params = params
        self._widgets = {}

        if not params:
            empty = QLabel("No @param annotations found.")
            empty.setObjectName("dimLabel")
            empty.setWordWrap(True)
            self._layout.addWidget(empty)
            self._layout.addStretch()
            return

        for spec in params:
            self._add_control(spec)

        self._layout.addStretch()

    def _add_control(self, spec: ParamSpec):
        """Create the appropriate widget for this param type."""
        row_widget = QWidget()
        row_layout = QVBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 4)
        row_layout.setSpacing(2)

        lbl = QLabel(f"{spec.label or spec.name}")
        lbl.setObjectName("dimLabel")
        row_layout.addWidget(lbl)

        if spec.ptype == "float":
            ctrl = self._float_slider(spec)
        elif spec.ptype == "int":
            ctrl = self._int_slider(spec)
        elif spec.ptype == "bool":
            ctrl = self._checkbox(spec)
        elif spec.ptype == "color":
            ctrl = self._color_button(spec)
        elif spec.ptype == "select":
            ctrl = self._select_combo(spec)
        else:
            ctrl = QLabel(f"? {spec.ptype}")

        row_layout.addWidget(ctrl)
        self._layout.addWidget(row_widget)
        self._widgets[spec.name] = ctrl

    def _float_slider(self, spec: ParamSpec) -> QWidget:
        container = QWidget()
        hl = QHBoxLayout(container)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)

        precision = 100
        slider = QSlider(Qt.Horizontal)
        slider.setRange(int(spec.minimum * precision), int(spec.maximum * precision))
        slider.setValue(int(spec.default * precision))

        val_lbl = QLabel(f"{spec.default:.2f}")
        val_lbl.setObjectName("valueLabel")
        val_lbl.setFixedWidth(44)

        def on_change(v):
            real = v / precision
            val_lbl.setText(f"{real:.2f}")
            self._emit()

        slider.valueChanged.connect(on_change)
        hl.addWidget(slider)
        hl.addWidget(val_lbl)

        slider._get_value = lambda: slider.value() / precision
        return container

    def _int_slider(self, spec: ParamSpec) -> QWidget:
        container = QWidget()
        hl = QHBoxLayout(container)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(int(spec.minimum), int(spec.maximum))
        slider.setValue(int(spec.default))

        val_lbl = QLabel(str(spec.default))
        val_lbl.setObjectName("valueLabel")
        val_lbl.setFixedWidth(44)

        def on_change(v):
            val_lbl.setText(str(v))
            self._emit()

        slider.valueChanged.connect(on_change)
        hl.addWidget(slider)
        hl.addWidget(val_lbl)

        slider._get_value = lambda: slider.value()
        return container

    def _checkbox(self, spec: ParamSpec) -> QCheckBox:
        chk = QCheckBox("Enabled")
        chk.setChecked(bool(spec.default))
        chk.toggled.connect(lambda _: self._emit())
        chk._get_value = lambda: chk.isChecked()
        return chk

    def _color_button(self, spec: ParamSpec) -> QWidget:
        container = QWidget()
        hl = QHBoxLayout(container)
        hl.setContentsMargins(0, 0, 0, 0)

        color = list(spec.default)
        hex_str = "#{:02X}{:02X}{:02X}".format(*color)

        btn = QPushButton(hex_str)
        r, g, b = color
        btn.setStyleSheet(
            f"background: rgb({r},{g},{b}); color: {'#000' if (r+g+b)>380 else '#fff'};"
            f"border: {BW}px solid {LINE}; border-radius: {RADIUS}px;"
            f"font: 12px 'JetBrains Mono';"
        )

        def pick():
            chosen = QColorDialog.getColor(QColor(*color), None, "Pick Color")
            if chosen.isValid():
                color[0] = chosen.red()
                color[1] = chosen.green()
                color[2] = chosen.blue()
                h = "#{:02X}{:02X}{:02X}".format(*color)
                btn.setText(h)
                btn.setStyleSheet(
                    f"background: rgb({color[0]},{color[1]},{color[2]});"
                    f"color: {'#000' if sum(color)>380 else '#fff'};"
                    f"border: {BW}px solid {LINE}; border-radius: {RADIUS}px;"
                    f"font: 12px 'JetBrains Mono';"
                )
                self._emit()

        btn.clicked.connect(pick)
        btn._get_value = lambda: tuple(color)
        hl.addWidget(btn)
        return container

    def _select_combo(self, spec: ParamSpec) -> QComboBox:
        combo = QComboBox()
        combo.addItems(spec.options)
        if spec.default in spec.options:
            combo.setCurrentText(spec.default)
        combo.currentTextChanged.connect(lambda _: self._emit())
        combo._get_value = lambda: combo.currentText()
        return combo

    def _get_widget_value(self, name: str, spec: ParamSpec):
        w = self._widgets.get(name)
        if w is None:
            return spec.default_dict_value()

        # Try to get the inner value widget
        getter = getattr(w, "_get_value", None)
        if getter:
            return spec.coerce(getter())

        # Find child with _get_value
        for child in w.findChildren(QWidget):
            getter = getattr(child, "_get_value", None)
            if getter:
                return spec.coerce(getter())

        return spec.default_dict_value()

    def get_values(self) -> dict:
        return {
            spec.name: self._get_widget_value(spec.name, spec)
            for spec in self._params
        }

    def _emit(self):
        self.changed.emit(self.get_values())


# ─── Main shader editor dialog ───────────────────────────────────────────────

EDITOR_PLACEHOLDER = '''# @param float intensity  0.0  1.0  0.5   "Effect intensity"
# @param color  tint      (0, 200, 255)        "Tint color"

def process(arr, p, h):
    """
    arr : np.float32 (H, W, 3)  — pixel data in [0, 255]
    p   : dict                  — your @param values
    h   : ShaderHelpers         — blur, edge, hsl_shift, clamp...
    returns: np.float32 (H, W, 3)
    """
    result = arr.copy()

    # Example: tint bright pixels
    bright = arr.mean(axis=2) > 150
    tint   = h.tint(result, p['tint'], strength=p['intensity'])
    result[bright] = tint[bright]

    return h.clamp(result)
'''


class ShaderEditor(QDialog):

    shader_applied = Signal(object)   # emits PIL Image when applied

    def __init__(self, base_image: Image.Image, parent=None):
        super().__init__(parent)
        self._base_image = base_image
        self._compiled:  CompiledShader | None = None
        self._runner:    ShaderRunner   | None = None
        self._preview_img: Image.Image  | None = None
        self._rerun_pending: bool = False

        self._compile_debounce = QTimer()
        self._compile_debounce.setSingleShot(True)
        self._compile_debounce.setInterval(600)
        self._compile_debounce.timeout.connect(self._do_compile)

        self.setWindowTitle("PixelForge :: Shader Script Editor")
        self.setMinimumSize(1100, 660)
        self.setModal(False)

        self._build_ui()
        self._load_shader_text(EDITOR_PLACEHOLDER)

    # ── UI ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top toolbar ───────────────────────────────────────────────────
        toolbar = QFrame()
        toolbar.setFixedHeight(44)
        toolbar.setObjectName("toolBar")  # styled in ui/style.py
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(10, 0, 10, 0)
        tb_layout.setSpacing(8)

        tb_layout.addWidget(self._header_label("SHADER SCRIPT EDITOR"))

        # Built-in library dropdown
        self._builtin_combo = QComboBox()
        self._builtin_combo.addItem("— Load Built-in —")
        self._builtin_combo.addItems(list(BUILTIN_SHADERS.keys()))
        self._builtin_combo.setFixedWidth(180)
        self._builtin_combo.currentTextChanged.connect(self._load_builtin)
        tb_layout.addWidget(self._builtin_combo)

        tb_layout.addStretch()

        for label, slot, obj_name in [
            ("OPEN .py", self._open_file,   None),
            ("SAVE .py", self._save_file,   None),
            ("▶  RUN",   self._run_shader,  "exportBtn"),
            ("APPLY",    self._apply_result, "importBtn"),
        ]:
            btn = QPushButton(label)
            if obj_name:
                btn.setObjectName(obj_name)
            btn.setFixedHeight(28)
            btn.clicked.connect(slot)
            tb_layout.addWidget(btn)

        root.addWidget(toolbar)

        # ── Main splitter ─────────────────────────────────────────────────
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(3)

        # ── Left: code editor ────────────────────────────────────────────
        editor_frame = QFrame()
        editor_frame.setObjectName("sidePanel")
        editor_v = QVBoxLayout(editor_frame)
        editor_v.setContentsMargins(0, 0, 0, 0)
        editor_v.setSpacing(0)

        editor_v.addWidget(self._zone_label("SOURCE CODE"))

        self._editor = QPlainTextEdit()
        self._editor.setFont(QFont("JetBrains Mono", 13))
        self._editor.setStyleSheet(
            "QPlainTextEdit {"
            f"  background: {PAPER};"
            f"  color: {INK};"
            "  border: none;"
            "  padding: 8px;"
            f"  selection-background-color: {SEL_BG};"
            f"  selection-color: {SEL_FG};"
            "}"
        )
        self._editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self._editor.setTabStopDistance(28)

        # Syntax highlighting
        self._highlighter = PythonHighlighter(self._editor.document())

        # Auto-compile on text change (debounced)
        self._editor.textChanged.connect(self._compile_debounce.start)

        editor_v.addWidget(self._editor)

        # Error/status bar beneath editor
        self._status_lbl = QLabel("◈  Ready — write your shader above")
        self._status_lbl.setFixedHeight(30)
        self._set_status("Ready — write your shader above")
        editor_v.addWidget(self._status_lbl)

        splitter.addWidget(editor_frame)

        # ── Center: auto-generated param controls ─────────────────────────
        params_frame = QFrame()
        params_frame.setObjectName("sidePanel")
        params_frame.setMinimumWidth(240)
        params_frame.setMaximumWidth(300)
        params_v = QVBoxLayout(params_frame)
        params_v.setContentsMargins(0, 0, 0, 0)
        params_v.setSpacing(0)

        params_v.addWidget(self._zone_label("PARAMETERS"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._param_controls = ParamControlWidget()
        self._param_controls.changed.connect(self._on_params_changed)
        scroll.setWidget(self._param_controls)
        params_v.addWidget(scroll)

        run_from_params = QPushButton("▶  RUN WITH THESE PARAMS")
        run_from_params.setObjectName("exportBtn")
        run_from_params.setFixedHeight(32)
        run_from_params.clicked.connect(self._run_shader)
        params_v.addWidget(run_from_params)

        splitter.addWidget(params_frame)

        # ── Right: live preview ───────────────────────────────────────────
        preview_frame = QFrame()
        preview_frame.setObjectName("previewContainer")
        preview_v = QVBoxLayout(preview_frame)
        preview_v.setContentsMargins(4, 4, 4, 4)
        preview_v.setSpacing(4)

        preview_v.addWidget(self._zone_label("LIVE PREVIEW"))

        self._preview_label = QLabel()
        self._preview_label.setAlignment(Qt.AlignCenter)
        self._preview_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._preview_label.setStyleSheet(f"background: {PAPER}; border: {BW}px solid {LINE};")
        preview_v.addWidget(self._preview_label)

        self._perf_label = QLabel("")
        self._perf_label.setObjectName("dimLabel")
        self._perf_label.setAlignment(Qt.AlignRight)
        self._perf_label.setFixedHeight(18)
        preview_v.addWidget(self._perf_label)

        splitter.addWidget(preview_frame)
        splitter.setSizes([520, 260, 320])

        root.addWidget(splitter, 1)

        # Ctrl+Return shortcut → run
        run_sc = QShortcut(QKeySequence("Ctrl+Return"), self)
        run_sc.activated.connect(self._run_shader)

    # ── Helpers ───────────────────────────────────────────────────────────

    def _header_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            f"font: bold 12px 'JetBrains Mono'; color:{ACCENT};"
            "letter-spacing:3px;"
        )
        return lbl

    def _zone_label(self, text: str) -> QLabel:
        # Striped classic-Mac title bar with the name knocked out in white
        lbl = QLabel(title_bar_html(text))
        lbl.setTextFormat(Qt.RichText)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setFixedHeight(24)
        lbl.setStyleSheet(
            "font: bold 11px 'JetBrains Mono'; letter-spacing:2px;"
            + title_bar_css()
        )
        return lbl

    def _set_status(self, text: str, error: bool = False):
        # Only errors use the theme's error bar colors.
        fg, bg = (ERR_FG, ERR_BG) if error else (INK, PAPER)
        self._status_lbl.setStyleSheet(
            f"background:{bg}; color:{fg};"
            f"font:12px 'JetBrains Mono'; padding:0 8px;"
            f"border:none; border-top:{BW}px solid {LINE};"
        )
        self._status_lbl.setText(f"◈  {text}")

    def _load_shader_text(self, text: str):
        self._editor.setPlainText(text)

    def _update_preview(self, img: Image.Image):
        self._preview_img = img
        lw = max(100, self._preview_label.width())
        lh = max(100, self._preview_label.height())
        px = pil_to_qpixmap(img)
        self._preview_label.setPixmap(
            px.scaled(lw, lh, Qt.KeepAspectRatio, Qt.FastTransformation)
        )

    # ── Compile flow ──────────────────────────────────────────────────────

    def _do_compile(self):
        source = self._editor.toPlainText().strip()
        if not source:
            return

        try:
            self._compiled = compile_shader(source, name="Custom")
            self._param_controls.rebuild(self._compiled.params)
            n = len(self._compiled.params)
            self._set_status(
                f"Compiled OK — {n} param{'s' if n!=1 else ''} detected "
                f"| Ctrl+Enter to run"
            )
        except ValueError as e:
            self._compiled = None
            short = str(e)[:120]
            self._set_status(f"Compile error: {short}", error=True)

    def _on_params_changed(self, _values: dict):
        # Re-run automatically when params change IF we have a compiled shader
        if self._compiled:
            self._run_shader()

    # ── Run ───────────────────────────────────────────────────────────────

    def _run_shader(self):
        if self._compiled is None:
            self._do_compile()
        if self._compiled is None:
            return
        if self._base_image is None:
            return

        # If a runner is still alive, don't orphan it — request it to
        # finish naturally and remember that we owe another run.
        # Dropping the reference to a still-running QThread is what causes
        # "QThread: Destroyed while thread is still running".
        if self._runner and self._runner.isRunning():
            self._rerun_pending = True
            return

        params = self._param_controls.get_values()

        import time
        self._t0 = time.perf_counter()
        self._set_status("Running shader…")

        self._runner = ShaderRunner(self._compiled, self._base_image, params)
        self._runner.done.connect(self._on_shader_done)
        self._runner.error.connect(self._on_shader_error)
        self._runner.start()

    def _on_shader_done(self, result: Image.Image):
        import time
        elapsed = (time.perf_counter() - self._t0) * 1000
        self._update_preview(result)
        self._set_status(
            f"OK — {elapsed:.0f}ms | Ctrl+Enter to re-run | APPLY to use in pipeline"
        )
        self._perf_label.setText(f"{elapsed:.0f} ms")
        self._maybe_rerun_shader()

    def _on_shader_error(self, msg: str):
        first_line = msg.split("\n")[0][:100]
        self._set_status(f"Runtime error: {first_line}", error=True)
        print(f"[ShaderEditor] Runtime error:\n{msg}")
        self._maybe_rerun_shader()

    def _maybe_rerun_shader(self):
        """
        If a _run_shader() call was deferred because the previous runner
        was still alive, start the next run now that the thread is done.
        QTimer.singleShot(0, ...) defers to the next event-loop tick so
        Qt finishes tearing down the old QThread first.
        """
        if self._rerun_pending:
            self._rerun_pending = False
            QTimer.singleShot(0, self._run_shader)

    # ── File IO ───────────────────────────────────────────────────────────

    def _load_builtin(self, name: str):
        if name in BUILTIN_SHADERS:
            self._load_shader_text(BUILTIN_SHADERS[name])
            self._builtin_combo.setCurrentIndex(0)  # reset to placeholder

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Shader Script",
            os.path.expanduser("~"),
            "Python Shader (*.py);;All Files (*.*)"
        )
        if path:
            with open(path, "r", encoding="utf-8") as f:
                self._load_shader_text(f.read())

    def _save_file(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Shader Script",
            os.path.join(os.path.expanduser("~"), "my_shader.py"),
            "Python Shader (*.py)"
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self._editor.toPlainText())
            self._set_status(f"Saved → {os.path.basename(path)}")

    def _apply_result(self):
        if self._preview_img:
            self.shader_applied.emit(self._preview_img)
            self._set_status("Result applied to pipeline output ✓")

    # ── Public API ────────────────────────────────────────────────────────

    def set_base_image(self, img: Image.Image):
        self._base_image = img

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._preview_img:
            self._update_preview(self._preview_img)
