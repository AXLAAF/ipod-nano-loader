#!/usr/bin/env python3
"""Instala Nano Loader en el cajón de aplicaciones (~/.local/share/applications).

Uso (Fish o bash):
  cd herramienta
  python install_desktop.py
  # o: .venv/bin/python install_desktop.py

Después busca «Nano Loader» en el menú / launcher.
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
ICON_NAME = f"{APP_ID}.svg"


def _python_bin() -> Path:
    """Preferir el venv del proyecto si existe."""
    for candidate in (
        ROOT / ".venv" / "bin" / "python",
        REPO / ".venv" / "bin" / "python",
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return Path(sys.executable).resolve()


def _icon_svg() -> str:
    # Icono simple estilo Nano: cuerpo + pantalla + dial.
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


def main() -> int:
    apps = Path.home() / ".local" / "share" / "applications"
    icons = Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps"
    apps.mkdir(parents=True, exist_ok=True)
    icons.mkdir(parents=True, exist_ok=True)

    python = _python_bin()
    main_py = ROOT / "main.py"
    if not main_py.is_file():
        print(f"No encuentro {main_py}", file=sys.stderr)
        return 1

    icon_path = icons / ICON_NAME
    icon_path.write_text(_icon_svg(), encoding="utf-8")

    # Exec: cwd = herramienta para que config.json / native resuelvan bien.
    exec_line = f'env QT_QPA_PLATFORM=xcb {python} {main_py}'
    desktop = f"""[Desktop Entry]
Type=Application
Version=1.0
Name=Nano Loader
GenericName=iPod Nano Loader
Comment=Cargar música al iPod Nano 6G (tags, portadas, sync)
Exec={exec_line}
Path={ROOT}
Icon={APP_ID}
Terminal=false
Categories=AudioVideo;Audio;Utility;
Keywords=ipod;nano;spotify;musica;sync;
StartupNotify=true
StartupWMClass=Nano Loader
"""
    desktop_path = apps / DESKTOP_NAME
    desktop_path.write_text(desktop, encoding="utf-8")
    desktop_path.chmod(desktop_path.stat().st_mode | stat.S_IXUSR)

    # Wrapper opcional en ~/.local/bin
    local_bin = Path.home() / ".local" / "bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    wrapper = local_bin / "nano-loader"
    wrapper.write_text(
        "#!/bin/sh\n"
        f'cd "{ROOT}" || exit 1\n'
        f'exec "{python}" "{main_py}" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # Actualizar cachés del escritorio si existen las herramientas.
    for cmd in (
        ["update-desktop-database", str(apps)],
        ["gtk-update-icon-cache", "-f", str(Path.home() / ".local" / "share" / "icons" / "hicolor")],
    ):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True, check=False)

    print(f"Instalado: {desktop_path}")
    print(f"Icono:     {icon_path}")
    print(f"Comando:   {wrapper}")
    print(f"Python:    {python}")
    print()
    print("Busca «Nano Loader» en el cajón de aplicaciones.")
    print("Si no aparece aún, cierra sesión o ejecuta:")
    print(f"  update-desktop-database {apps}")
    if ".venv" not in str(python):
        print()
        print("Aviso: no hay .venv; se usó el Python actual.")
        print("  cd herramienta && python -m venv .venv && source .venv/bin/activate.fish")
        print("  pip install -r requirements.txt && python install_desktop.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
