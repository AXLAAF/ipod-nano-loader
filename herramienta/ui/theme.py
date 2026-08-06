"""Tema visual del iPod Nano Loader — chassis plata + teal."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFontDatabase

ASSETS = Path(__file__).resolve().parent / "assets"

# Dirección visual:
# fondo plata fría, tinta graphite, acento teal (eco nano), log en carbón.
COLORS = {
    "bg0": "#eef2f4",
    "bg1": "#e3eaee",
    "surface": "#f7f9fa",
    "ink": "#152024",
    "muted": "#5c6b73",
    "line": "#c5d0d6",
    "teal": "#0f766e",
    "teal_hi": "#14b8a6",
    "teal_deep": "#115e59",
    "danger": "#b42318",
    "warn": "#b54708",
    "ok": "#067647",
    "log_bg": "#12181b",
    "log_fg": "#d7e2e6",
}


def load_fonts() -> list[str]:
    """Registra tipografías locales. Devuelve familias cargadas."""
    loaded: list[str] = []
    for name in (
        "Syne-Bold.ttf",
        "Syne-ExtraBold.ttf",
        "Sora-Regular.ttf",
        "Sora-SemiBold.ttf",
        "Sora-Bold.ttf",
        "IBMPlexMono-Regular.ttf",
        "IBMPlexMono-Medium.ttf",
    ):
        path = ASSETS / name
        if path.is_file():
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid != -1:
                loaded.extend(QFontDatabase.applicationFontFamilies(fid))
    return loaded


def stylesheet() -> str:
    c = COLORS
    return f"""
    * {{
        outline: none;
    }}

    QMainWindow, QWidget#root {{
        background: qlineargradient(
            x1:0, y1:0, x2:1, y2:1,
            stop:0 {c['bg0']},
            stop:0.55 {c['bg1']},
            stop:1 #d9e5e2
        );
        color: {c['ink']};
        font-family: "Sora";
        font-size: 13px;
    }}

    QLabel {{
        background: transparent;
        color: {c['ink']};
    }}

    QLabel#brandMark {{
        font-family: "Syne";
        font-size: 34px;
        font-weight: 800;
        letter-spacing: 1px;
        color: {c['ink']};
        padding: 0;
    }}

    QLabel#brandSub {{
        font-family: "Sora";
        font-size: 12.5px;
        color: {c['muted']};
        padding-top: 2px;
    }}

    QLabel#sectionTitle {{
        font-family: "Syne";
        font-size: 18px;
        font-weight: 700;
        color: {c['ink']};
        padding-bottom: 2px;
    }}

    QLabel#sectionHint, QLabel.help {{
        color: {c['muted']};
        font-size: 12px;
        line-height: 1.35;
    }}

    QLabel#statusBadge {{
        font-family: "Sora";
        font-size: 12px;
        font-weight: 600;
        padding: 8px 14px;
        border-radius: 8px;
        background: rgba(21, 32, 36, 0.06);
        color: {c['muted']};
        border: 1px solid {c['line']};
    }}

    QLabel#statusBadge[state="ok"] {{
        background: rgba(15, 118, 110, 0.12);
        color: {c['teal_deep']};
        border: 1px solid rgba(15, 118, 110, 0.35);
    }}

    QLabel#statusBadge[state="warn"] {{
        background: rgba(180, 71, 8, 0.10);
        color: {c['warn']};
        border: 1px solid rgba(180, 71, 8, 0.30);
    }}

    QLabel#statusBadge[state="off"] {{
        background: rgba(21, 32, 36, 0.05);
        color: {c['muted']};
        border: 1px solid {c['line']};
    }}

    QFrame#headerBar {{
        background: transparent;
        border: none;
    }}

    QFrame#panel {{
        background: rgba(247, 249, 250, 0.78);
        border: 1px solid {c['line']};
        border-radius: 14px;
    }}

    QFrame#consoleFrame {{
        background: {c['log_bg']};
        border: 1px solid #0b1012;
        border-radius: 14px;
    }}

    QLabel#consoleTitle {{
        font-family: "Sora";
        font-size: 11px;
        font-weight: 600;
        letter-spacing: 1.4px;
        color: #8aa0a8;
        padding: 10px 14px 0 14px;
    }}

    QTabWidget::pane {{
        border: 1px solid {c['line']};
        border-radius: 14px;
        background: rgba(247, 249, 250, 0.82);
        top: -1px;
        padding: 8px;
    }}

    QTabBar::tab {{
        background: transparent;
        color: {c['muted']};
        padding: 10px 16px;
        margin-right: 4px;
        border: 1px solid transparent;
        border-top-left-radius: 10px;
        border-top-right-radius: 10px;
        font-family: "Sora";
        font-size: 12.5px;
        font-weight: 600;
    }}

    QTabBar::tab:selected {{
        color: {c['teal_deep']};
        background: rgba(247, 249, 250, 0.95);
        border: 1px solid {c['line']};
        border-bottom-color: rgba(247, 249, 250, 0.95);
    }}

    QTabBar::tab:hover:!selected {{
        color: {c['ink']};
        background: rgba(21, 32, 36, 0.04);
    }}

    QLineEdit, QSpinBox, QPlainTextEdit {{
        background: {c['surface']};
        border: 1px solid {c['line']};
        border-radius: 10px;
        padding: 8px 10px;
        selection-background-color: {c['teal']};
        selection-color: white;
        font-family: "Sora";
    }}

    QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus {{
        border: 1px solid {c['teal']};
    }}

    QPlainTextEdit#logView {{
        background: transparent;
        border: none;
        color: {c['log_fg']};
        font-family: "IBM Plex Mono";
        font-size: 11.5px;
        padding: 8px 12px 12px 12px;
    }}

    QPlainTextEdit#verifyOut {{
        background: {c['surface']};
        border: 1px solid {c['line']};
        border-radius: 12px;
        font-family: "IBM Plex Mono";
        font-size: 11.5px;
        padding: 10px;
    }}

    QPushButton {{
        background: rgba(21, 32, 36, 0.05);
        color: {c['ink']};
        border: 1px solid {c['line']};
        border-radius: 10px;
        padding: 9px 14px;
        font-family: "Sora";
        font-weight: 600;
        font-size: 12.5px;
    }}

    QPushButton:hover {{
        background: rgba(21, 32, 36, 0.09);
        border-color: #aebbc2;
    }}

    QPushButton:pressed {{
        background: rgba(21, 32, 36, 0.14);
    }}

    QPushButton:disabled {{
        color: #9aa7ae;
        background: rgba(21, 32, 36, 0.03);
    }}

    QPushButton#primaryBtn {{
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1,
            stop:0 {c['teal_hi']}, stop:1 {c['teal']}
        );
        color: white;
        border: 1px solid {c['teal_deep']};
    }}

    QPushButton#primaryBtn:hover {{
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1,
            stop:0 #2dd4bf, stop:1 {c['teal_hi']}
        );
    }}

    QPushButton#dangerBtn {{
        background: rgba(180, 35, 24, 0.08);
        color: {c['danger']};
        border: 1px solid rgba(180, 35, 24, 0.28);
    }}

    QPushButton#dangerBtn:hover {{
        background: rgba(180, 35, 24, 0.14);
    }}

    QPushButton#ghostBtn {{
        background: transparent;
        border: 1px dashed {c['line']};
        color: {c['muted']};
        min-width: 36px;
        padding: 8px 10px;
    }}

    QCheckBox {{
        spacing: 8px;
        color: {c['ink']};
        font-weight: 500;
    }}

    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border-radius: 6px;
        border: 1px solid {c['line']};
        background: {c['surface']};
    }}

    QCheckBox::indicator:checked {{
        background: {c['teal']};
        border: 1px solid {c['teal_deep']};
    }}

    QGroupBox {{
        background: rgba(255,255,255,0.35);
        border: 1px solid {c['line']};
        border-radius: 12px;
        margin-top: 14px;
        padding: 14px 12px 12px 12px;
        font-weight: 600;
    }}

    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 6px;
        color: {c['muted']};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.8px;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 4px;
    }}

    QScrollBar::handle:vertical {{
        background: #6b7c84;
        border-radius: 4px;
        min-height: 24px;
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    """
