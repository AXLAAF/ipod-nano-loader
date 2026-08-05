"""Sincronización vía binario native/sync_ipod."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable

from .config import load_config
from .detect import ensure_music_folders, ensure_native_binary, find_mount, write_sysinfo

LogFn = Callable[[str], None]


def sync_folder(
    source: Path,
    playlist_name: str | None = None,
    replace: bool = False,
    cfg: dict | None = None,
    log: LogFn | None = None,
) -> int:
    cfg = cfg or load_config()
    mount = find_mount(cfg)
    if not mount:
        raise RuntimeError("iPod no montado")
    if not source.is_dir():
        raise RuntimeError(f"Carpeta fuente inexistente: {source}")

    hashinfo = mount / "iPod_Control" / "Device" / "HashInfo"
    if not hashinfo.is_file():
        if log:
            log(
                "AVISO: falta HashInfo — se sincronizará igual y se espejará "
                "iTunesDB → iTunesCDB. Si el Nano queda en 0 canciones, "
                "habrá que restaurar con iTunes para obtener HashInfo."
            )

    ensure_music_folders(mount, log=log)
    write_sysinfo(mount, cfg, log=log)
    binary = ensure_native_binary(log=log)

    cmd = [
        str(binary),
        "--mount",
        str(mount),
        "--source",
        str(source),
        "--playlist-name",
        playlist_name or cfg.get("default_playlist", "Playlist"),
        "--device-name",
        cfg.get("device_playlist_name", mount.name),
        "--model",
        cfg["model"],
        "--firewire-guid",
        cfg["firewire_guid"],
        "--serial",
        cfg["serial"],
    ]
    if replace:
        cmd.append("--replace")

    if log:
        log("Ejecutando sync_ipod…")
        log(" ".join(cmd))

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        if log:
            log(line.rstrip())
    returncode = proc.wait()
    if returncode != 0:
        raise RuntimeError(f"sync_ipod terminó con código {returncode}")
    return returncode
