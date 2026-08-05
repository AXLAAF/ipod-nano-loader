"""Sincronización vía binario native/sync_ipod."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from .config import load_config
from .detect import (
    HASHAB_PATH,
    _sysinfo_extended_minimal,
    ensure_music_folders,
    ensure_native_binary,
    find_mount,
    refresh_sysinfo_extended,
    write_sysinfo,
)

LogFn = Callable[[str], None]

AUDIO_GLOBS = ("*.m4a", "*.M4A", "*.mp3", "*.MP3", "*.aac", "*.AAC")


def build_manifest(
    source: Path, log: LogFn | None = None
) -> tuple[Path | None, Path | None]:
    """TSV path/title/artist/album/genre/ms/track_nr/artwork con ffprobe+ffmpeg.

    Devuelve (manifest, carpeta_temporal_de_portadas); ambos hay que borrarlos.
    """
    files: list[Path] = []
    for pattern in AUDIO_GLOBS:
        files.extend(source.glob(pattern))
    files.sort()
    if not files:
        return None, None

    def clean(s: str | None) -> str:
        return (s or "").replace("\t", " ").replace("\n", " ").strip()

    art_dir = Path(tempfile.mkdtemp(prefix="ipod_art_"))
    rows = []
    covers = 0
    for i, path in enumerate(files, 1):
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
            capture_output=True,
            text=True,
        )
        try:
            fmt = json.loads(result.stdout or "{}").get("format", {})
        except json.JSONDecodeError:
            fmt = {}
        tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
        ms = int(float(fmt.get("duration") or 0) * 1000)

        # Portada embebida → jpg temporal para itdb_track_set_thumbnails
        art_path = art_dir / f"{i:03d}.jpg"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "quiet",
                "-i", str(path),
                "-an", "-frames:v", "1",
                str(art_path),
            ],
            capture_output=True,
        )
        if art_path.is_file() and art_path.stat().st_size > 0:
            covers += 1
            art = str(art_path)
        else:
            art = ""

        rows.append(
            "\t".join(
                [
                    str(path),
                    clean(tags.get("title")),
                    clean(tags.get("artist")),
                    clean(tags.get("album")),
                    clean(tags.get("genre")),
                    str(ms),
                    str(i),
                    art,
                ]
            )
        )
    tmp = tempfile.NamedTemporaryFile(
        "w", suffix=".tsv", delete=False, encoding="utf-8"
    )
    tmp.write("\n".join(rows) + "\n")
    tmp.close()
    if log:
        log(f"Manifest: {len(rows)} pistas, {covers} con portada (ffprobe/ffmpeg)")
    return Path(tmp.name), art_dir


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
    if not HASHAB_PATH.is_file() and not hashinfo.is_file():
        raise RuntimeError(
            "Falta libhashab: instala el paquete AUR libhashab-git "
            "(paru -S libhashab-git). Sin él la base no se firma y el "
            "Nano 6G mostrará 0 canciones."
        )

    ensure_music_folders(mount, log=log)
    write_sysinfo(mount, cfg, log=log)
    if _sysinfo_extended_minimal(mount):
        refresh_sysinfo_extended(mount, log=log)
    binary = ensure_native_binary(log=log)

    manifest, art_dir = build_manifest(source, log=log)

    cmd = [
        str(binary),
        "--mount",
        str(mount),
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
    if manifest:
        cmd += ["--manifest", str(manifest)]
    else:
        cmd += ["--source", str(source)]
    if replace:
        cmd.append("--replace")

    if log:
        log("Ejecutando sync_ipod…")

    try:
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
    finally:
        if manifest:
            manifest.unlink(missing_ok=True)
        if art_dir:
            shutil.rmtree(art_dir, ignore_errors=True)

    if returncode != 0:
        raise RuntimeError(f"sync_ipod terminó con código {returncode}")
    return returncode
