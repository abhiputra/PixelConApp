"""
nama app sebenernya kurtaw, tapi yaudahlahya..? gwe bikin Inanimate engine
dulu buar sementara
=======================================================
fungsi? gaada, cuma buat latihan aja, biar bisa bikin GUI pake PySide6
sama buat bahan research image pipelie processor/animating engine
lokasi? yho crack
manfaat? im gonna touch yhu
"""

import sys
import os

# Ensure the project root is in Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QFont, QFontDatabase
from ui.main_window import MainWindow

# Bundled fonts (assets/fonts/), loaded at runtime so the retro-mono look
# is consistent across machines without requiring the user to install
# anything system-wide. Both weights are loaded under the SAME family name
# ("JetBrains Mono") — Qt picks the right physical font file automatically
# based on QFont.setBold()/setWeight(), no separate family string needed
# anywhere else in the codebase.
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
BUNDLED_FONT_REGULAR = os.path.join(PROJECT_ROOT, "assets", "fonts", "JetBrainsMono-Regular.ttf")
BUNDLED_FONT_BOLD    = os.path.join(PROJECT_ROOT, "assets", "fonts", "JetBrainsMono-Bold.ttf")


def _load_bundled_fonts():
    """
    Register JetBrainsMono-Regular.ttf and JetBrainsMono-Bold.ttf with Qt's
    font database. Both map to the family "JetBrains Mono" — loading both
    weights is what lets QSS/QFont bold styling actually render a real bold
    cut instead of Qt faking it by artificially thickening the regular glyph
    outlines (which looks noticeably worse on a monospace face like this).

    If a file is missing or fails to load, this just prints a warning and
    returns — it never raises. Every QSS font-family rule lists "Courier
    New" right after "JetBrains Mono" as a fallback, so a missing/broken
    font file degrades the UI to system monospace instead of crashing it.
    """
    for label, path in [("Regular", BUNDLED_FONT_REGULAR), ("Bold", BUNDLED_FONT_BOLD)]:
        if not os.path.isfile(path):
            print(f"[PixelForge] Bundled font not found ({label}): {path}")
            print("[PixelForge] Falling back to system monospace fonts.")
            continue

        font_id = QFontDatabase.addApplicationFont(path)
        if font_id == -1:
            print(f"[PixelForge] Failed to load font ({label}): {path}")
            print("[PixelForge] Falling back to system monospace fonts.")
            continue

        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            print(f"[PixelForge] Loaded font: {families[0]} ({label})")


def main():
    # Enable high-DPI support
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("PixelForge")
    app.setApplicationDisplayName("Beta v1.5")
    app.setOrganizationName("PixelForge")

    # Must happen after QApplication exists, before any widget is built —
    # QFontDatabase needs a running application instance to register fonts.
    _load_bundled_fonts()

    # Set default retro-mono font across the app, bumped up from the old
    # 10pt baseline for readability — JetBrains Mono at small sizes reads
    # noticeably cleaner than the previous font did.
    default_font = QFont("JetBrains Mono", 12)
    app.setFont(default_font)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
