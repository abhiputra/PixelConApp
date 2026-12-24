"""
ui/style.py
-----------
PixelForge UI themes. Two looks share one set of tokens:

  "mac"    — System 1 Classic Macintosh (1984)
             1-bit black ink on white paper, 50% dither desktop, striped
             title bars, inverted selection, rounded buttons, hard 1px
             drop shadows.

  "arcade" — 8-bit arcade cabinet
             Black CRT with scanlines, maze-blue double borders, yellow
             marquee titles, chunky bevelled buttons (red INSERT-COIN
             import, green export, magenta tools), segmented green
             power-bar sliders/progress, pellet-dotted dividers.

The theme is picked once at startup (QSettings key "ui/theme", or the
PIXELFORGE_THEME environment variable, which wins) and every module reads
the tokens below. Switching from the VIEW → THEME menu saves the choice
and takes effect on the next launch.

The pixel-art bits (patterns, arrows, checkboxes) live as tiny PNGs in
assets/ui/<theme>/ — QSS can't draw patterns on its own.
"""

import os

THEMES = {"mac": "Classic Mac (1984)", "arcade": "8-bit Arcade"}
DEFAULT_THEME = "mac"
_SETTINGS = ("PixelForge", "PixelForge")   # matches main.py org/app names


def _pick_theme() -> str:
    env = os.environ.get("PIXELFORGE_THEME", "").strip().lower()
    if env in THEMES:
        return env
    try:
        from PySide6.QtCore import QSettings
        value = str(QSettings(*_SETTINGS).value("ui/theme", DEFAULT_THEME))
        if value in THEMES:
            return value
    except Exception:
        pass
    return DEFAULT_THEME


def save_theme(name: str) -> None:
    """Persist the theme for the next launch."""
    from PySide6.QtCore import QSettings
    QSettings(*_SETTINGS).setValue("ui/theme", name)


THEME = _pick_theme()
FONT = "JetBrains Mono"  # bundled; widths in the layout were measured for it

_ASSETS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "ui", THEME
).replace("\\", "/")


# ─── Theme tokens ─────────────────────────────────────────────────────────────
#   PAPER        panel / field background
#   INK          main text
#   MID          dim text, disabled
#   LINE         borders, dividers, frames
#   ACCENT       titles and headers
#   SEL_BG/FG    selection / active / "inverted" state
#   CHECKER_ALT  2nd color of the preview checkerboard (1st is PAPER)
#   ERR_BG/FG    error status bar
#   BW           standard border width (px)
#   RADIUS       small-button corner radius (px)
#   SHADOW       draw hard drop shadows on frames
#   SYNTAX       shader-editor highlighting: name -> (color, bold, italic)

if THEME == "arcade":
    PAPER, INK, MID = "#000000", "#f2f2f2", "#7b7bc8"
    LINE, ACCENT = "#3333ff", "#ffd400"
    SEL_BG, SEL_FG = "#ffd400", "#000000"
    CHECKER_ALT = "#0d0d24"
    ERR_BG, ERR_FG = "#e01010", "#ffffff"
    BW, RADIUS, SHADOW = 2, 0, False
    SYNTAX = {
        "param":       ("#ff4fd8", True,  False),
        "keyword":     ("#ffd400", True,  False),
        "builtin":     ("#00ffff", False, False),
        "string":      ("#ffb8ae", False, False),
        "docstring":   ("#b08a78", False, True),
        "number":      ("#ff8a00", False, False),
        "comment":     ("#6b6bb0", False, True),
        "funcdef":     ("#ffffff", True,  False),
        "helper":      ("#39ff14", False, False),
        "paramaccess": ("#ff8a00", False, False),
    }
else:
    PAPER, INK, MID = "#ffffff", "#000000", "#808080"
    LINE, ACCENT = "#000000", "#000000"
    SEL_BG, SEL_FG = "#000000", "#ffffff"
    CHECKER_ALT = "#e4e4e4"
    ERR_BG, ERR_FG = "#000000", "#ffffff"
    BW, RADIUS, SHADOW = 1, 6, True
    SYNTAX = {
        "param":       ("#000000", True,  True),
        "keyword":     ("#000000", True,  False),
        "builtin":     ("#1a4fa0", False, False),
        "string":      ("#7a3e00", False, False),
        "docstring":   ("#6b6b6b", False, True),
        "number":      ("#8a0050", False, False),
        "comment":     ("#808080", False, True),
        "funcdef":     ("#000000", True,  False),
        "helper":      ("#005f5f", False, False),
        "paramaccess": ("#8a0050", False, False),
    }


