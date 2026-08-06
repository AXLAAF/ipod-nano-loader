"""Tema visual estilo Cursor IDE — dark chrome, tipografía contenida."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFontDatabase

ASSETS = Path(__file__).resolve().parent / "assets"

# Paleta cercana al chrome de Cursor: carbón, bordes suaves, acento azul.
COLORS = {
    "bg": "#141414",
    "bg_elev": "#181818",
    "sidebar": "#141414",
    "panel": "#1e1e1e",
    "panel_hi": "#252525",
    "input": "#1a1a1a",
    "border": "#2b2b2b",
    "border_hi": "#3a3a3a",
    "ink": "#e4e4e4",
    "muted": "#8b8b8b",
    "dim": "#5c5c5c",
    "accent": "#4d9fff",
    "accent_dim": "#2a5f99",
    "accent_soft": "rgba(77, 159, 255, 0.14)",
    "ok": "#3dd68c",
    "ok_soft": "rgba(61, 214, 140, 0.12)",
    "warn": "#f0b429",
    "warn_soft": "rgba(240, 180, 41, 0.12)",
    "danger": "#f07178",
    "danger_soft": "rgba(240, 113, 120, 0.12)",
    "log_bg": "#0f0f0f",
    "log_fg": "#c8c8c8",
    "selection": "#264f78",
}


def load_fonts() -> list[str]:
    """Registra tipografías locales. Devuelve familias cargadas."""
    loaded: list[str] = []
    for name in (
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
        background: {c['bg']};
        color: {c['ink']};
        font-family: "Sora";
        font-size: 13px;
    }}

    QLabel {{
        background: transparent;
        color: {c['ink']};
    }}

    QLabel#brandMark {{
        font-family: "Sora";
        font-size: 13px;
        font-weight: 600;
        letter-spacing: 0.2px;
        color: {c['ink']};
    }}

    QLabel#brandSub {{
        font-family: "Sora";
        font-size: 11px;
        color: {c['muted']};
        padding-top: 1px;
    }}

    QLabel#sectionTitle {{
        font-family: "Sora";
        font-size: 15px;
        font-weight: 600;
        color: {c['ink']};
        padding-bottom: 2px;
    }}

    QLabel#sectionHint, QLabel.help {{
        color: {c['muted']};
        font-size: 12px;
    }}

    QLabel#statusBadge {{
        font-family: "Sora";
        font-size: 11px;
        font-weight: 500;
        padding: 5px 10px;
        border-radius: 4px;
        background: {c['panel_hi']};
        color: {c['muted']};
        border: 1px solid {c['border']};
    }}

    QLabel#statusBadge[state="ok"] {{
        background: {c['ok_soft']};
        color: {c['ok']};
        border: 1px solid rgba(61, 214, 140, 0.28);
    }}

    QLabel#statusBadge[state="warn"] {{
        background: {c['warn_soft']};
        color: {c['warn']};
        border: 1px solid rgba(240, 180, 41, 0.28);
    }}

    QLabel#statusBadge[state="off"] {{
        background: {c['panel_hi']};
        color: {c['muted']};
        border: 1px solid {c['border']};
    }}

    QFrame#titleBar {{
        background: {c['bg_elev']};
        border: none;
        border-bottom: 1px solid {c['border']};
    }}

    QFrame#activityBar {{
        background: {c['sidebar']};
        border: none;
        border-right: 1px solid {c['border']};
    }}

    QFrame#contentPane {{
        background: {c['panel']};
        border: none;
    }}

    QFrame#terminalFrame {{
        background: {c['log_bg']};
        border: none;
        border-top: 1px solid {c['border']};
    }}

    QLabel#consoleTitle {{
        font-family: "Sora";
        font-size: 11px;
        font-weight: 600;
        letter-spacing: 0.6px;
        color: {c['muted']};
        padding: 0;
    }}

    QPushButton#navBtn {{
        background: transparent;
        color: {c['dim']};
        border: none;
        border-radius: 0;
        border-left: 2px solid transparent;
        padding: 10px 4px;
        font-family: "Sora";
        font-size: 10px;
        font-weight: 600;
        letter-spacing: 0.2px;
        text-align: center;
    }}

    QPushButton#navBtn:hover {{
        color: {c['ink']};
        background: rgba(255, 255, 255, 0.04);
    }}

    QPushButton#navBtn:checked {{
        color: {c['ink']};
        background: rgba(255, 255, 255, 0.06);
        border-left: 2px solid {c['accent']};
    }}

    QLineEdit, QSpinBox, QPlainTextEdit {{
        background: {c['input']};
        border: 1px solid {c['border']};
        border-radius: 4px;
        padding: 7px 9px;
        color: {c['ink']};
        selection-background-color: {c['selection']};
        selection-color: {c['ink']};
        font-family: "Sora";
    }}

    QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus {{
        border: 1px solid {c['accent_dim']};
    }}

    QPlainTextEdit#logView {{
        background: transparent;
        border: none;
        color: {c['log_fg']};
        font-family: "IBM Plex Mono";
        font-size: 11.5px;
        padding: 4px 10px 10px 10px;
    }}

    QPlainTextEdit#verifyOut {{
        background: {c['input']};
        border: 1px solid {c['border']};
        border-radius: 4px;
        font-family: "IBM Plex Mono";
        font-size: 11.5px;
        padding: 10px;
        color: {c['log_fg']};
    }}

    QPushButton {{
        background: {c['panel_hi']};
        color: {c['ink']};
        border: 1px solid {c['border']};
        border-radius: 4px;
        padding: 7px 12px;
        font-family: "Sora";
        font-weight: 500;
        font-size: 12px;
    }}

    QPushButton:hover {{
        background: #2c2c2c;
        border-color: {c['border_hi']};
    }}

    QPushButton:pressed {{
        background: #222222;
    }}

    QPushButton:disabled {{
        color: {c['dim']};
        background: {c['bg_elev']};
        border-color: {c['border']};
    }}

    QPushButton#primaryBtn {{
        background: {c['accent']};
        color: #0b1220;
        border: 1px solid {c['accent']};
        font-weight: 600;
    }}

    QPushButton#primaryBtn:hover {{
        background: #6aadff;
        border-color: #6aadff;
    }}

    QPushButton#dangerBtn {{
        background: {c['danger_soft']};
        color: {c['danger']};
        border: 1px solid rgba(240, 113, 120, 0.30);
    }}

    QPushButton#dangerBtn:hover {{
        background: rgba(240, 113, 120, 0.20);
    }}

    QPushButton#ghostBtn {{
        background: transparent;
        border: 1px solid {c['border']};
        color: {c['muted']};
        min-width: 32px;
        padding: 6px 10px;
    }}

    QPushButton#ghostBtn:hover {{
        color: {c['ink']};
        border-color: {c['border_hi']};
        background: rgba(255, 255, 255, 0.04);
    }}

    QCheckBox {{
        spacing: 8px;
        color: {c['ink']};
        font-weight: 500;
    }}

    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border-radius: 3px;
        border: 1px solid {c['border_hi']};
        background: {c['input']};
    }}

    QCheckBox::indicator:checked {{
        background: {c['accent']};
        border: 1px solid {c['accent']};
    }}

    QGroupBox {{
        background: {c['bg_elev']};
        border: 1px solid {c['border']};
        border-radius: 4px;
        margin-top: 12px;
        padding: 14px 12px 12px 12px;
        font-weight: 600;
        color: {c['muted']};
    }}

    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 10px;
        padding: 0 5px;
        color: {c['muted']};
        font-size: 10px;
        font-weight: 600;
        letter-spacing: 0.8px;
    }}

    QFormLayout {{
        color: {c['muted']};
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px;
    }}

    QScrollBar::handle:vertical {{
        background: #3a3a3a;
        border-radius: 4px;
        min-height: 28px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: #4a4a4a;
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 2px;
    }}

    QScrollBar::handle:horizontal {{
        background: #3a3a3a;
        border-radius: 4px;
        min-width: 28px;
    }}

    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0;
    }}

    QSplitter::handle {{
        background: {c['border']};
        height: 1px;
    }}

    QToolTip {{
        background: {c['panel_hi']};
        color: {c['ink']};
        border: 1px solid {c['border_hi']};
        padding: 4px 8px;
        font-size: 11px;
    }}
    """
