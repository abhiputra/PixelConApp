"""
ui/palette_editor.py
---------------------
PixelForge Visual Palette Editor

A proper color palette workstation:
  - Scrollable grid of draggable color swatches
  - Click to select, double-click to edit via QColorDialog
  - Right-click context menu: delete, copy hex, duplicate
  - Add colors via color picker or hex input
  - Sort by hue / brightness / saturation
  - Import GPL / HEX / ASE palette files
  - Export GPL / HEX / ASE palette files
  - "Extract from image" — auto-quantize current image → palette
  - "Send to pipeline" — set this palette as active pipeline preset

The swatch grid uses a custom QWidget with manual hit testing —
no QListWidget or QGridLayout because we want pixel-perfect control
over the swatch rendering (size, gap, border behavior).
"""

from __future__ import annotations

import os
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QWidget, QLabel,
    QPushButton, QScrollArea, QFrame, QSizePolicy, QColorDialog,
    QFileDialog, QMenu, QLineEdit, QComboBox,
    QMessageBox, QSpinBox, QInputDialog,
)
from PySide6.QtCore import Qt, Signal, QPoint, QRect, QSize, QMimeData
from PySide6.QtGui import (
    QColor, QPainter, QBrush, QPen, QFont, QMouseEvent,
    QContextMenuEvent, QDrag, QPixmap,
)

from PIL import Image
from core.palette_io import (
    load_palette_file, save_palette_file,
    sort_palette, deduplicate_palette,
)
from core.palette import quantize_palette
from ui.style import INK, PAPER, LINE, ACCENT, BW, DIVIDER_HEIGHT, divider_css


# ─── Swatch grid ─────────────────────────────────────────────────────────────

SWATCH_SIZE   = 48   # px per swatch
SWATCH_GAP    = 4    # px gap between swatches
SWATCH_RADIUS = 3    # border-radius
SWATCHES_PER_ROW = 8