# ─── Inline-style helpers used by the widgets ─────────────────────────────────

def title_bar_css() -> str:
    """Inline style for a panel title bar."""
    if THEME == "arcade":
        return (
            f"background-color: {PAPER}; border: none;"
            f"border-bottom: {BW}px solid {LINE};"
        )
    return (
        f"background-color: {PAPER};"
        f"background-image: url({_ASSETS}/stripes.png);"
        f"border: none; border-bottom: 1px solid {LINE};"
    )


def title_bar_html(text: str) -> str:
    """Rich-text panel title."""
    if THEME == "arcade":
        return f'<span style="color:{ACCENT};">◆ {text} ◆</span>'
    return (
        f'<span style="background-color:{PAPER}; color:{INK};">'
        f"&nbsp;&nbsp;{text}&nbsp;&nbsp;</span>"
    )


def small_button_css() -> str:
    """Compact list-style buttons (quick presets)."""
    return (
        "QPushButton {"
        f"  background: {PAPER}; border: {BW}px solid {LINE}; color: {INK};"
        f"  font: 11px '{FONT}'; letter-spacing: 1px;"
        f"  padding: 4px; border-radius: {RADIUS}px; min-height: 0px; }}"
        f"QPushButton:hover {{ background: {SEL_BG}; color: {SEL_FG};"
        f"  border-color: {SEL_BG}; }}"
    )


def divider_css(margin: str = "0") -> str:
    if THEME == "arcade":
        # A row of Pac-Man pellets
        return (
            "background: transparent; border: none;"
            f"border-top: 2px dotted #ffb8ae; margin: {margin};"
        )
    return f"background: {LINE}; border: none; margin: {margin};"


DIVIDER_HEIGHT = 2 if THEME == "arcade" else 1


# ─── Classic Mac stylesheet ───────────────────────────────────────────────────

