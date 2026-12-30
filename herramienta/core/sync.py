"""Sincronización vía binario native/sync_ipod."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .config import load_config
from .detect import (
    HASHAB_PATH,
    IS_MACOS,
    _sysinfo_extended_minimal,
    ensure_music_folders,
    ensure_native_binary,
    find_mount,
    refresh_sysinfo_extended,
    write_sysinfo,
)
from .prepare import split_artists

LogFn = Callable[[str], None]

AUDIO_GLOBS = ("*.m4a", "*.M4A", "*.mp3", "*.MP3", "*.aac", "*.AAC")


def build_manifest(
    source: Path, log: LogFn | None = None
) -> tuple[Path | None, Path | None]:
    """TSV path/title/artists/album/albumartist/genre/ms/track_nr/artwork.

    `artists` va como nombres unidos con '|' (Bad Bunny|JHAYCO) para que
    sync_ipod indexe la pista bajo cada artista sin crear 'A & B' en Artists.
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

    def probe_one(item: tuple[int, Path]) -> tuple[str, bool]:
        i, path = item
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
        has_cover = art_path.is_file() and art_path.stat().st_size > 0
        art = str(art_path) if has_cover else ""

        raw_artist = clean(tags.get("artist"))
        artists = split_artists(raw_artist)
        artist_col = "|".join(artists) if artists else raw_artist
        albumartist = clean(
            tags.get("album_artist") or tags.get("albumartist") or ""
        )
        if not albumartist and artists:
            albumartist = artists[0]

        # Preferir track number del tag (álbumes); si no, índice del sorted glob.
        track_nr = i
        raw_tr = (
            tags.get("track")
            or tags.get("tracknumber")
            or tags.get("track_number")
            or ""
        )
        if raw_tr:
            # "3/12" o "3"
            num = str(raw_tr).split("/")[0].strip()
            if num.isdigit() and int(num) > 0:
                track_nr = int(num)

        row = "\t".join(
            [
                str(path),
                clean(tags.get("title")),
                artist_col,
                clean(tags.get("album")),
                albumartist,
                clean(tags.get("genre")),
                str(ms),
                str(track_nr),
                art,
            ]
        )
        return row, has_cover

    # ffprobe/ffmpeg por pista son procesos independientes: se lanzan en paralelo.
    workers = min(8, os.cpu_count() or 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(probe_one, enumerate(files, 1)))
    rows = [row for row, _ in results]
    covers = sum(1 for _, has_cover in results if has_cover)
    tmp = tempfile.NamedTemporaryFile(
        "w", suffix=".tsv", delete=False, encoding="utf-8"
    )
    tmp.write("\n".join(rows) + "\n")
    tmp.close()
    if log:
        log(f"Manifest: {len(rows)} pistas, {covers} con portada (ffprobe/ffmpeg)")
    return Path(tmp.name), art_dir


def prune_orphans(mount: Path, log: LogFn | None = None) -> tuple[int, int]:
    """Borra los M4A de Music/F* que ya no referencia Locations.itdb.

    Cada sync con --replace deja los archivos del sync anterior en el disco:
    la base nueva no los conoce y ocupan espacio para siempre.
    """
    music = mount / "iPod_Control" / "Music"
    locations = (
        mount / "iPod_Control" / "iTunes" / "iTunes Library.itlp" / "Locations.itdb"
    )
    if not locations.is_file() or not music.is_dir():
        return 0, 0

    try:
        con = sqlite3.connect(f"file:{locations}?mode=ro", uri=True)
        with con:
            keep = {music / row[0] for row in con.execute("SELECT location FROM location")}
        con.close()
    except sqlite3.Error as exc:
        if log:
            log(f"No se pudo leer Locations.itdb ({exc}); no se limpian huérfanos")
        return 0, 0

    if not keep:
        return 0, 0

    removed = 0
    freed = 0
    for path in music.glob("F*/*"):
        if path.is_file() and path not in keep:
            freed += path.stat().st_size
            path.unlink(missing_ok=True)
            removed += 1
    if log and removed:
        log(f"Limpieza: {removed} archivos huérfanos borrados ({freed / 1024 / 1024:.1f} MB)")
    return removed, freed


COLLABS_ALBUM_LABEL = "Colaboraciones"


def relabel_unknown_album(mount: Path, log: LogFn | None = None) -> None:
    """Renombra el 'Unknown Album' que agrupa los alias de colaboración.

    Los alias van sin álbum para no duplicar el álbum real; libgpod los junta
    en un 'Unknown Album'. Library.itdb no lleva checksum (.cbk solo existe
    para Locations.itdb), así que se puede editar tras itdb_write.
    """
    library = (
        mount / "iPod_Control" / "iTunes" / "iTunes Library.itlp" / "Library.itdb"
    )
    if not library.is_file():
        return
    try:
        con = sqlite3.connect(str(library))
        with con:
            rows = con.execute(
                "UPDATE album SET name = ?, sort_name = ? WHERE name = 'Unknown Album'",
                (COLLABS_ALBUM_LABEL, COLLABS_ALBUM_LABEL),
            ).rowcount
            if rows:
                con.execute(
                    "UPDATE item SET album = ? "
                    "WHERE album_pid IN (SELECT pid FROM album WHERE name = ?)",
                    (COLLABS_ALBUM_LABEL, COLLABS_ALBUM_LABEL),
                )
        con.close()
        if rows and log:
            log(f"Álbum de alias renombrado a '{COLLABS_ALBUM_LABEL}'")
    except sqlite3.Error as exc:
        if log:
            log(f"No se pudo renombrar Unknown Album: {exc}")


def sync_folder(
    source: Path,
    playlist_name: str | None = None,
    replace: bool = False,
    cfg: dict | None = None,
    log: LogFn | None = None,
    collabs: str = "none",
) -> int:
    """`collabs='none'` (default) = una entrada por canción, sin duplicados en
    el menú Canciones del iPod Nano. `collabs='artists'` indexa cada colaboración
    bajo todos sus artistas creando alias virtuales.
    """
    cfg = cfg or load_config()
    mount = find_mount(cfg)
    if not mount:
        raise RuntimeError("iPod no montado")
    if not source.is_dir():
        raise RuntimeError(f"Carpeta fuente inexistente: {source}")

    if IS_MACOS:
        raise RuntimeError(
            "La sincronización directa con libgpod/libhashab solo funciona en Linux "
            "(Homebrew no distribuye libgpod ni libhashab para ARM64). "
            "En macOS usa esta app para preparar/descargar tu biblioteca y sincroniza "
            "desde Finder / Apple Music."
        )

    hashinfo = mount / "iPod_Control" / "Device" / "HashInfo"
    if not HASHAB_PATH.is_file() and not hashinfo.is_file():
        raise RuntimeError(
            "Falta libhashab: instálalo en Linux (Arch: paru -S libhashab-git). "
            "Sin él la base no se firma y el Nano 6G mostrará 0 canciones."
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
        playlist_name or source.name,
        "--device-name",
        cfg.get("device_playlist_name") or mount.name,
        "--collabs",
        collabs,
    ]
    if cfg.get("model"):
        cmd.extend(["--model", str(cfg["model"])])
    if cfg.get("firewire_guid"):
        cmd.extend(["--firewire-guid", str(cfg["firewire_guid"])])
    if cfg.get("serial"):
        cmd.extend(["--serial", str(cfg["serial"])])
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

    prune_orphans(mount, log=log)
    if collabs == "artists":
        relabel_unknown_album(mount, log=log)
    return returncode