class PaletteGrid(QWidget):
    """
    Custom swatch grid widget.
    Handles selection, editing, drag-reorder, and right-click context menus.
    """
    selection_changed = Signal(int, tuple)   # (index, (R,G,B))
    palette_changed   = Signal(list)         # full palette after any edit

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors:   list[tuple] = []
        self._selected: int         = -1
        self._hover:    int         = -1
        self._drag_start: QPoint | None = None
        self._drag_idx:   int           = -1

        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

    # ── Data ─────────────────────────────────────────────────────────────

    def set_palette(self, colors: list[tuple]):
        self._colors = list(colors)
        self._selected = min(self._selected, len(colors) - 1)
        self._update_size()
        self.update()

    def palette(self) -> list[tuple]:
        return list(self._colors)

    def add_color(self, color: tuple):
        self._colors.append(color)
        self._update_size()
        self.palette_changed.emit(self._colors)
        self.update()

    def remove_color(self, idx: int):
        if 0 <= idx < len(self._colors):
            self._colors.pop(idx)
            self._selected = max(-1, min(self._selected, len(self._colors) - 1))
            self._update_size()
            self.palette_changed.emit(self._colors)
            self.update()

    def replace_color(self, idx: int, color: tuple):
        if 0 <= idx < len(self._colors):
            self._colors[idx] = color
            self.palette_changed.emit(self._colors)
            self.update()

    # ── Layout ───────────────────────────────────────────────────────────

    def _update_size(self):
        n = len(self._colors)
        rows = max(1, (n + SWATCHES_PER_ROW - 1) // SWATCHES_PER_ROW)
        h = rows * (SWATCH_SIZE + SWATCH_GAP) + SWATCH_GAP + 10
        self.setMinimumHeight(h)

    def _swatch_rect(self, idx: int) -> QRect:
        row = idx // SWATCHES_PER_ROW
        col = idx  % SWATCHES_PER_ROW
        x = SWATCH_GAP + col * (SWATCH_SIZE + SWATCH_GAP)
        y = SWATCH_GAP + row * (SWATCH_SIZE + SWATCH_GAP)
        return QRect(x, y, SWATCH_SIZE, SWATCH_SIZE)

    def _idx_at(self, pos: QPoint) -> int:
        for i in range(len(self._colors)):
            if self._swatch_rect(i).contains(pos):
                return i
        return -1

    # ── Paint ─────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        for i, (r, g, b) in enumerate(self._colors):
            rect  = self._swatch_rect(i)
            color = QColor(r, g, b)

            # Fill
            painter.setBrush(QBrush(color))

            # Border style based on state
            if i == self._selected:
                painter.setPen(QPen(QColor(ACCENT), 3))
            elif i == self._hover:
                painter.setPen(QPen(QColor(INK), 2))
            else:
                painter.setPen(QPen(QColor(LINE), 1))

            painter.drawRoundedRect(rect, SWATCH_RADIUS, SWATCH_RADIUS)

            # Hex label on hover or selection
            if i == self._selected or i == self._hover:
                hex_str = f"#{r:02X}{g:02X}{b:02X}"
                brightness = 0.2126 * r + 0.7152 * g + 0.0722 * b
                painter.setPen(QColor(0, 0, 0) if brightness > 128 else QColor(255, 255, 255))
                painter.setFont(QFont("JetBrains Mono", 8))
                painter.drawText(rect, Qt.AlignCenter, hex_str)

            # Index number (small, top-left)
            brightness_i = 0.2126 * r + 0.7152 * g + 0.0722 * b
            painter.setPen(QColor(0, 0, 0, 110) if brightness_i > 128 else QColor(255, 255, 255, 110))
            painter.setFont(QFont("JetBrains Mono", 7))
            painter.drawText(rect.adjusted(2, 1, 0, 0), Qt.AlignTop | Qt.AlignLeft, str(i))

        # "+" add slot
        n = len(self._colors)
        add_rect = self._swatch_rect(n)
        painter.setPen(QPen(QColor(LINE), 1, Qt.DotLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(add_rect, SWATCH_RADIUS, SWATCH_RADIUS)
        painter.setPen(QColor(INK))
        painter.setFont(QFont("JetBrains Mono", 20))
        painter.drawText(add_rect, Qt.AlignCenter, "+")

        painter.end()

    # ── Mouse events ──────────────────────────────────────────────────────

    def mousePressEvent(self, event: QMouseEvent):
        idx = self._idx_at(event.pos())

        if idx == -1 and event.button() == Qt.LeftButton:
            # Click on "+" to add
            n = len(self._colors)
            if self._swatch_rect(n).contains(event.pos()):
                self._pick_new_color()
            return

        if event.button() == Qt.LeftButton:
            self._selected = idx
            self._drag_start = event.pos()
            self._drag_idx = idx
            if idx >= 0:
                c = self._colors[idx]
                self.selection_changed.emit(idx, c)
            self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        idx = self._idx_at(event.pos())
        if idx >= 0:
            self._edit_color(idx)

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._drag_start = None
        self._drag_idx = -1

    def mouseMoveEvent(self, event: QMouseEvent):
        old_hover = self._hover
        self._hover = self._idx_at(event.pos())
        if self._hover != old_hover:
            self.update()

        # Drag reorder
        if (self._drag_start is not None
                and self._drag_idx >= 0
                and (event.pos() - self._drag_start).manhattanLength() > 8):
            drop_idx = self._idx_at(event.pos())
            if drop_idx >= 0 and drop_idx != self._drag_idx:
                # Swap
                self._colors[self._drag_idx], self._colors[drop_idx] = \
                    self._colors[drop_idx], self._colors[self._drag_idx]
                self._drag_idx = drop_idx
                self._selected = drop_idx
                self.palette_changed.emit(self._colors)
                self.update()

    def contextMenuEvent(self, event: QContextMenuEvent):
        idx = self._idx_at(event.pos())
        if idx < 0:
            return

        menu = QMenu(self)
        menu.setStyleSheet(self.parentWidget().styleSheet() if self.parentWidget() else "")

        edit_act   = menu.addAction("Edit Color…")
        dup_act    = menu.addAction("Duplicate")
        menu.addSeparator()
        copy_act   = menu.addAction(f"Copy  {('#%02X%02X%02X' % self._colors[idx])}")
        menu.addSeparator()
        del_act    = menu.addAction("Delete")

        action = menu.exec(event.globalPos())

        if action == edit_act:
            self._edit_color(idx)
        elif action == dup_act:
            self.add_color(self._colors[idx])
        elif action == copy_act:
            from PySide6.QtWidgets import QApplication
            r, g, b = self._colors[idx]
            QApplication.clipboard().setText(f"#{r:02X}{g:02X}{b:02X}")
        elif action == del_act:
            self.remove_color(idx)

    # ── Edit helpers ──────────────────────────────────────────────────────

    def _edit_color(self, idx: int):
        r, g, b = self._colors[idx]
        chosen = QColorDialog.getColor(QColor(r, g, b), self, "Edit Color")
        if chosen.isValid():
            self.replace_color(idx, (chosen.red(), chosen.green(), chosen.blue()))
            self.selection_changed.emit(idx, self._colors[idx])

    def _pick_new_color(self):
        chosen = QColorDialog.getColor(QColor(128, 128, 200), self, "Add Color")
        if chosen.isValid():
            self.add_color((chosen.red(), chosen.green(), chosen.blue()))


# ─── Palette editor dialog ───────────────────────────────────────────────────

class PaletteEditor(QDialog):
    """
    Full palette editor window.
    Emits `palette_applied` when the user clicks "Send to Pipeline".
    """
    palette_applied = Signal(list)   # list of (R, G, B)

    def __init__(self, initial_palette: list[tuple] | None = None,
                 base_image: Image.Image | None = None,
                 parent=None):
        super().__init__(parent)
        self._base_image = base_image

        self.setWindowTitle("PixelForge :: Palette Editor")
        self.setMinimumSize(760, 520)
        self.setModal(False)

        self._build_ui()

        palette = initial_palette or [
            (10, 8, 20), (60, 40, 90), (200, 150, 220),
            (240, 100, 140), (80, 160, 220), (255, 220, 100),
        ]
        self._grid.set_palette(palette)
        self._update_info_bar()

    # ── UI ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Toolbar ───────────────────────────────────────────────────────
        toolbar = QFrame()
        toolbar.setFixedHeight(44)
        toolbar.setObjectName("toolBar")  # styled in ui/style.py
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(10, 0, 10, 0)
        tb.setSpacing(6)

        title = QLabel("◈  PALETTE EDITOR")
        title.setStyleSheet(
            f"font: bold 12px 'JetBrains Mono'; color:{ACCENT}; letter-spacing:3px;"
        )
        tb.addWidget(title)
        tb.addStretch()

        for label, slot, obj_name in [
            ("IMPORT",        self._import_palette,  None),
            ("EXPORT",        self._export_palette,  None),
            ("FROM IMAGE",    self._extract_from_image, "dialogBtn"),
            ("SEND TO PIPELINE", self._apply_palette, "exportBtn"),
        ]:
            btn = QPushButton(label)
            if obj_name:
                btn.setObjectName(obj_name)
            btn.setFixedHeight(28)
            btn.clicked.connect(slot)
            tb.addWidget(btn)

        root.addWidget(toolbar)

        # ── Main area ─────────────────────────────────────────────────────
        content = QWidget()
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(8, 8, 8, 8)
        content_layout.setSpacing(8)

        # LEFT: swatch grid
        grid_frame = QFrame()
        grid_frame.setObjectName("sidePanel")
        grid_v = QVBoxLayout(grid_frame)
        grid_v.setContentsMargins(0, 0, 0, 0)

        grid_header = QLabel("  ◈  SWATCHES  — click: select  |  dbl-click: edit  |  drag: reorder  |  right-click: menu")
        grid_header.setFixedHeight(28)
        grid_header.setStyleSheet(
            f"font: 11px 'JetBrains Mono'; color:{INK};"
            f"background:{PAPER}; border:none; border-bottom:{BW}px solid {LINE};"
            "padding-left:6px;"
        )
        grid_v.addWidget(grid_header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        self._grid = PaletteGrid()
        self._grid.selection_changed.connect(self._on_swatch_selected)
        self._grid.palette_changed.connect(self._on_palette_changed)
        scroll.setWidget(self._grid)
        grid_v.addWidget(scroll)

        content_layout.addWidget(grid_frame, 1)

        # RIGHT: color detail + tools
        sidebar = QFrame()
        sidebar.setObjectName("sidePanel")
        sidebar.setFixedWidth(240)
        sidebar_v = QVBoxLayout(sidebar)
        sidebar_v.setContentsMargins(12, 12, 12, 12)
        sidebar_v.setSpacing(8)

        sidebar_v.addWidget(self._section("SELECTED COLOR"))

        # Color preview box
        self._color_preview = QLabel()
        self._color_preview.setFixedHeight(60)
        self._color_preview.setStyleSheet(
            f"background: {PAPER}; border: {BW}px solid {LINE}; border-radius:0px;"
        )
        sidebar_v.addWidget(self._color_preview)

        # Hex input
        hex_row = QHBoxLayout()
        hex_lbl = QLabel("HEX")
        hex_lbl.setObjectName("dimLabel")
        hex_lbl.setFixedWidth(36)
        self._hex_input = QLineEdit()
        self._hex_input.setPlaceholderText("#RRGGBB")
        self._hex_input.setMaxLength(7)
        self._hex_input.returnPressed.connect(self._on_hex_entered)
        hex_row.addWidget(hex_lbl)
        hex_row.addWidget(self._hex_input)
        sidebar_v.addLayout(hex_row)

        # RGB readout
        self._rgb_lbl = QLabel("R — G — B —")
        self._rgb_lbl.setObjectName("dimLabel")
        sidebar_v.addWidget(self._rgb_lbl)

        sidebar_v.addWidget(self._divider())

        # Color operations
        sidebar_v.addWidget(self._section("OPERATIONS"))

        add_btn = QPushButton("Add New Color")
        add_btn.clicked.connect(lambda: self._grid._pick_new_color())
        sidebar_v.addWidget(add_btn)

        del_btn = QPushButton("Delete Selected")
        del_btn.clicked.connect(self._delete_selected)
        sidebar_v.addWidget(del_btn)

        sidebar_v.addWidget(self._divider())
        sidebar_v.addWidget(self._section("SORT / CLEAN"))

        sort_row = QHBoxLayout()
        self._sort_combo = QComboBox()
        self._sort_combo.addItems(["hue", "brightness", "saturation", "red", "green", "blue"])
        sort_btn = QPushButton("Sort")
        sort_btn.setFixedWidth(50)
        sort_btn.clicked.connect(self._sort_palette)
        sort_row.addWidget(self._sort_combo)
        sort_row.addWidget(sort_btn)
        sidebar_v.addLayout(sort_row)

        dedup_row = QHBoxLayout()
        dedup_lbl = QLabel("Threshold")
        dedup_lbl.setObjectName("dimLabel")
        dedup_lbl.setFixedWidth(70)
        self._dedup_threshold = QSpinBox()
        self._dedup_threshold.setRange(1, 50)
        self._dedup_threshold.setValue(10)
        dedup_btn = QPushButton("Dedupe")
        dedup_btn.setFixedWidth(60)
        dedup_btn.clicked.connect(self._deduplicate)
        dedup_row.addWidget(dedup_lbl)
        dedup_row.addWidget(self._dedup_threshold)
        dedup_row.addWidget(dedup_btn)
        sidebar_v.addLayout(dedup_row)

        sidebar_v.addWidget(self._divider())

        # Info bar
        self._info_lbl = QLabel("0 colors")
        self._info_lbl.setObjectName("dimLabel")
        sidebar_v.addWidget(self._info_lbl)

        sidebar_v.addStretch()

        content_layout.addWidget(sidebar)
        root.addWidget(content, 1)

        # ── Status bar ────────────────────────────────────────────────────
        self._status = QLabel("◈  Double-click a swatch to edit. Drag to reorder.")
        self._status.setFixedHeight(28)
        self._status.setStyleSheet(
            f"background:{PAPER}; color:{INK};"
            "font:12px 'JetBrains Mono'; padding:0 10px;"
            f"border:none; border-top:{BW}px solid {LINE};"
        )
        root.addWidget(self._status)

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

    # ── Signal handlers ───────────────────────────────────────────────────

    def _on_swatch_selected(self, idx: int, color: tuple):
        r, g, b = color
        hex_str = f"#{r:02X}{g:02X}{b:02X}"
        self._hex_input.setText(hex_str)
        self._rgb_lbl.setText(f"R {r}  G {g}  B {b}")
        self._color_preview.setStyleSheet(
            f"background: rgb({r},{g},{b});"
            f"border: {BW}px solid {LINE};"
            f"border-radius: 0px;"
        )
        self._status.setText(f"◈  Selected [{idx}]  {hex_str}  RGB({r}, {g}, {b})")

    def _on_palette_changed(self, palette: list):
        self._update_info_bar()

    def _on_hex_entered(self):
        text = self._hex_input.text().strip().lstrip("#")
        if len(text) == 6:
            try:
                r = int(text[0:2], 16)
                g = int(text[2:4], 16)
                b = int(text[4:6], 16)
                idx = self._grid._selected
                if idx >= 0:
                    self._grid.replace_color(idx, (r, g, b))
                    self._on_swatch_selected(idx, (r, g, b))
            except ValueError:
                pass

    def _update_info_bar(self):
        n = len(self._grid.palette())
        self._info_lbl.setText(f"{n} color{'s' if n != 1 else ''}")

    def _delete_selected(self):
        idx = self._grid._selected
        if idx >= 0:
            self._grid.remove_color(idx)

    def _sort_palette(self):
        key = self._sort_combo.currentText()
        sorted_colors = sort_palette(self._grid.palette(), key=key)
        self._grid.set_palette(sorted_colors)
        self._grid.palette_changed.emit(sorted_colors)
        self._status.setText(f"◈  Sorted by {key}")

    def _deduplicate(self):
        threshold = self._dedup_threshold.value()
        old = self._grid.palette()
        new = deduplicate_palette(old, threshold=threshold)
        self._grid.set_palette(new)
        removed = len(old) - len(new)
        self._status.setText(
            f"◈  Deduplication done — removed {removed} near-duplicate color{'s' if removed!=1 else ''}"
        )

    # ── Import / Export ───────────────────────────────────────────────────

    def _import_palette(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Palette",
            os.path.expanduser("~"),
            "Palette Files (*.gpl *.hex *.txt *.ase);;All Files (*.*)"
        )
        if not path:
            return
        try:
            colors = load_palette_file(path)
            self._grid.set_palette(colors)
            self._update_info_bar()
            self._status.setText(
                f"◈  Imported {len(colors)} colors from {os.path.basename(path)}"
            )
        except Exception as e:
            QMessageBox.warning(self, "Import Error", str(e))

    def _export_palette(self):
        palette = self._grid.palette()
        if not palette:
            QMessageBox.warning(self, "Export", "Palette is empty.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Palette",
            os.path.join(os.path.expanduser("~"), "pixelforge_palette.gpl"),
            "GIMP Palette (*.gpl);;Hex List (*.hex);;Adobe Swatch (*.ase)"
        )
        if not path:
            return
        try:
            save_palette_file(palette, path, name="PixelForge Palette")
            self._status.setText(f"◈  Exported → {os.path.basename(path)}")
        except Exception as e:
            QMessageBox.warning(self, "Export Error", str(e))

    def _extract_from_image(self):
        if self._base_image is None:
            QMessageBox.information(self, "Extract from Image",
                "No processed image available. Run the pipeline first.")
            return

        n, ok = QInputDialog.getInt(
            self, "Extract Palette",
            "Number of colors to extract (2–64):",
            value=24, min=2, max=64
        )
        if not ok:
            return

        try:
            _, colors = quantize_palette(self._base_image, n_colors=n)
            self._grid.set_palette(colors)
            self._update_info_bar()
            self._status.setText(
                f"◈  Extracted {len(colors)} colors from image"
            )
        except Exception as e:
            QMessageBox.warning(self, "Extraction Error", str(e))

    def _apply_palette(self):
        palette = self._grid.palette()
        if not palette:
            QMessageBox.warning(self, "Apply", "Palette is empty.")
            return
        self.palette_applied.emit(palette)
        self._status.setText(
            f"◈  {len(palette)} colors sent to pipeline ✓"
        )

    # ── Public API ────────────────────────────────────────────────────────

    def set_palette(self, colors: list[tuple]):
        self._grid.set_palette(colors)
        self._update_info_bar()

    def get_palette(self) -> list[tuple]:
        return self._grid.palette()

    def set_base_image(self, img: Image.Image):
        self._base_image = img