def _mac_stylesheet(a: str) -> str:
    desk = f"{a}/desktop.png"
    return f"""
QMainWindow, QDialog {{ background-color: {PAPER}; }}

QWidget#centralWidget {{
    background-color: {PAPER};
    background-image: url({desk});
}}

QWidget {{
    background-color: transparent;
    color: {INK};
    font-family: "{FONT}", "Courier New", monospace;
    font-size: 13px;
}}

QFrame#sidePanel, QFrame#controlPanel {{
    background-color: {PAPER};
    border: 1px solid {INK};
    border-right: 2px solid {INK};
    border-bottom: 2px solid {INK};
    border-radius: 0px;
}}

QFrame#previewContainer {{ background-color: {PAPER}; border: 1px solid {INK}; }}
QFrame#statusBar {{ background-color: {PAPER}; border-top: 1px solid {INK}; }}

QFrame#toolBar {{
    background: {PAPER};
    border: none;
    border-bottom: 1px solid {INK};
}}

QLabel#sectionHeader {{
    color: {INK}; font-size: 11px; font-weight: bold; letter-spacing: 2px;
    padding-bottom: 3px; padding-top: 6px;
    border-bottom: 1px solid {INK};
}}
QLabel#subHeader   {{ color: {INK}; font-size: 11px; letter-spacing: 1px; }}
QLabel#valueLabel  {{ color: {INK}; font-size: 13px; font-weight: bold; }}
QLabel#statusLabel {{ color: {INK}; font-size: 12px; }}
QLabel#dimLabel    {{ color: {MID}; font-size: 12px; }}
QLabel#paletteColorSwatch {{ border: 1px solid {INK}; border-radius: 0px; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QScrollBar:vertical {{
    background-color: {PAPER}; background-image: url({desk});
    width: 14px; border: 1px solid {INK}; margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {PAPER}; border: 1px solid {INK}; min-height: 20px;
}}
QScrollBar:horizontal {{
    background-color: {PAPER}; background-image: url({desk});
    height: 14px; border: 1px solid {INK};
}}
QScrollBar::handle:horizontal {{
    background: {PAPER}; border: 1px solid {INK}; min-width: 20px;
}}
QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {{
    width: 0; height: 0; background: none;
}}

QSlider::groove:horizontal {{
    height: 6px; background: {PAPER}; border: 1px solid {INK};
}}
QSlider::sub-page:horizontal {{
    background-color: {PAPER}; background-image: url({desk});
    border: 1px solid {INK};
}}
QSlider::handle:horizontal {{
    width: 10px; height: 14px; margin: -5px 0;
    background: {PAPER}; border: 1px solid {INK}; border-radius: 0px;
}}
QSlider::handle:horizontal:hover,
QSlider::handle:horizontal:pressed {{ background: {INK}; }}
QSlider::handle:horizontal:disabled {{ background: {PAPER}; border-color: {MID}; }}

QComboBox {{
    background: {PAPER};
    border: 1px solid {INK};
    border-right: 2px solid {INK};
    border-bottom: 2px solid {INK};
    border-radius: 0px;
    padding: 3px 8px;
    color: {INK};
    selection-background-color: {INK};
    selection-color: {PAPER};
    min-height: 22px;
}}
QComboBox:disabled {{ color: {MID}; border-color: {MID}; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: right center;
    border: none; border-left: 1px solid {INK}; width: 18px;
}}
QComboBox::down-arrow {{ image: url({a}/arrow_down.png); width: 7px; height: 4px; }}
QComboBox QAbstractItemView {{
    background: {PAPER}; color: {INK}; border: 1px solid {INK};
    selection-background-color: {INK}; selection-color: {PAPER};
    padding: 0px; outline: none;
}}

QPushButton {{
    background: {PAPER};
    border: 1px solid {INK};
    border-radius: 8px;
    color: {INK};
    padding: 4px 8px;
    font-family: "{FONT}", "Courier New", monospace;
    font-size: 12px;
    letter-spacing: 1px;
    min-height: 26px;
}}
QPushButton:hover {{ border-width: 2px; padding: 3px 7px; }}
QPushButton:pressed {{ background: {INK}; color: {PAPER}; }}
QPushButton:disabled {{ background: {PAPER}; border: 1px solid {MID}; color: {MID}; }}

/* Default-button ring for the two primary actions */
QPushButton#importBtn, QPushButton#exportBtn {{
    border: 3px solid {INK};
    border-radius: 12px;
    padding: 2px 10px;
    font-size: 13px;
    font-weight: bold;
    letter-spacing: 1px;
    min-height: 22px;
}}
QPushButton#importBtn:pressed, QPushButton#exportBtn:pressed {{
    background: {INK}; color: {PAPER};
}}

/* Bar buttons have fixed 28-30px heights — keep them compact */
QFrame#statusBar QPushButton, QFrame#toolBar QPushButton {{
    min-height: 0px; padding: 0px 12px;
}}
QPushButton#exportBtn:disabled {{ border-color: {MID}; color: {MID}; }}

QCheckBox {{ spacing: 8px; color: {INK}; font-size: 13px; }}
QCheckBox:disabled {{ color: {MID}; }}
QCheckBox::indicator {{
    width: 13px; height: 13px; border: none; image: url({a}/check_off.png);
}}
QCheckBox::indicator:checked {{ image: url({a}/check_on.png); }}

QSpinBox, QDoubleSpinBox {{
    background: {PAPER}; border: 1px solid {INK}; border-radius: 0px;
    padding: 2px 6px; color: {INK};
    selection-background-color: {INK}; selection-color: {PAPER};
    min-height: 22px;
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background: {PAPER}; border: none; border-left: 1px solid {INK}; width: 16px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ border-top: 1px solid {INK}; }}
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed,
QDoubleSpinBox::up-button:pressed, QDoubleSpinBox::down-button:pressed {{
    background: {INK};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url({a}/arrow_up.png); width: 7px; height: 4px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({a}/arrow_down.png); width: 7px; height: 4px;
}}

QGroupBox {{
    border: 1px solid {INK}; border-radius: 0px;
    margin-top: 12px; padding-top: 8px;
    color: {INK}; font-size: 11px; font-weight: bold; letter-spacing: 2px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 10px; padding: 0 5px; top: -2px; background: {PAPER};
}}

QTabWidget::pane {{ border: 1px solid {INK}; background: {PAPER}; top: -1px; }}
QTabBar::tab {{
    background: {PAPER}; border: 1px solid {INK};
    border-top-left-radius: 6px; border-top-right-radius: 6px;
    padding: 5px 12px; color: {MID}; font-size: 11px;
    letter-spacing: 1px; margin-right: 2px;
}}
QTabBar::tab:selected {{ color: {PAPER}; background: {INK}; font-weight: bold; }}
QTabBar::tab:hover:!selected {{ color: {INK}; }}

QStatusBar {{
    background: {PAPER}; border-top: 1px solid {INK}; color: {INK}; font-size: 12px;
}}
QStatusBar::item {{ border: none; }}

QProgressBar {{
    background: {PAPER}; border: 1px solid {INK}; border-radius: 0px;
    height: 10px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background-color: {PAPER}; background-image: url({desk}); }}

QMenuBar {{
    background: {PAPER}; border-bottom: 1px solid {INK}; color: {INK};
    font-size: 12px; font-weight: bold; padding: 1px 4px;
}}
QMenuBar::item {{ padding: 3px 10px; background: transparent; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {INK}; color: {PAPER}; }}

QMenu {{
    background: {PAPER};
    border: 1px solid {INK};
    border-right: 2px solid {INK};
    border-bottom: 2px solid {INK};
    padding: 2px 0px;
}}
QMenu::item {{ padding: 4px 24px 4px 14px; color: {INK}; }}
QMenu::item:selected {{ background: {INK}; color: {PAPER}; }}
QMenu::item:disabled {{ color: {MID}; }}
QMenu::separator {{
    height: 1px; background-color: {PAPER}; background-image: url({desk});
    margin: 3px 0px;
}}

QToolTip {{
    background: {PAPER}; border: 1px solid {INK}; color: {INK};
    padding: 4px 8px; font-size: 12px;
}}

QLineEdit, QTextEdit, QPlainTextEdit {{
    background: {PAPER}; border: 1px solid {INK}; border-radius: 0px;
    padding: 3px 6px; color: {INK};
    selection-background-color: {INK}; selection-color: {PAPER};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{ border-width: 2px; }}

QListWidget, QListView, QTreeView, QTableView {{
    background: {PAPER}; border: 1px solid {INK}; color: {INK};
    selection-background-color: {INK}; selection-color: {PAPER}; outline: none;
}}

QSplitter::handle {{ background-color: {PAPER}; background-image: url({desk}); }}
QSplitter::handle:horizontal {{ width: 4px; }}
QSplitter::handle:vertical {{ height: 4px; }}
QSplitter::handle:hover {{ background: {INK}; }}

QMessageBox {{ background: {PAPER}; }}
QMessageBox QLabel {{ color: {INK}; }}
"""


