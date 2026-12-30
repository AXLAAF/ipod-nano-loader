"""Carga de configuración y rutas del proyecto (multiplataforma)."""

from __future__ import annotations

import getpass
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
NATIVE_BIN = ROOT / "native" / "sync_ipod"


def default_library_dir() -> Path:
    home = Path.home()
    for name in ("Music", "Música"):
        candidate = home / name
        if candidate.is_dir():
            return candidate
    return home / "Music"


def default_mount_bases() -> list[str]:
    if sys.platform == "darwin":
        return ["/Volumes"]
    user = getpass.getuser()
    return [f"/run/media/{user}", f"/media/{user}", "/mnt"]


def default_config() -> dict[str, Any]:
    return {
        "mount_names": ["IPOD"],
        "mount_bases": default_mount_bases(),
        "model": "",
        "firewire_guid": "",
        "serial": "",
        "library_dir": str(default_library_dir()),
        "bitrate": "256k",
        "device_playlist_name": "IPOD",
        "spotify_client_id": "",
        "spotify_client_secret": "",
    }


def load_config() -> dict[str, Any]:
    cfg = default_config()
    if CONFIG_PATH.is_file():
        with CONFIG_PATH.open(encoding="utf-8") as fh:
            user_cfg = json.load(fh)
        if isinstance(user_cfg, dict):
            cfg.update(user_cfg)
    # Expand ~ if user provided a relative home path
    if cfg.get("library_dir"):
        cfg["library_dir"] = str(Path(cfg["library_dir"]).expanduser())
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    with CONFIG_PATH.open("w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
