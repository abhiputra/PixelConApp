"""
ui/panels/controls_panel.py
----------------------------
The right-side controls panel — all the knobs and switches for the pipeline.

Layout: vertical scroll area containing collapsible GroupBoxes,
one per pipeline stage. Each control directly updates the PipelineConfig.
Uses a "live update" model: any change triggers a re-process signal.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QScrollArea,
    QLabel, QSlider, QComboBox, QCheckBox, QSpinBox,
    QGroupBox, QPushButton, QFrame, QDoubleSpinBox,
    QSizePolicy,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from core.pipeline import PipelineConfig, FXConfig
from core.dither import DITHER_MODES
from core.palette import PRESET_PALETTES
from ui.style import LINE, DIVIDER_HEIGHT, divider_css

class SliderRow(QWidget):
    """A labeled slider + value display combo."""
    value_changed = Signal(float)

    def __init__(
        self, label: str, min_val: float, max_val: float,
        default: float, decimals: int = 0, parent=None
    ):
        super().__init__(parent)
        self._decimals = decimals
        self._scale = 10 ** decimals

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        lbl = QLabel(label)
        lbl.setFixedWidth(136)
        lbl.setObjectName("dimLabel")

        self._slider = QSlider(Qt.Horizontal)
        self._slider.setMinimum(int(min_val * self._scale))
        self._slider.setMaximum(int(max_val * self._scale))
        self._slider.setValue(int(default * self._scale))
        self._slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._val_lbl = QLabel(self._format(default))
        self._val_lbl.setObjectName("valueLabel")
        self._val_lbl.setFixedWidth(46)
        self._val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        layout.addWidget(lbl)
        layout.addWidget(self._slider)
        layout.addWidget(self._val_lbl)

        self._slider.valueChanged.connect(self._on_change)

    def _format(self, v: float) -> str:
        return f"{v:.{self._decimals}f}"

    def _on_change(self, int_val: int):
        v = int_val / self._scale
        self._val_lbl.setText(self._format(v))
        self.value_changed.emit(v)

    def value(self) -> float:
        return self._slider.value() / self._scale

    def set_value(self, v: float):
        self._slider.setValue(int(v * self._scale))


class SectionHeader(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(f"◈  {text}", parent)
        self.setObjectName("sectionHeader")
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.HLine)
        self.setFixedHeight(DIVIDER_HEIGHT)
        self.setStyleSheet(divider_css())


class ControlsPanel(QWidget):
    """
    Right-side controls panel.
    Emits `settings_changed` whenever any value is modified.
    Emits `open_shader_editor` / `open_palette_editor` when the user
    clicks the respective launch buttons.
    """
    settings_changed    = Signal()
    open_shader_editor  = Signal()
    open_palette_editor = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = PipelineConfig()
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Scrollable area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)

        inner_widget = QWidget()
        inner_widget.setObjectName("controlsInner")
        self._layout = QVBoxLayout(inner_widget)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(8)

        # ── Build each section ────────────────────────────────────────────

        self._build_pixelation_section()
        self._layout.addWidget(Divider())
        self._build_palette_section()
        self._layout.addWidget(Divider())
        self._build_dither_section()
        self._layout.addWidget(Divider())
        self._build_fx_section()
        self._layout.addWidget(Divider())
        self._build_shader_section()
        self._layout.addWidget(Divider())
        self._build_export_section()

        self._layout.addStretch()

        scroll.setWidget(inner_widget)
        outer.addWidget(scroll)

    # ── Pixelation ────────────────────────────────────────────────────────

    def _build_pixelation_section(self):
        self._layout.addWidget(SectionHeader("PIXELATION"))

        self._pixel_size = SliderRow("Block Size", 1, 32, self.config.pixel_size, 0)
        self._pixel_size.value_changed.connect(
            lambda v: self._set("pixel_size", int(v))
        )
        self._layout.addWidget(self._pixel_size)

    # ── Palette ───────────────────────────────────────────────────────────

    def _build_palette_section(self):
        self._layout.addWidget(SectionHeader("PALETTE"))

        # Mode toggle
        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Mode")
        mode_lbl.setObjectName("dimLabel")
        mode_lbl.setFixedWidth(136)

        self._palette_mode = QComboBox()
        self._palette_mode.addItems(["Generate (Auto)", "Preset Palette"])
        self._palette_mode.currentIndexChanged.connect(self._on_palette_mode_change)
        mode_row.addWidget(mode_lbl)
        mode_row.addWidget(self._palette_mode)
        self._layout.addLayout(mode_row)

        # Color count (for "generate" mode)
        self._n_colors = SliderRow("Colors", 2, 64, self.config.n_colors, 0)
        self._n_colors.value_changed.connect(
            lambda v: self._set("n_colors", int(v))
        )
        self._layout.addWidget(self._n_colors)

        # Quantization method
        # NOTE: wrapped in an explicit QWidget (self._method_row_widget) so we
        # can toggle ITS visibility in _on_palette_mode_change. Don't add the
        # QHBoxLayout directly via addLayout() and then call .parentWidget()
        # on a child — that returns the panel's outer container, not this row,
        # and hiding it nukes the entire right-side controls panel.
        method_row = QHBoxLayout()
        method_lbl = QLabel("Algorithm")
        method_lbl.setObjectName("dimLabel")
        method_lbl.setFixedWidth(136)

        self._quant_method = QComboBox()
        self._quant_method.addItems(["Median Cut", "Octree", "K-Means"])
        self._quant_method.currentIndexChanged.connect(self._on_quant_method_change)
        method_row.addWidget(method_lbl)
        method_row.addWidget(self._quant_method)

        self._method_row_widget = QWidget()
        self._method_row_widget.setLayout(method_row)
        self._layout.addWidget(self._method_row_widget)

        # Preset selector (hidden by default)
        preset_row = QHBoxLayout()
        preset_lbl = QLabel("Preset")
        preset_lbl.setObjectName("dimLabel")
        preset_lbl.setFixedWidth(136)

        self._preset_combo = QComboBox()
        self._preset_combo.addItems(list(PRESET_PALETTES.keys()))
        self._preset_combo.currentTextChanged.connect(
            lambda t: self._set("preset_palette_name", t)
        )
        preset_row.addWidget(preset_lbl)
        preset_row.addWidget(self._preset_combo)
        self._preset_row_widget = QWidget()
        self._preset_row_widget.setLayout(preset_row)
        self._preset_row_widget.setVisible(False)
        self._layout.addWidget(self._preset_row_widget)

        # Color palette swatch display (updated after processing)
        self._palette_swatch = PaletteSwatchWidget()
        self._layout.addWidget(self._palette_swatch)

        # Custom palette indicator + open editor button
        self._custom_palette_lbl = QLabel("Using: auto-quantize")
        self._custom_palette_lbl.setObjectName("dimLabel")
        self._custom_palette_lbl.setWordWrap(True)
        self._layout.addWidget(self._custom_palette_lbl)

        palette_btn_row = QHBoxLayout()
        open_pal_btn = QPushButton("◈ PALETTE EDITOR")
        open_pal_btn.setObjectName("dialogBtn")
        open_pal_btn.setToolTip("Open the visual palette editor (Ctrl+Shift+P)")
        open_pal_btn.clicked.connect(self.open_palette_editor.emit)
        clear_pal_btn = QPushButton("Reset")
        clear_pal_btn.setFixedWidth(96)
        clear_pal_btn.setToolTip("Clear custom palette, revert to auto-quantize")
        clear_pal_btn.clicked.connect(self._clear_custom_palette)
        palette_btn_row.addWidget(open_pal_btn)
        palette_btn_row.addWidget(clear_pal_btn)
        self._layout.addLayout(palette_btn_row)

    def _on_palette_mode_change(self, idx: int):
        is_preset = idx == 1
        self._preset_row_widget.setVisible(is_preset)
        self._n_colors.setVisible(not is_preset)
        self._method_row_widget.setVisible(not is_preset)
        self.config.palette_mode = "preset" if is_preset else "generate"
        self.settings_changed.emit()

    def _on_quant_method_change(self, idx: int):
        methods = ["median_cut", "octree", "kmeans"]
        self.config.quantize_method = methods[idx]
        self.settings_changed.emit()

    # ── Dithering ─────────────────────────────────────────────────────────

    def _build_dither_section(self):
        self._layout.addWidget(SectionHeader("DITHERING"))

        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Mode")
        mode_lbl.setObjectName("dimLabel")
        mode_lbl.setFixedWidth(136)

        self._dither_mode = QComboBox()
        self._dither_mode.addItems(list(DITHER_MODES.keys()))
        self._dither_mode.setCurrentIndex(1)  # Floyd-Steinberg default
        self._dither_mode.currentTextChanged.connect(self._on_dither_mode_change)
        mode_row.addWidget(mode_lbl)
        mode_row.addWidget(self._dither_mode)
        self._layout.addLayout(mode_row)

        self._dither_intensity = SliderRow(
            "Intensity", 0.1, 2.0, self.config.dither_intensity, 1
        )
        self._dither_intensity.value_changed.connect(
            lambda v: self._set("dither_intensity", v)
        )
        self._layout.addWidget(self._dither_intensity)

    def _on_dither_mode_change(self, text: str):
        self.config.dither_mode = DITHER_MODES.get(text, "floyd_steinberg")
        # Intensity only applies to parametric modes
        has_intensity = "Bayer" in text or "Blue Noise" in text
        self._dither_intensity.setEnabled(has_intensity)
        self.settings_changed.emit()

    # ── FX ────────────────────────────────────────────────────────────────

    def _build_fx_section(self):
        self._layout.addWidget(SectionHeader("FX ENGINE"))
        fx = self.config.fx

        # Scanlines
        self._fx_scanlines = self._fx_row("CRT Scanlines", "scanlines_enabled")
        self._scanline_intensity = SliderRow("  └ Intensity", 0.1, 1.0, fx.scanlines_intensity, 1)
        self._scanline_intensity.value_changed.connect(
            lambda v: self._set_fx("scanlines_intensity", v)
        )
        self._layout.addWidget(self._scanline_intensity)

        # Bloom
        self._fx_bloom = self._fx_row("Bloom / Glow", "bloom_enabled")
        self._bloom_intensity = SliderRow("  └ Intensity", 0.1, 1.5, fx.bloom_intensity, 1)
        self._bloom_intensity.value_changed.connect(
            lambda v: self._set_fx("bloom_intensity", v)
        )
        self._layout.addWidget(self._bloom_intensity)

        # Glitch
        self._fx_glitch = self._fx_row("RGB Glitch", "glitch_enabled")
        self._glitch_offset = SliderRow("  └ Offset", 1, 12, fx.glitch_h_offset, 0)
        self._glitch_offset.value_changed.connect(
            lambda v: self._set_fx("glitch_h_offset", int(v))
        )
        self._layout.addWidget(self._glitch_offset)

        # Chromatic Aberration
        self._fx_chroma = self._fx_row("Chromatic Aberr.", "chroma_ab_enabled")
        self._chroma_offset = SliderRow("  └ Offset", 1, 12, fx.chroma_ab_offset, 0)
        self._chroma_offset.value_changed.connect(
            lambda v: self._set_fx("chroma_ab_offset", int(v))
        )
        self._layout.addWidget(self._chroma_offset)

        # Ghost Trail
        self._fx_ghost = self._fx_row("Ghost Trail", "ghost_enabled")
        self._ghost_alpha = SliderRow("  └ Opacity", 0.05, 0.6, fx.ghost_alpha, 2)
        self._ghost_alpha.value_changed.connect(
            lambda v: self._set_fx("ghost_alpha", v)
        )
        self._layout.addWidget(self._ghost_alpha)

        # Vignette
        self._fx_vignette = self._fx_row("Vignette", "vignette_enabled")
        self._vignette_intensity = SliderRow("  └ Intensity", 0.1, 1.0, fx.vignette_intensity, 1)
        self._vignette_intensity.value_changed.connect(
            lambda v: self._set_fx("vignette_intensity", v)
        )
        self._layout.addWidget(self._vignette_intensity)

        # Noise
        self._fx_noise = self._fx_row("Film Grain", "noise_enabled")
        self._noise_intensity = SliderRow("  └ Intensity", 0.01, 0.3, fx.noise_intensity, 2)
        self._noise_intensity.value_changed.connect(
            lambda v: self._set_fx("noise_intensity", v)
        )
        self._layout.addWidget(self._noise_intensity)

    def _fx_row(self, label: str, attr: str) -> QCheckBox:
        chk = QCheckBox(label)
        chk.setChecked(False)
        chk.toggled.connect(lambda checked: self._set_fx(attr, checked))
        self._layout.addWidget(chk)
        return chk

    # ── Shader ────────────────────────────────────────────────────────────

    def _build_shader_section(self):
        self._layout.addWidget(SectionHeader("SHADER SCRIPT"))

        # Enable checkbox
        self._shader_enabled = QCheckBox("Enable Shader Stage")
        self._shader_enabled.setToolTip(
            "Run a custom Python shader after the FX chain.\n"
            "Write your script in the Shader Editor."
        )
        self._shader_enabled.toggled.connect(self._on_shader_toggle)
        self._layout.addWidget(self._shader_enabled)

        # Current shader name display
        self._shader_name_lbl = QLabel("No shader loaded")
        self._shader_name_lbl.setObjectName("dimLabel")
        self._shader_name_lbl.setWordWrap(True)
        self._layout.addWidget(self._shader_name_lbl)

        # Open editor button
        open_btn = QPushButton("◈ OPEN SHADER EDITOR")
        open_btn.setObjectName("dialogBtn")
        open_btn.setToolTip("Open the full shader scripting editor (Ctrl+Shift+S)")
        open_btn.clicked.connect(self.open_shader_editor.emit)
        self._layout.addWidget(open_btn)

        # Clear shader button
        clear_btn = QPushButton("Clear Shader")
        clear_btn.clicked.connect(self._clear_shader)
        self._layout.addWidget(clear_btn)

    def _on_shader_toggle(self, enabled: bool):
        self.config.shader_enabled = enabled
        self.settings_changed.emit()

    def _clear_shader(self):
        self.config.shader_enabled = False
        self.config.shader_source  = ""
        self.config.shader_params  = {}
        self._shader_enabled.setChecked(False)
        self._shader_name_lbl.setText("No shader loaded")
        self.settings_changed.emit()

    def set_active_shader(self, name: str, source: str, params: dict):
        """Called by MainWindow when user applies a shader from the editor."""
        self.config.shader_source = source
        self.config.shader_params = params
        self._shader_name_lbl.setText(f"▶  {name}")
        if not self._shader_enabled.isChecked():
            self._shader_enabled.setChecked(True)   # auto-enable on apply
        else:
            self.settings_changed.emit()

    # ── Palette tools ─────────────────────────────────────────────────────
    # (Integrated into existing palette section — open button added below)

    # ── Export ────────────────────────────────────────────────────────────

    def _build_export_section(self):
        self._layout.addWidget(SectionHeader("OUTPUT"))

        scale_row = QHBoxLayout()
        scale_lbl = QLabel("Export Scale")
        scale_lbl.setObjectName("dimLabel")
        scale_lbl.setFixedWidth(136)

        self._export_scale = QComboBox()
        self._export_scale.addItems(["1× (native)", "2× upscale", "4× upscale"])
        self._export_scale.currentIndexChanged.connect(
            lambda i: self._set("export_scale", [1, 2, 4][i])
        )
        scale_row.addWidget(scale_lbl)
        scale_row.addWidget(self._export_scale)
        self._layout.addLayout(scale_row)

    # ── Helpers ───────────────────────────────────────────────────────────

    def _set(self, attr: str, value):
        setattr(self.config, attr, value)
        self.settings_changed.emit()

    def _set_fx(self, attr: str, value):
        setattr(self.config.fx, attr, value)
        self.settings_changed.emit()

    def _clear_custom_palette(self):
        self.config.custom_palette = []
        self._custom_palette_lbl.setText("Using: auto-quantize")
        self.settings_changed.emit()

    def set_custom_palette(self, colors: list):
        """Called by MainWindow when palette editor sends colors to pipeline."""
        self.config.custom_palette = list(colors)
        n = len(colors)
        self._custom_palette_lbl.setText(f"Using: custom ({n} colors)")
        self._palette_swatch.set_palette(colors)
        self.settings_changed.emit()

    def update_palette_swatch(self, palette_colors: list):
        if not self.config.custom_palette:   # don't overwrite custom palette display
            self._palette_swatch.set_palette(palette_colors)


class PaletteSwatchWidget(QWidget):
    """Displays the current palette as a row of color swatches."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors = []
        self.setFixedHeight(28)
        self.setToolTip("Current palette — colors extracted from your image")

    def set_palette(self, colors: list):
        self._colors = colors[:64]
        self.update()

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter, QBrush, QPen
        if not self._colors:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)

        n = len(self._colors)
        w = self.width()
        h = self.height() - 4
        swatch_w = max(1, w // n)

        for i, (r, g, b) in enumerate(self._colors):
            painter.fillRect(i * swatch_w, 2, swatch_w, h, QColor(r, g, b))

        # 1px black frame
        painter.setPen(QPen(QColor(LINE), 1))
        painter.drawRect(0, 2, w - 1, h)
        painter.end()
