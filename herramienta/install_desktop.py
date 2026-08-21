#!/usr/bin/env python3
"""Instala Nano Loader en el cajón de aplicaciones (~/.local/share/applications).

Uso (Fish o bash):
  cd herramienta
  .venv/bin/python install_desktop.py

Después busca «Nano Loader» en el menú / launcher.
Si no abre al hacer clic, usa «Nano Loader (log)» o mira:
  ~/.cache/nano-loader/last-run.log
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
APP_ID = "nano-loader"
DESKTOP_NAME = f"{APP_ID}.desktop"
DESKTOP_DEBUG = f"{APP_ID}-debug.desktop"
ICON_NAME = f"{APP_ID}.svg"


def _python_bin() -> Path:
    """Preferir el venv del proyecto si existe."""
    for candidate in (
        ROOT / ".venv" / "bin" / "python",
        REPO / ".venv" / "bin" / "python",
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    return Path(sys.executable).resolve()


def _has_pyside(python: Path) -> bool:
    r = subprocess.run(
        [str(python), "-c", "import PySide6; print(PySide6.__version__)"],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0


def _icon_svg() -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" role="img">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#3a3a3e"/>
      <stop offset="100%" stop-color="#1c1c1f"/>
    </linearGradient>
  </defs>
  <rect x="28" y="8" width="72" height="112" rx="18" fill="url(#g)"/>
  <rect x="36" y="18" width="56" height="42" rx="6" fill="#0ea5e9"/>
  <circle cx="64" cy="88" r="18" fill="#2a2a2e" stroke="#6b7280" stroke-width="3"/>
  <circle cx="64" cy="88" r="6" fill="#9ca3af"/>
</svg>
"""


def _write_wrapper(wrapper: Path, python: Path, main_py: Path) -> None:
    """Launcher robusto: log + notificación si falla (sin depender de terminal)."""
    log_dir = Path.home() / ".cache" / "nano-loader"
    content = f"""#!/bin/sh
# Nano Loader launcher (generado por install_desktop.py)
set -u
ROOT="{ROOT}"
PYTHON="{python}"
MAIN="{main_py}"
LOG_DIR="{log_dir}"
LOG="$LOG_DIR/last-run.log"
mkdir -p "$LOG_DIR"
cd "$ROOT" || {{
  msg="No se puede entrar a $ROOT"
  echo "$msg" > "$LOG"
  command -v notify-send >/dev/null 2>&1 && notify-send -u critical "Nano Loader" "$msg"
  exit 1
}}

{{
  echo "==== $(date -Iseconds) ===="
  echo "pwd=$(pwd)"
  echo "python=$PYTHON"
  echo "main=$MAIN"
  echo "DISPLAY=${{DISPLAY:-}}"
  echo "WAYLAND_DISPLAY=${{WAYLAND_DISPLAY:-}}"
  echo "XDG_SESSION_TYPE=${{XDG_SESSION_TYPE:-}}"
  "$PYTHON" -c "import PySide6; print('PySide6', PySide6.__version__)" || echo "FAIL: PySide6 no importable"
}} >"$LOG" 2>&1

# No forzar xcb: en Wayland (CachyOS) suele ir mejor el default de Qt.
# Si falla el arranque gráfico, se reintenta con xcb.
run_app() {{
  "$PYTHON" "$MAIN" "$@"
}}

run_app "$@" >>"$LOG" 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then
  # Reintento xcb solo si parece fallo de plataforma Qt
  if grep -qiE 'qt\\.qpa|could not load the qt platform|failed to create|wayland' "$LOG"; then
    echo "---- retry QT_QPA_PLATFORM=xcb ----" >>"$LOG"
    QT_QPA_PLATFORM=xcb run_app "$@" >>"$LOG" 2>&1
    rc=$?
  fi
fi

if [ "$rc" -ne 0 ]; then
  tail_msg=$(tail -n 12 "$LOG" 2>/dev/null | tr '\\n' ' ')
  msg="No arrancó (código $rc). Log: $LOG"
  command -v notify-send >/dev/null 2>&1 && notify-send -u critical "Nano Loader" "$msg"
  # Si se lanzó desde terminal (entrada debug), mostrar cola del log
  if [ -t 1 ]; then
    echo "$msg" >&2
    tail -n 40 "$LOG" >&2
  fi
  exit "$rc"
fi
exit 0
"""
    wrapper.write_text(content, encoding="utf-8")
    mode = wrapper.stat().st_mode if wrapper.exists() else 0o755
    wrapper.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _desktop_body(*, name: str, exec_path: Path, terminal: bool, comment: str) -> str:
    # Exec con ruta entre comillas (espacios / caracteres raros).
    term = "true" if terminal else "false"
    return f"""[Desktop Entry]
Type=Application
Version=1.0
Name={name}
GenericName=iPod Nano Loader
Comment={comment}
Exec="{exec_path}"
Path={ROOT}
Icon={APP_ID}
Terminal={term}
Categories=AudioVideo;Audio;Utility;
Keywords=ipod;nano;spotify;musica;sync;
StartupNotify=true
StartupWMClass=nano-loader
"""