# ─── 8-bit Arcade stylesheet ──────────────────────────────────────────────────

def _arcade_stylesheet(a: str) -> str:
    YEL, CYAN, PELLET = ACCENT, "#00ffff", "#ffb8ae"
    # Bevelled button palettes: (face, light edge, dark edge, text)
    BLUE = ("#11117a", "#6f6fff", "#00003a", INK)
    RED  = ("#c80000", "#ff7070", "#500000", "#ffffff")
    GRN  = ("#16b816", "#8aff8a", "#004400", "#000000")
    PINK = ("#8a1a8a", "#ff7aff", "#330033", "#ffffff")

    def bevel(sel: str, face, light, dark, text, extra: str = "") -> str:
        return f"""
{sel} {{
    background: {face};
    border: 2px solid;
    border-color: {light} {dark} {dark} {light};
    color: {text};
    {extra}
}}
{sel.replace(',', ':hover,')}:hover {{ color: {YEL}; border-color: {YEL}; }}
{sel.replace(',', ':pressed,')}:pressed {{
    background: {YEL}; color: #000000;
    border-color: #7a6400 #fff3a0 #fff3a0 #7a6400;
}}"""

    return f"""
QMainWindow, QDialog {{ background-color: #000000; }}

QWidget#centralWidget {{
    background-color: #000000;
    background-image: url({a}/scanlines.png);
}}

QWidget {{
    background-color: transparent;
    color: {INK};
    font-family: "{FONT}", "Courier New", monospace;
    font-size: 13px;
}}

/* Maze walls: double blue border, square corners */
QFrame#sidePanel, QFrame#controlPanel {{
    background-color: {PAPER};
    border: 4px double {LINE};
    border-radius: 0px;
}}

QFrame#previewContainer {{ background-color: {PAPER}; border: 2px solid {LINE}; }}
QFrame#statusBar {{ background-color: {PAPER}; border-top: 2px solid {LINE}; }}
QFrame#toolBar {{
    background: {PAPER}; border: none; border-bottom: 2px solid {LINE};
}}

QLabel#sectionHeader {{
    color: {YEL}; font-size: 11px; font-weight: bold; letter-spacing: 2px;
    padding-bottom: 3px; padding-top: 6px;
    border-bottom: 2px dotted {PELLET};
}}
QLabel#subHeader   {{ color: {INK}; font-size: 11px; letter-spacing: 1px; }}
QLabel#valueLabel  {{ color: {CYAN}; font-size: 13px; font-weight: bold; }}
QLabel#statusLabel {{ color: {INK}; font-size: 12px; }}
QLabel#dimLabel    {{ color: {MID}; font-size: 12px; }}
QLabel#paletteColorSwatch {{ border: 2px solid {LINE}; border-radius: 0px; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QScrollBar:vertical {{
    background: #000000; width: 14px; border: 2px solid {LINE}; margin: 0;
}}
QScrollBar::handle:vertical {{ background: {LINE}; min-height: 20px; }}
QScrollBar::handle:vertical:hover {{ background: {YEL}; }}
QScrollBar:horizontal {{
    background: #000000; height: 14px; border: 2px solid {LINE};
}}
QScrollBar::handle:horizontal {{ background: {LINE}; min-width: 20px; }}
QScrollBar::handle:horizontal:hover {{ background: {YEL}; }}
QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {{
    width: 0; height: 0; background: none;
}}

/* Sliders = segmented power bars */
QSlider::groove:horizontal {{
    height: 8px; background: #000000; border: 2px solid {LINE};
}}
QSlider::sub-page:horizontal {{
    background-color: #000000;
    background-image: url({a}/segments.png);
    border: 2px solid {LINE};
}}
QSlider::handle:horizontal {{
    width: 10px; height: 16px; margin: -6px 0;
    background: {YEL}; border: 2px solid #000000; border-radius: 0px;
}}
QSlider::handle:horizontal:hover,
QSlider::handle:horizontal:pressed {{ background: #ffffff; }}
QSlider::handle:horizontal:disabled {{ background: {MID}; }}

QComboBox {{
    background: #000000;
    border: 2px solid {LINE};
    border-radius: 0px;
    padding: 3px 8px;
    color: {INK};
    selection-background-color: {SEL_BG};
    selection-color: {SEL_FG};
    min-height: 22px;
}}
QComboBox:hover, QComboBox:focus {{ border-color: {YEL}; }}
QComboBox:disabled {{ color: {MID}; border-color: #1a1a5a; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: right center;
    border: none; border-left: 2px solid {LINE}; width: 18px;
}}
QComboBox::down-arrow {{ image: url({a}/arrow_down.png); width: 7px; height: 4px; }}
QComboBox QAbstractItemView {{
    background: #000000; color: {INK}; border: 2px solid {LINE};
    selection-background-color: {SEL_BG}; selection-color: {SEL_FG};
    padding: 0px; outline: none;
}}

/* Chunky bevelled cabinet buttons */
QPushButton {{
    border-radius: 0px;
    padding: 4px 8px;
    font-family: "{FONT}", "Courier New", monospace;
    font-size: 12px;
    font-weight: bold;
    letter-spacing: 1px;
    min-height: 26px;
}}
{bevel("QPushButton", *BLUE)}
QPushButton:disabled {{
    background: #07071e; color: #34346a;
    border: 2px solid #1a1a4a;
}}

/* INSERT COIN red for import, GO green for export, Pinky for tools */
{bevel("QPushButton#importBtn", *RED, "font-size: 13px; min-height: 22px; padding: 2px 10px;")}
{bevel("QPushButton#exportBtn", *GRN, "font-size: 13px; min-height: 22px; padding: 2px 10px;")}
{bevel("QPushButton#dialogBtn", *PINK)}
QPushButton#importBtn:disabled, QPushButton#exportBtn:disabled,
QPushButton#dialogBtn:disabled {{
    background: #07071e; color: #34346a; border: 2px solid #1a1a4a;
}}

QFrame#statusBar QPushButton, QFrame#toolBar QPushButton {{
    min-height: 0px; padding: 0px 12px;
}}

QCheckBox {{ spacing: 8px; color: {INK}; font-size: 13px; }}
QCheckBox:hover {{ color: {YEL}; }}
QCheckBox:disabled {{ color: {MID}; }}
QCheckBox::indicator {{
    width: 13px; height: 13px; border: none; image: url({a}/check_off.png);
}}
QCheckBox::indicator:checked {{ image: url({a}/check_on.png); }}

QSpinBox, QDoubleSpinBox {{
    background: #000000; border: 2px solid {LINE}; border-radius: 0px;
    padding: 2px 6px; color: {CYAN};
    selection-background-color: {SEL_BG}; selection-color: {SEL_FG};
    min-height: 22px;
}}
QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {YEL}; }}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background: #11117a; border: none; border-left: 2px solid {LINE}; width: 16px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ border-top: 2px solid {LINE}; }}
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed,
QDoubleSpinBox::up-button:pressed, QDoubleSpinBox::down-button:pressed {{
    background: {YEL};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url({a}/arrow_up.png); width: 7px; height: 4px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({a}/arrow_down.png); width: 7px; height: 4px;
}}

QGroupBox {{
    border: 2px solid {LINE}; border-radius: 0px;
    margin-top: 12px; padding-top: 8px;
    color: {YEL}; font-size: 11px; font-weight: bold; letter-spacing: 2px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 10px; padding: 0 5px; top: -2px; background: #000000;
}}

QTabWidget::pane {{ border: 2px solid {LINE}; background: #000000; top: -2px; }}
QTabBar::tab {{
    background: #000000; border: 2px solid {LINE};
    padding: 5px 12px; color: {MID}; font-size: 11px; font-weight: bold;
    letter-spacing: 1px; margin-right: 2px;
}}
QTabBar::tab:selected {{ color: {SEL_FG}; background: {SEL_BG}; border-color: {SEL_BG}; }}
QTabBar::tab:hover:!selected {{ color: {YEL}; }}

QStatusBar {{
    background: #000000; border-top: 2px solid {LINE}; color: {INK}; font-size: 12px;
}}
QStatusBar::item {{ border: none; }}

/* Segmented health bar */
QProgressBar {{
    background: #000000; border: 2px solid {LINE}; border-radius: 0px;
    height: 12px; text-align: center; color: transparent; padding: 1px;
}}
QProgressBar::chunk {{ background: #39ff14; width: 6px; margin-right: 2px; }}

QMenuBar {{
    background: #000000; border-bottom: 2px solid {LINE}; color: {INK};
    font-size: 12px; font-weight: bold; padding: 1px 4px;
}}
QMenuBar::item {{ padding: 3px 10px; background: transparent; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{
    background: {SEL_BG}; color: {SEL_FG};
}}

QMenu {{ background: #000000; border: 2px solid {LINE}; padding: 2px 0px; }}
QMenu::item {{ padding: 4px 24px 4px 14px; color: {INK}; }}
QMenu::item:selected {{ background: {SEL_BG}; color: {SEL_FG}; }}
QMenu::item:disabled {{ color: {MID}; }}
QMenu::separator {{
    height: 2px; background: transparent;
    border-top: 2px dotted {PELLET}; margin: 4px 10px;
}}

QToolTip {{
    background: #000000; border: 2px solid {YEL}; color: {YEL};
    padding: 4px 8px; font-size: 12px;
}}

QLineEdit, QTextEdit, QPlainTextEdit {{
    background: #000000; border: 2px solid {LINE}; border-radius: 0px;
    padding: 3px 6px; color: {INK};
    selection-background-color: {SEL_BG}; selection-color: {SEL_FG};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{ border-color: {YEL}; }}

QListWidget, QListView, QTreeView, QTableView {{
    background: #000000; border: 2px solid {LINE}; color: {INK};
    selection-background-color: {SEL_BG}; selection-color: {SEL_FG}; outline: none;
}}

QSplitter::handle {{ background: {LINE}; }}
QSplitter::handle:horizontal {{ width: 4px; }}
QSplitter::handle:vertical {{ height: 4px; }}
QSplitter::handle:hover {{ background: {YEL}; }}

QMessageBox {{ background: #000000; }}
QMessageBox QLabel {{ color: {INK}; }}
"""


STYLESHEET = (_arcade_stylesheet if THEME == "arcade" else _mac_stylesheet)(_ASSETS)
