"""Descarga de audio AAC 256k con yt-dlp."""

from __future__ import annotations

import re
import subprocess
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
    for query in queries:
        if cancel_check and cancel_check():
            if log:
                log("Descarga cancelada")
            break
        if log:
            log(f"Buscando: {query}")

        outtmpl = str(output_dir / "%(title)s.%(ext)s")
        cmd = [
            "yt-dlp",
            "--extractor-args",
            "youtube:player_client=mweb",
            "--default-search",
            "ytsearch1",
            "-x",
            "--audio-format",
            "m4a",
            "--postprocessor-args",
            f"ExtractAudio:-c:a aac -b:a {bitrate}",
            "--embed-thumbnail",
            "--embed-metadata",
            "--no-playlist",
            "-o",
            outtmpl,
            query,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            ok += 1
            if log:
                log(f"OK: {query}")
        else:
            fail += 1
            err = (result.stderr or result.stdout or "").strip().splitlines()
            msg = err[-1] if err else "error desconocido"
            if log:
                log(f"FAIL: {query} → {msg}")
    return ok, fail