def main() -> int:
    apps = Path.home() / ".local" / "share" / "applications"
    icons = Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps"
    local_bin = Path.home() / ".local" / "bin"
    apps.mkdir(parents=True, exist_ok=True)
    icons.mkdir(parents=True, exist_ok=True)
    local_bin.mkdir(parents=True, exist_ok=True)

    python = _python_bin()
    main_py = (ROOT / "main.py").resolve()
    if not main_py.is_file():
        print(f"No encuentro {main_py}", file=sys.stderr)
        return 1

    if ".venv" not in str(python):
        print(
            "ERROR: no hay .venv en herramienta/. El Python del sistema "
            "suele no tener PySide6 (PEP 668) y el icono no abre.\n"
            "  cd herramienta\n"
            "  python -m venv .venv\n"
            "  source .venv/bin/activate.fish   # fish\n"
            "  pip install -r requirements.txt\n"
            "  python install_desktop.py",
            file=sys.stderr,
        )
        return 2

    if not _has_pyside(python):
        print(
            f"ERROR: {python} no tiene PySide6.\n"
            "  source .venv/bin/activate.fish\n"
            "  pip install -r requirements.txt\n"
            "  python install_desktop.py",
            file=sys.stderr,
        )
        return 3

    icon_path = icons / ICON_NAME
    icon_path.write_text(_icon_svg(), encoding="utf-8")

    wrapper = local_bin / "nano-loader"
    _write_wrapper(wrapper, python, main_py)

    desktop_path = apps / DESKTOP_NAME
    desktop_path.write_text(
        _desktop_body(
            name="Nano Loader",
            exec_path=wrapper,
            terminal=False,
            comment="Cargar música al iPod Nano 6G (tags, portadas, sync)",
        ),
        encoding="utf-8",
    )
    desktop_path.chmod(desktop_path.stat().st_mode | stat.S_IXUSR)

    debug_path = apps / DESKTOP_DEBUG
    debug_path.write_text(
        _desktop_body(
            name="Nano Loader (log)",
            exec_path=wrapper,
            terminal=True,
            comment="Igual que Nano Loader, pero abre terminal para ver errores",
        ),
        encoding="utf-8",
    )
    debug_path.chmod(debug_path.stat().st_mode | stat.S_IXUSR)

    for cmd in (
        ["update-desktop-database", str(apps)],
        [
            "gtk-update-icon-cache",
            "-f",
            str(Path.home() / ".local" / "share" / "icons" / "hicolor"),
        ],
        ["desktop-file-validate", str(desktop_path)],
    ):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True, check=False)

    # Smoke test rápido (no abre ventana: solo imports).
    smoke = subprocess.run(
        [str(python), "-c", "import ui.main_window; print('ui ok')"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    print(f"Instalado: {desktop_path}")
    print(f"Debug:     {debug_path}")
    print(f"Icono:     {icon_path}")
    print(f"Comando:   {wrapper}")
    print(f"Python:    {python}")
    print(f"Smoke UI:  {smoke.stdout.strip() or smoke.stderr.strip()}")
    print()
    print("1) Busca «Nano Loader» y ábrelo.")
    print("2) Si no abre: «Nano Loader (log)» o:")
    print("     nano-loader")
    print("     cat ~/.cache/nano-loader/last-run.log")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
