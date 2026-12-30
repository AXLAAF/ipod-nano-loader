#!/usr/bin/env python3
"""iPod Nano Loader — punto de entrada GUI."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.theme import load_fonts, stylesheet


def main() -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("Nano Loader")
    app.setApplicationDisplayName("Nano Loader")
    app.setOrganizationName("ipod-nano-loader")
    app.setDesktopFileName("nano-loader")
    app.setStyle("Fusion")
    load_fonts()
    app.setStyleSheet(stylesheet())
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
