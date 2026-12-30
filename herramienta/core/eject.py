"""Expulsión segura del iPod (macOS y Linux)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from .config import load_config
from .detect import find_mount

LogFn = Callable[[str], None]


def _block_device_for_mount(mount: Path) -> str | None:
    """Devuelve /dev/sdXN asociado al mount vía findmnt (Linux)."""
    result = subprocess.run(
        ["findmnt", "-n", "-o", "SOURCE", str(mount)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    src = result.stdout.strip()
    return src or None


def safe_eject(cfg: dict | None = None, log: LogFn | None = None) -> None:
    cfg = cfg or load_config()
    mount = find_mount(cfg)
    if not mount:
        raise RuntimeError("iPod no montado")

    if log:
        log("Sincronizando buffers al disco (sync)…")
    subprocess.run(["sync"], check=False)
    time.sleep(0.5)

    if sys.platform == "darwin":
        if log:
            log(f"Expulsando {mount} con diskutil…")
        result = subprocess.run(
            ["diskutil", "eject", str(mount)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                (result.stderr or result.stdout).strip() or "No se pudo expulsar"
            )
        if log:
            log((result.stdout or "").strip() or f"Expulsado: {mount}")
            log("Listo: ya puedes desconectar el cable USB.")
        return

    device = _block_device_for_mount(mount)
    if device:
        if log:
            log(f"Desmontando {device} ({mount})…")
        result = subprocess.run(
            ["udisksctl", "unmount", "-b", device],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            result2 = subprocess.run(
                ["umount", str(mount)],
                capture_output=True,
                text=True,
            )
            if result2.returncode != 0:
                raise RuntimeError(
                    (result.stderr or result.stdout or result2.stderr or "").strip()
                    or "No se pudo desmontar"
                )
            if log:
                log(f"Desmontado con umount: {mount}")
        else:
            if log:
                log((result.stdout or "").strip() or f"Unmounted {device}")
            parent = device.rstrip("0123456789")
            if parent.startswith("/dev/"):
                subprocess.run(
                    ["udisksctl", "power-off", "-b", parent],
                    capture_output=True,
                    text=True,
                )
                if log:
                    log(f"power-off solicitado: {parent}")
    else:
        if log:
            log("No se halló device block; intentando umount por ruta…")
        result = subprocess.run(
            ["umount", str(mount)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout).strip())
        if log:
            log(f"Desmontado: {mount}")

    subprocess.run(["sync"], check=False)
    if log:
        log("Listo: ya puedes desconectar el cable USB.")
