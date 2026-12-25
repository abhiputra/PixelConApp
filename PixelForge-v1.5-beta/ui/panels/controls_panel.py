"""
ui/panels/controls_panel.py
----------------------------
The right-side controls — all the knobs and switches for the pipeline.

Two pages, shown as tabs by MainWindow. STILL and ANIMATE use both:
  ControlsPanel itself     PIXEL: blocks, colors, dithering, output
  ControlsPanel.fx_page    FX: effects and shader

Each control directly updates the PipelineConfig.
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
from core.cells import SAMPLING_MODES
from core.dither import DITHER_MODES
from core.palette import PRESET_PALETTES
from core.pixelate import get_pixel_resolution
from ui.style import LINE, DIVIDER_HEIGHT, divider_css, small_button_css

# Blocks on the longest side that AUTO aims for: enough for a face to stay
# readable, few enough to still see that it is pixel art.
AUTO_BLOCKS = 200

ALGORITHMS = {"K-Means": "kmeans", "Median Cut": "median_cut", "Octree": "octree"}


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
        self._slider.setMinimum(round(min_val * self._scale))
        self._slider.setMaximum(round(max_val * self._scale))
        self._slider.setValue(round(default * self._scale))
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
        self._slider.setValue(round(v * self._scale))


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
    export_grid         = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = PipelineConfig()
        self._source_size: "tuple[int, int] | None" = None
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._new_page())
        self._build_pixelation_section()
        self._layout.addWidget(Divider())
        self._build_adjust_section()
        self._layout.addWidget(Divider())
        self._build_palette_section()
        self._layout.addWidget(Divider())
        self._build_dither_section()
        self._layout.addWidget(Divider())
        self._build_export_section()
        self._layout.addStretch()

        self.fx_page = self._new_page()
        self._build_fx_section()
        self._layout.addWidget(Divider())
        self._build_shader_section()
        self._layout.addStretch()

    def _new_page(self) -> QScrollArea:
        """An empty scrolling page. `self._layout` is where new controls go."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        inner_widget = QWidget()
        inner_widget.setObjectName("controlsInner")
        self._layout = QVBoxLayout(inner_widget)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(8)
        scroll.setWidget(inner_widget)
        return scroll

    def _combo_row(self, label: str, items: list, current: str, tooltip: str = "") -> QComboBox:
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setObjectName("dimLabel")
        lbl.setFixedWidth(136)
        combo = QComboBox()
        combo.addItems(items)
        combo.setCurrentText(current)
        combo.setToolTip(tooltip)
        row.addWidget(lbl)
        row.addWidget(combo)
        self._layout.addLayout(row)
        return combo

    # ── Pixelation ────────────────────────────────────────────────────────

    def _build_pixelation_section(self):
        self._layout.addWidget(SectionHeader("PIXELATION"))

        self._pixel_size = SliderRow("Block Size", 1, 32, self.config.pixel_size, 0)
        self._pixel_size.value_changed.connect(
            lambda v: self._set("pixel_size", int(v))
        )
        self._pixel_size.value_changed.connect(self._update_block_count)
        self._layout.addWidget(self._pixel_size)

        count_row = QHBoxLayout()
        self._block_count = QLabel("—")
        self._block_count.setObjectName("dimLabel")
        self._auto_btn = QPushButton("AUTO")
        self._auto_btn.setStyleSheet(small_button_css())
        self._auto_btn.setFixedWidth(72)
        self._auto_btn.setToolTip(f"Block Size for about {AUTO_BLOCKS} blocks on the longest side")
        self._auto_btn.setEnabled(False)
        self._auto_btn.clicked.connect(self._auto_block_size)
        count_row.addWidget(self._block_count, 1)
        count_row.addWidget(self._auto_btn)
        self._layout.addLayout(count_row)

        self._sampling = self._combo_row(
            "Sampling", list(SAMPLING_MODES), _key_of(SAMPLING_MODES, self.config.sampling),
            "How a block picks its color.\n"
            "Edge-Aware: blocks follow the shapes, outlines stay connected\n"
            "Crisp: the most common color inside the block, faster\n"
            "Average: mixes everything, soft and photo-like",
        )
        self._sampling.currentTextChanged.connect(
            lambda t: self._set("sampling", SAMPLING_MODES[t])
        )
        self._line_weight = SliderRow("Line Weight", 0, 3, self.config.line_weight, 0)
        self._line_weight.setToolTip("Thickens dark lines first, so thin ink survives big blocks")
        self._line_weight.value_changed.connect(lambda v: self._set("line_weight", int(v)))
        self._layout.addWidget(self._line_weight)

    def set_source_size(self, width: int, height: int):
        """Called by MainWindow for every imported picture."""
        self._source_size = (width, height)
        self._auto_btn.setEnabled(True)
        self._update_block_count()

    def _update_block_count(self, *_):
        if self._source_size:
            width, height = get_pixel_resolution(self._source_size, self.config.pixel_size)
            self._block_count.setText(f"= {width}×{height} blocks")

    def _auto_block_size(self):
        self._pixel_size.set_value(max(1, round(max(self._source_size) / AUTO_BLOCKS)))

    # ── Adjust ────────────────────────────────────────────────────────────

    def _build_adjust_section(self):
        self._layout.addWidget(SectionHeader("ADJUST"))
        self._adjust = {}
        for name, label, low, high, default, decimals in (
            ("brightness", "Brightness", -60, 60, 0, 0),
            ("contrast", "Contrast", 0.5, 1.8, 1, 2),
            ("saturation", "Saturation", 0, 2, 1, 2),
        ):
            row = SliderRow(label, low, high, default, decimals)
            row.setToolTip("Applied before the palette, so the result keeps palette colors only")
            row.value_changed.connect(lambda v, n=name: self._set_adjust(n, v))
            self._layout.addWidget(row)
            self._adjust[name] = row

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
        self._quant_method.addItems(list(ALGORITHMS))
        self._quant_method.setCurrentText(_key_of(ALGORITHMS, self.config.quantize_method))
        self._quant_method.currentTextChanged.connect(
            lambda t: self._set("quantize_method", ALGORITHMS[t])
        )
        method_row.addWidget(method_lbl)
        method_row.addWidget(self._quant_method)

        method_row.setContentsMargins(0, 0, 0, 0)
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
        preset_row.setContentsMargins(0, 0, 0, 0)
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

    # ── Dithering ─────────────────────────────────────────────────────────

    def _build_dither_section(self):
        self._layout.addWidget(SectionHeader("DITHERING"))

        self._dither_mode = self._combo_row(
            "Mode", list(DITHER_MODES), _key_of(DITHER_MODES, self.config.dither_mode),
            "Bayer: regular dots, the console look, steady in animations\n"
            "Blue Noise: like Bayer without the visible pattern\n"
            "Floyd–Steinberg: organic, best for photos",
        )
        self._dither_mode.currentTextChanged.connect(self._on_dither_mode_change)

        self._dither_intensity = SliderRow(
            "Intensity", 0, 1, self.config.dither_intensity, 2
        )
        self._dither_intensity.setToolTip(
            "Low: only where a color sits between two palette colors. High: everywhere."
        )
        self._dither_intensity.value_changed.connect(
            lambda v: self._set("dither_intensity", v)
        )
        self._layout.addWidget(self._dither_intensity)

        self._clean = QCheckBox("Clean Stray Blocks")
        self._clean.setChecked(self.config.clean_strays)
        self._clean.setToolTip(
            "Recolors single blocks that are only a blend of their neighbours.\n"
            "Not used by Floyd–Steinberg, whose dots are single blocks."
        )
        self._clean.toggled.connect(lambda on: self._set("clean_strays", on))
        self._layout.addWidget(self._clean)

    def _on_dither_mode_change(self, text: str):
        self.config.dither_mode = DITHER_MODES[text]
        self._dither_intensity.setEnabled(self.config.dither_mode != "none")
        self._clean.setEnabled(self.config.dither_mode != "floyd_steinberg")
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

        # New in v1.5
        self._fx_vhs = self._fx_row("VHS Tape", "vhs_enabled")
        self._vhs_intensity = SliderRow("  └ Intensity", 0.1, 1.0, fx.vhs_intensity, 1)
        self._vhs_intensity.value_changed.connect(lambda v: self._set_fx("vhs_intensity", v))
        self._layout.addWidget(self._vhs_intensity)

        self._fx_cycle = self._fx_row("Palette Cycle", "palette_cycle_enabled")
        self._fx_cycle.setToolTip("Swaps colors for others from the palette. Made for ANIMATE.")
        self._cycle_shift = SliderRow("  └ Steps", 1, 8, fx.palette_cycle_shift, 0)
        self._cycle_shift.value_changed.connect(
            lambda v: self._set_fx("palette_cycle_shift", int(v))
        )
        self._layout.addWidget(self._cycle_shift)

        self._fx_fade = self._fx_row("Dither Fade", "dither_fade_enabled")
        self._fade_amount = SliderRow("  └ Amount", 0.1, 0.9, fx.dither_fade_amount, 1)
        self._fade_amount.value_changed.connect(lambda v: self._set_fx("dither_fade_amount", v))
        self._layout.addWidget(self._fade_amount)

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

        grid_btn = QPushButton("SAVE 1:1 GRID (NO FX)")
        grid_btn.setToolTip(
            "One pixel per block, for Aseprite, a game engine or your own upscaling"
        )
        grid_btn.clicked.connect(self.export_grid.emit)
        self._layout.addWidget(grid_btn)

    # ── Helpers ───────────────────────────────────────────────────────────

    def _set(self, attr: str, value):
        setattr(self.config, attr, value)
        self.settings_changed.emit()

    def _set_adjust(self, attr: str, value):
        setattr(self.config.adjust, attr, value)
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


def _key_of(names: dict, value: str) -> str:
    return next(name for name, v in names.items() if v == value)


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

        for i, (r, g, b) in enumerate(self._colors):
            left, right = i * w // n, (i + 1) * w // n
            painter.fillRect(left, 2, right - left, h, QColor(r, g, b))

        # 1px black frame
        painter.setPen(QPen(QColor(LINE), 1))
        painter.drawRect(0, 2, w - 1, h)
        painter.end()
