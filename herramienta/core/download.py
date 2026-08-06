"""Descarga de audio AAC 256k con yt-dlp."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Callable, Iterable

from .config import load_config

LogFn = Callable[[str], None]


def parse_song_list(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Strip simple numbering: "01 - Artist - Title" stays as search query
        lines.append(line)
    return lines


def load_list_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix.lower() == ".xspf":
        # Extract <title> entries that look like tracks, fallback to locations
        titles = re.findall(r"<title>(.*?)</title>", text, flags=re.I | re.S)
        # First title is often playlist name
        cleaned = [t.strip() for t in titles[1:] if t.strip()]
        if cleaned:
            return cleaned
        locs = re.findall(r"<location>(.*?)</location>", text, flags=re.I | re.S)
        return [l.strip() for l in locs if l.strip()]
    return parse_song_list(text)


def safe_filename(query: str, max_len: int = 160) -> str:
    """Nombre de archivo limpio a partir de 'Artista - Título'."""
    name = query.strip()
    name = re.sub(r'[<>:"/\\|?*]', "", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    return name or "track"


def _unique_path(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    n = 2
    while True:
        candidate = dest.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def _newest_m4a(folder: Path, since: float) -> Path | None:
    newest: Path | None = None
    newest_mtime = since - 0.001
    for path in folder.glob("*.m4a"):
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime >= newest_mtime:
            newest = path
            newest_mtime = mtime
    for path in folder.glob("*.M4A"):
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime >= newest_mtime:
            newest = path
            newest_mtime = mtime
    return newest


def download_songs(
    queries: Iterable[str],
    output_dir: Path,
    bitrate: str | None = None,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[int, int]:
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    output_dir.mkdir(parents=True, exist_ok=True)

    ok = 0
    fail = 0
    skipped = 0
    for query in queries:
        if cancel_check and cancel_check():
            if log:
                log("Descarga cancelada")
            break

        target = output_dir / f"{safe_filename(query)}.m4a"
        if target.is_file() and target.stat().st_size > 50_000:
            skipped += 1
            ok += 1
            if log:
                log(f"YA EXISTE: {target.name}")
            continue

        if log:
            log(f"Buscando: {query}")

        # Plantilla temporal: luego renombramos con el query (Artista - Título),
        # no con el título basura de YouTube.
        stamp = int(time.time() * 1000) % 10_000_000
        outtmpl = str(output_dir / f".dl_{stamp}_%(id)s.%(ext)s")
        before = time.time()
        # Formatos flexibles: evita "Requested format is not available".
        cmd = [
            "yt-dlp",
            "--extractor-args",
            "youtube:player_client=mweb,android,web",
            "--default-search",
            "ytsearch1",
            "-f",
            "bestaudio/best",
            "-x",
            "--audio-format",
            "m4a",
            "--postprocessor-args",
            f"ExtractAudio:-c:a aac -b:a {bitrate}",
            "--embed-thumbnail",
            "--embed-metadata",
            "--no-playlist",
            "--print",
            "after_move:filepath",
            "-o",
            outtmpl,
            query,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            downloaded: Path | None = None
            for line in reversed((result.stdout or "").splitlines()):
                line = line.strip()
                if line and Path(line).is_file():
                    downloaded = Path(line)
                    break
            if downloaded is None:
                downloaded = _newest_m4a(output_dir, before)

            if downloaded and downloaded.is_file():
                final = _unique_path(target) if target.exists() else target
                if downloaded.resolve() != final.resolve():
                    downloaded.rename(final)
                if log:
                    log(f"OK: {query} → {final.name}")
            else:
                if log:
                    log(f"OK: {query} (sin renombrar: no se halló el M4A)")
            ok += 1
        else:
            fail += 1
            err = (result.stderr or result.stdout or "").strip().splitlines()
            msg = err[-1] if err else "error desconocido"
            if log:
                log(f"FAIL: {query} → {msg}")
    if log and skipped:
        log(f"Omitidas (ya existían): {skipped}")
    return ok, fail
