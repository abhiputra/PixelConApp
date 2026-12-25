"""
ui/panels/preview_panel.py
--------------------------
The central image preview canvas.

Shows original and processed images side by side (or toggle).
Handles image-to-widget scaling, pan/zoom, and the VN dialog overlay rendering.
"""

import math

from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy
from PySide6.QtCore import Qt, QSize, QRect, QRectF, QPoint, Signal
from PySide6.QtGui import (
    QPixmap, QImage, QPainter, QColor, QFont, QPen,
    QBrush, QLinearGradient, QMouseEvent, QWheelEvent
)
from PIL import Image
import numpy as np

from ui.style import (
    INK, PAPER, MID, LINE, SEL_BG, SEL_FG, CHECKER_ALT, BW, SHADOW, title_bar_css,
)


def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    """Convert PIL Image → QPixmap for Qt display."""
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg)


class ImageCanvas(QWidget):
    """
    A single image display canvas with fit-to-view, pan, and zoom.

    The image is always letterboxed (aspect ratio preserved) within the
    widget area. Mouse wheel zooms, drag pans.

    Pixel art is drawn at a size where every block gets the same whole number
    of screen pixels. Otherwise some blocks look wider than others, and the
    picture seems messy although the file is fine.
    """
    # In a small view the next whole size down can be half as big. Below this
    # share of the available size, fill the view and soften the block edges.
    MIN_FILL = 0.75

    clicked = Signal(QPoint)

    def __init__(self, label_text: str = "", parent=None):
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._block = 0                         # block size in image pixels, 0 = photo
        self._shrunk: QPixmap | None = None     # smooth copy, when nearest would look uneven
        self._label_text = label_text
        self._zoom = 1.0
        self._offset = QPoint(0, 0)
        self._last_mouse = None
        self._dragging = False

        self.setMinimumSize(200, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def set_image(self, pixmap: QPixmap, block: int = 0):
        """block: size of one pixel-art block in this image, 0 if it has none."""
        if self._pixmap is None or self._pixmap.size() != pixmap.size():
            self._zoom = 1.0
            self._offset = QPoint(0, 0)
        self._pixmap = pixmap
        self._block = block
        self._shrunk = None
        self.update()

    def set_image_from_pil(self, img: Image.Image, block: int = 0):
        self.set_image(pil_to_qpixmap(img), block)

    def screen_scale(self) -> float:
        """Physical screen pixels per image pixel."""
        ratio = self.devicePixelRatioF()
        fit = min(
            self.width() / self._pixmap.width(), self.height() / self._pixmap.height()
        ) * self._zoom * ratio
        if self._block:
            wanted = fit * self._block
            whole = int(wanted + 1e-6)
            if whole >= self.MIN_FILL * wanted:
                return whole / self._block
        return fit

    def clear(self):
        self._pixmap = None
        self.update()

    # ── Qt overrides ─────────────────────────────────────────────────────

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)

        w, h = self.width(), self.height()

        # Background grid (checker pattern like photoshop)
        self._draw_background(painter, w, h)

        if self._pixmap and not self._pixmap.isNull():
            src_w = self._pixmap.width()
            src_h = self._pixmap.height()

            # All sizes here are physical pixels; Qt draws in logical ones,
            # which differ when Windows display scaling is on.
            ratio = self.devicePixelRatioF()
            scale = self.screen_scale()
            draw_w, draw_h = max(1, round(src_w * scale)), max(1, round(src_h * scale))
            x = round((w * ratio - draw_w) / 2 + self._offset.x() * ratio)
            y = round((h * ratio - draw_h) / 2 + self._offset.y() * ratio)

            picture = self._pixmap
            uneven = self._block and abs(scale * self._block % 1 - 0.5) < 0.499
            if scale < 1 or uneven:
                # Dropping pixels would turn scanlines and grain into random
                # stripes, so average them. Whole blocks stay sharp.
                if self._shrunk is None or self._shrunk.size() != QSize(draw_w, draw_h):
                    if scale > 1:
                        picture = picture.scaled(self._pixmap.size() * math.ceil(scale))
                    self._shrunk = picture.scaled(
                        draw_w, draw_h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
                    )
                picture = self._shrunk
            painter.drawPixmap(
                QRectF(x / ratio, y / ratio, draw_w / ratio, draw_h / ratio),
                picture, QRectF(picture.rect()),
            )

            # Resolution info overlay
            painter.setFont(QFont("JetBrains Mono", 11))
            res_text = f"{src_w}×{src_h}px"
            fm = painter.fontMetrics()
            tag = QRect(0, h - fm.height() - 6, fm.horizontalAdvance(res_text) + 12, fm.height() + 6)
            painter.fillRect(tag, QColor(PAPER))
            painter.setPen(QColor(LINE))
            painter.drawRect(tag.adjusted(0, 0, -1, -1))
            painter.setPen(QColor(INK))
            painter.drawText(6, h - 8, res_text)
        else:
            # Empty state
            self._draw_empty_state(painter, w, h)

        # Label (top-left corner tag)
        if self._label_text:
            label_font = QFont("JetBrains Mono", 11, QFont.Bold)
            painter.setFont(label_font)
            # Measure actual rendered width instead of assuming a fixed
            # per-character pixel width — that assumption breaks silently
            # any time the font, size, or weight changes, since different
            # fonts (and JetBrains Mono vs the old font in particular) don't
            # share the same average glyph width.
            label_metrics = painter.fontMetrics()
            label_w = label_metrics.horizontalAdvance(self._label_text) + 14
            label_h = label_metrics.height() + 6
            # Inverted tag (selection colors of the active theme)
            painter.fillRect(QRect(0, 0, label_w, label_h), QColor(SEL_BG))
            painter.setPen(QColor(SEL_FG))
            painter.drawText(7, label_h - 6, self._label_text)

        # Window frame in the theme's line color; the Mac theme doubles the
        # right/bottom edge for its hard drop shadow.
        frame = QColor(LINE)
        t = BW
        rb = t * 2 if SHADOW else t
        painter.fillRect(0, 0, w, t, frame)
        painter.fillRect(0, 0, t, h, frame)
        painter.fillRect(w - rb, 0, rb, h, frame)
        painter.fillRect(0, h - rb, w, rb, frame)

        painter.end()

    def _draw_background(self, painter: QPainter, w: int, h: int):
        """Checker grid background — white / light gray, 1-bit friendly."""
        cell = 12
        light = QColor(PAPER)
        dark  = QColor(CHECKER_ALT)
        for cy in range(0, h, cell):
            for cx in range(0, w, cell):
                color = light if (cx // cell + cy // cell) % 2 == 0 else dark
                painter.fillRect(cx, cy, cell, cell, color)

    def _draw_empty_state(self, painter: QPainter, w: int, h: int):
        """Hint text when no image is loaded."""
        painter.setFont(QFont("JetBrains Mono", 12))
        painter.setPen(QColor(MID))
        hint = "[ NO IMAGE LOADED ]"
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(hint)
        painter.drawText((w - tw) // 2, h // 2, hint)

    def wheelEvent(self, event: QWheelEvent):
        delta = event.angleDelta().y()
        factor = 1.15 if delta > 0 else (1 / 1.15)
        self._zoom = max(0.1, min(20.0, self._zoom * factor))
        self.update()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._last_mouse = event.pos()
        self.clicked.emit(event.pos())

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._dragging = False
        self._last_mouse = None

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._dragging and self._last_mouse:
            delta = event.pos() - self._last_mouse
            self._offset += delta
            self._last_mouse = event.pos()
            self.update()


class PreviewPanel(QWidget):
    """
    The main preview area: shows original vs. processed in split view.
    Handles the VN dialog overlay rendering on top of the processed image.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._original_img: Image.Image | None = None
        self._processed_img: Image.Image | None = None
        self._block = 0
        self._vn_config: dict | None = None

        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Mode toggle bar
        toggle_bar = QWidget()
        toggle_bar.setFixedHeight(32)
        toggle_bar.setObjectName("previewTitleBar")
        toggle_bar.setAttribute(Qt.WA_StyledBackground, True)
        toggle_bar.setStyleSheet(
            f"QWidget#previewTitleBar {{ {title_bar_css()} border: {BW}px solid {LINE}; }}"
        )
        toggle_layout = QHBoxLayout(toggle_bar)
        toggle_layout.setContentsMargins(8, 0, 8, 0)
        toggle_layout.setSpacing(4)

        self._mode_labels = {}
        for mode in ["ORIGINAL", "RESULT", "SPLIT"]:
            btn = QLabel(mode)
            btn.setFixedHeight(22)
            btn.setAlignment(Qt.AlignCenter)
            btn.setFont(QFont("JetBrains Mono", 11, QFont.Bold))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumWidth(70)
            btn.setStyleSheet(self._mode_css(False))
            btn.mousePressEvent = lambda e, m=mode: self._set_mode(m)
            toggle_layout.addWidget(btn)
            self._mode_labels[mode] = btn

        toggle_layout.addStretch()

        # Zoom reset
        zoom_lbl = QLabel("[ 1:1 ]")
        zoom_lbl.setFixedHeight(22)
        zoom_lbl.setStyleSheet(
            f"color: {INK}; background: {PAPER}; border: {BW}px solid {LINE};"
            "font: 11px 'JetBrains Mono'; padding: 0 6px;"
        )
        zoom_lbl.setCursor(Qt.PointingHandCursor)
        zoom_lbl.mousePressEvent = lambda e: self._reset_zoom()
        toggle_layout.addWidget(zoom_lbl)

        layout.addWidget(toggle_bar)

        # Canvas area
        canvas_area = QWidget()
        canvas_layout = QHBoxLayout(canvas_area)
        canvas_layout.setContentsMargins(4, 4, 4, 4)
        canvas_layout.setSpacing(4)

        self._original_canvas = ImageCanvas("ORIGINAL")
        self._result_canvas   = ImageCanvas("RESULT")

        canvas_layout.addWidget(self._original_canvas)
        canvas_layout.addWidget(self._result_canvas)

        layout.addWidget(canvas_area, 1)

        self._set_mode("SPLIT")

    @staticmethod
    def _mode_css(selected: bool) -> str:
        # White knockout boxes on the striped bar; selected one is inverted.
        fg, bg = (SEL_FG, SEL_BG) if selected else (INK, PAPER)
        border = SEL_BG if selected else LINE
        return (
            f"color: {fg}; background: {bg}; border: {BW}px solid {border};"
            "padding: 0 10px; letter-spacing: 2px;"
        )

    def _set_mode(self, mode: str):
        self._current_mode = mode

        # Update label styles
        for m, lbl in self._mode_labels.items():
            lbl.setStyleSheet(self._mode_css(m == mode))

        self._original_canvas.setVisible(mode in ("ORIGINAL", "SPLIT"))
        self._result_canvas.setVisible(mode in ("RESULT", "SPLIT"))

    def _reset_zoom(self):
        self._original_canvas._zoom = 1.0
        self._original_canvas._offset = QPoint(0, 0)
        self._result_canvas._zoom = 1.0
        self._result_canvas._offset = QPoint(0, 0)
        self._original_canvas.update()
        self._result_canvas.update()

    def set_original(self, img: Image.Image):
        self._original_img = img
        self._original_canvas.set_image_from_pil(img)

    def set_result(self, img: Image.Image, block: "int | None" = None):
        """block: size of one pixel-art block in `img`; None = same as before."""
        self._processed_img = img
        if block is not None:
            self._block = block
        display_img = self._composite_vn_dialog(img) if self._vn_config else img
        self._result_canvas.set_image_from_pil(display_img, self._block)

    def set_vn_config(self, config: dict | None):
        """Update VN dialog overlay config and redraw result."""
        self._vn_config = config
        if self._processed_img:
            self.set_result(self._processed_img)

    def clear_result(self):
        self._processed_img = None
        self._result_canvas.clear()

    def get_result_image(self) -> Image.Image | None:
        """Return the processed image (with VN dialog if active)."""
        if self._processed_img is None:
            return None
        return self._composite_vn_dialog(self._processed_img) \
            if self._vn_config else self._processed_img

    def _composite_vn_dialog(self, img: Image.Image) -> Image.Image:
        """
        Composite the VN dialog box onto the image for display / export.
        Draws a semi-transparent dialog box with text at the bottom.
        """
        from core.vn_dialog import render_vn_dialog
        return render_vn_dialog(img, self._vn_config)
