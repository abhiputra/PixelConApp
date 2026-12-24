"""
ui/dialog_overlay.py
--------------------
The Visual Novel Dialog Editor — a QDialog popup where users configure
and preview the VN textbox that gets composited onto the final image.

Completely separate from the main processing pipeline. The dialog system
is its own rendering layer that sits on top of the finished pixel art,
like a subtitle track on a video file.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QTextEdit, QComboBox, QSlider, QPushButton, QFrame,
    QCheckBox, QColorDialog, QScrollArea, QWidget, QGroupBox,
    QSizePolicy, QSpinBox,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap, QFont, QPainter

from core.vn_dialog import DEFAULT_VN_CONFIG, render_vn_dialog
from ui.panels.preview_panel import pil_to_qpixmap
from ui.style import INK, PAPER, LINE, ACCENT, BW, DIVIDER_HEIGHT, divider_css
from PIL import Image


class ColorPickerButton(QPushButton):
    """A button that shows its color and opens a QColorDialog on click."""
    color_changed = Signal(tuple)  # (R, G, B)

    def __init__(self, color: tuple = (0, 200, 240), parent=None):
        super().__init__(parent)
        self._color = color
        self.setFixedSize(36, 24)
        self._update_style()
        self.clicked.connect(self._pick_color)

    def _update_style(self):
        r, g, b = self._color
        self.setStyleSheet(
            f"background: rgb({r},{g},{b}); border: {BW}px solid {LINE};"
            f"border-radius: 0px; min-height: 0px; padding: 0px;"
        )

    def _pick_color(self):
        initial = QColor(*self._color)
        chosen = QColorDialog.getColor(initial, self, "Pick Color")
        if chosen.isValid():
            self._color = (chosen.red(), chosen.green(), chosen.blue())
            self._update_style()
            self.color_changed.emit(self._color)

    def color(self) -> tuple:
        return self._color

    def set_color(self, color: tuple):
        self._color = color
        self._update_style()


class VNDialogEditor(QDialog):
    """
    Dialog editor popup window.

    The user configures the VN dialog box here.
    Changes are reflected live in the preview.
    When accepted, the config is returned to the main window.
    """

    config_updated = Signal(dict)  # emitted when config changes

    def __init__(self, base_image: Image.Image, parent=None):
        super().__init__(parent)
        self._base_image = base_image
        self._config = dict(DEFAULT_VN_CONFIG)
        self._enabled = False

        self.setWindowTitle("PixelForge :: VN Dialog Editor")
        self.setMinimumSize(820, 560)
        self.resize(980, 760)
        self.setModal(False)
        self.setStyleSheet(self.parentWidget().styleSheet() if self.parentWidget() else "")

        self._build_ui()
        self._refresh_preview()

    def _build_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(12)

        # ── Left: Controls ────────────────────────────────────────────────
        controls_container = QFrame()
        controls_container.setObjectName("sidePanel")
        controls_container.setFixedWidth(330)
        container_layout = QVBoxLayout(controls_container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)

        # Scrolls when the window is too low; the buttons stay below it
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        controls_layout = QVBoxLayout(inner)
        controls_layout.setContentsMargins(12, 12, 12, 12)
        controls_layout.setSpacing(8)

        # Enable toggle
        self._enable_chk = QCheckBox("◈  ENABLE VN DIALOG LAYER")
        self._enable_chk.setStyleSheet(
            f"font: bold 12px 'JetBrains Mono'; letter-spacing: 2px; color: {ACCENT};"
        )
        self._enable_chk.toggled.connect(self._on_enable_toggle)
        controls_layout.addWidget(self._enable_chk)

        controls_layout.addWidget(self._divider())

        # ── Text content ─────────────────────────────────────────────────
        controls_layout.addWidget(self._section("TEXT CONTENT"))

        name_row = QHBoxLayout()
        name_lbl = QLabel("Char. Name")
        name_lbl.setObjectName("dimLabel")
        name_lbl.setFixedWidth(90)
        self._name_edit = QLineEdit(self._config["name"])
        self._name_edit.setPlaceholderText("e.g. Misato")
        self._name_edit.textChanged.connect(
            lambda t: self._update("name", t)
        )
        name_row.addWidget(name_lbl)
        name_row.addWidget(self._name_edit)
        controls_layout.addLayout(name_row)

        controls_layout.addWidget(QLabel("Dialog Text:"))
        self._text_edit = QTextEdit()
        self._text_edit.setPlaceholderText(
            "Enter dialog text here...\n「Boku wa koko ni iru」"
        )
        self._text_edit.setFixedHeight(80)
        self._text_edit.setText(self._config["text"])
        self._text_edit.textChanged.connect(
            lambda: self._update("text", self._text_edit.toPlainText())
        )
        controls_layout.addWidget(self._text_edit)

        controls_layout.addWidget(self._divider())

        # ── Layout & Style ────────────────────────────────────────────────
        controls_layout.addWidget(self._section("LAYOUT & STYLE"))

        # Position
        pos_row = QHBoxLayout()
        pos_lbl = QLabel("Position")
        pos_lbl.setObjectName("dimLabel")
        pos_lbl.setFixedWidth(90)
        self._pos_combo = QComboBox()
        self._pos_combo.addItems(["bottom", "middle", "top"])
        self._pos_combo.currentTextChanged.connect(
            lambda t: self._update("position", t)
        )
        pos_row.addWidget(pos_lbl)
        pos_row.addWidget(self._pos_combo)
        controls_layout.addLayout(pos_row)

        # Border style
        border_row = QHBoxLayout()
        border_lbl = QLabel("Border")
        border_lbl.setObjectName("dimLabel")
        border_lbl.setFixedWidth(90)
        self._border_combo = QComboBox()
        self._border_combo.addItems(["pixel", "rounded", "none"])
        self._border_combo.currentTextChanged.connect(
            lambda t: self._update("border_style", t)
        )
        border_row.addWidget(border_lbl)
        border_row.addWidget(self._border_combo)
        controls_layout.addLayout(border_row)

        # Opacity slider
        opacity_row = QHBoxLayout()
        op_lbl = QLabel("Opacity")
        op_lbl.setObjectName("dimLabel")
        op_lbl.setFixedWidth(90)
        self._opacity_slider = QSlider(Qt.Horizontal)
        self._opacity_slider.setRange(20, 100)
        self._opacity_slider.setValue(int(self._config["opacity"] * 100))
        self._opacity_val = QLabel(f"{int(self._config['opacity'] * 100)}%")
        self._opacity_val.setObjectName("valueLabel")
        self._opacity_val.setFixedWidth(36)
        self._opacity_slider.valueChanged.connect(self._on_opacity_change)
        opacity_row.addWidget(op_lbl)
        opacity_row.addWidget(self._opacity_slider)
        opacity_row.addWidget(self._opacity_val)
        controls_layout.addLayout(opacity_row)

        # Font size
        font_row = QHBoxLayout()
        font_lbl = QLabel("Font Size")
        font_lbl.setObjectName("dimLabel")
        font_lbl.setFixedWidth(90)
        self._font_size = QSpinBox()
        self._font_size.setRange(8, 28)
        self._font_size.setValue(self._config["font_size"])
        self._font_size.valueChanged.connect(
            lambda v: self._update("font_size", v)
        )
        font_row.addWidget(font_lbl)
        font_row.addWidget(self._font_size)
        font_row.addStretch()
        controls_layout.addLayout(font_row)

        controls_layout.addWidget(self._divider())

        # ── Animation ─────────────────────────────────────────────────────
        controls_layout.addWidget(self._section("ANIMATION"))

        self._arrow_chk = QCheckBox("Show ▼  (blinks in ANIMATE)")
        self._arrow_chk.toggled.connect(lambda on: self._update("arrow", on))
        controls_layout.addWidget(self._arrow_chk)

        self._typing_chk = QCheckBox("Typewriter text  (ANIMATE)")
        self._typing_chk.toggled.connect(self._on_typing_toggle)
        controls_layout.addWidget(self._typing_chk)

        speed_row = QHBoxLayout()
        speed_lbl = QLabel("Letters/sec")
        speed_lbl.setObjectName("dimLabel")
        speed_lbl.setFixedWidth(90)
        self._typing_speed = QSpinBox()
        self._typing_speed.setRange(5, 60)
        self._typing_speed.setValue(self._config["typing_speed"])
        self._typing_speed.setEnabled(False)
        self._typing_speed.valueChanged.connect(
            lambda v: self._update("typing_speed", v)
        )
        speed_row.addWidget(speed_lbl)
        speed_row.addWidget(self._typing_speed)
        speed_row.addStretch()
        controls_layout.addLayout(speed_row)

        controls_layout.addWidget(self._divider())

        # ── Colors ───────────────────────────────────────────────────────
        controls_layout.addWidget(self._section("COLORS"))

        for label, key, default in [
            ("Box Fill",   "box_color",    (8, 8, 22)),
            ("Border",     "border_color", (0, 180, 220)),
            ("Text",       "text_color",   (220, 220, 240)),
            ("Name",       "name_color",   (0, 229, 255)),
        ]:
            row = QHBoxLayout()
            lbl = QLabel(label)
            lbl.setObjectName("dimLabel")
            lbl.setFixedWidth(90)
            btn = ColorPickerButton(default)
            btn.color_changed.connect(
                lambda color, k=key: self._update(k, color)
            )
            row.addWidget(lbl)
            row.addWidget(btn)
            row.addStretch()
            controls_layout.addLayout(row)

        controls_layout.addStretch()
        scroll.setWidget(inner)
        container_layout.addWidget(scroll, 1)

        # Accept/Cancel
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(12, 8, 12, 12)
        apply_btn = QPushButton("APPLY TO EXPORT")
        apply_btn.setObjectName("exportBtn")
        apply_btn.clicked.connect(self.accept)
        close_btn = QPushButton("CLOSE")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)
        btn_row.addWidget(apply_btn)
        container_layout.addLayout(btn_row)

        # ── Right: Preview ────────────────────────────────────────────────
        preview_container = QFrame()
        preview_container.setObjectName("previewContainer")
        preview_layout = QVBoxLayout(preview_container)
        preview_layout.setContentsMargins(4, 4, 4, 4)

        preview_header = QLabel("◈  LIVE PREVIEW")
        preview_header.setObjectName("sectionHeader")
        preview_layout.addWidget(preview_header)

        self._preview_label = QLabel()
        self._preview_label.setAlignment(Qt.AlignCenter)
        self._preview_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._preview_label.setStyleSheet(f"background: {PAPER}; border: {BW}px solid {LINE};")
        preview_layout.addWidget(self._preview_label)

        main_layout.addWidget(controls_container)
        main_layout.addWidget(preview_container, 1)

    # ── Helpers ───────────────────────────────────────────────────────────

    def _section(self, text: str) -> QLabel:
        lbl = QLabel(f"◈  {text}")
        lbl.setObjectName("sectionHeader")
        return lbl

    def _divider(self) -> QFrame:
        f = QFrame()
        f.setFrameShape(QFrame.HLine)
        f.setFixedHeight(DIVIDER_HEIGHT)
        f.setStyleSheet(divider_css())
        return f

    def _on_enable_toggle(self, checked: bool):
        self._enabled = checked
        self._refresh_preview()

    def _on_typing_toggle(self, checked: bool):
        self._typing_speed.setEnabled(checked)
        self._update("typewriter", checked)

    def _on_opacity_change(self, val: int):
        self._opacity_val.setText(f"{val}%")
        self._update("opacity", val / 100.0)

    def _update(self, key: str, value):
        self._config[key] = value
        self._refresh_preview()

    def _refresh_preview(self):
        if self._base_image is None:
            return

        try:
            if self._enabled:
                preview_img = render_vn_dialog(self._base_image, self._config)
            else:
                preview_img = self._base_image.copy()

            # Scale to fit the preview label
            lbl_w = max(200, self._preview_label.width())
            lbl_h = max(200, self._preview_label.height())

            px = pil_to_qpixmap(preview_img)
            scaled = px.scaled(
                lbl_w, lbl_h,
                Qt.KeepAspectRatio,
                Qt.FastTransformation,
            )
            self._preview_label.setPixmap(scaled)
        except Exception as e:
            self._preview_label.setText(f"Preview error: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_preview()

    # ── Public API ────────────────────────────────────────────────────────

    def get_config(self) -> dict | None:
        """Return the current VN config if enabled, else None."""
        return dict(self._config) if self._enabled else None

    def set_base_image(self, img: Image.Image):
        self._base_image = img
        self._refresh_preview()
