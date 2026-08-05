"""Portadas oficiales (iTunes API) y etiquetado con AtomicParsley."""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus
from urllib.request import urlretrieve

import requests

LogFn = Callable[[str], None]


def _guess_from_filename(path: Path) -> tuple[str, str, str]:
    stem = path.stem
    # Strip leading track numbers: "01 - Artist - Title"
    stem = re.sub(r"^\d+\s*[-.)]\s*", "", stem)
    parts = [p.strip() for p in re.split(r"\s+-\s+", stem) if p.strip()]
    if len(parts) >= 2:
        artist, title = parts[0], parts[-1]
        album = ""
        return title, artist, album
    return stem, "", ""


def _atomicparsley_bin() -> str:
    from shutil import which

    return which("atomicparsley") or which("AtomicParsley") or "atomicparsley"


def _has_artwork(path: Path) -> bool:
    result = subprocess.run(
        [_atomicparsley_bin(), str(path), "-t"],
        capture_output=True,
        text=True,
    )
    text = (result.stdout or "") + (result.stderr or "")
    return "covr" in text.lower() or "cover art" in text.lower() or "artwork" in text.lower()


def search_itunes_artwork(term: str, timeout: float = 12.0) -> dict | None:
    def _query(q: str) -> list[dict]:
        url = (
            f"https://itunes.apple.com/search?term={quote_plus(q)}"
            f"&media=music&entity=song&limit=8"
        )
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        return list(resp.json().get("results") or [])

    def _best(results: list[dict], prefer_title: str | None) -> dict | None:
        if not results:
            return None
        if prefer_title:
            pref = prefer_title.lower().strip()
            for r in results:
                name = (r.get("trackName") or "").lower()
                if pref and (pref in name or name in pref):
                    return r
        return results[0]

    # Prefer last token as title hint when "Artist Title"
    parts = term.rsplit(" ", 1)
    title_hint = parts[-1] if len(parts) == 2 and len(parts[-1]) >= 2 else None

    try:
        hit = _best(_query(term), title_hint)
        if hit:
            return hit
    except Exception:
        pass

    simple = re.sub(r"\([^)]*\)", "", term)
    simple = re.sub(r"\b(feat\.?|ft\.?|remix|&)\b", " ", simple, flags=re.I)
    simple = re.sub(r"\s+", " ", simple).strip(" -")
    if simple and simple.lower() != term.lower():
        try:
            return _best(_query(simple), title_hint)
        except Exception:
            return None
    return None


def artwork_url_hires(artwork_url: str, size: int = 600) -> str:
    # iTunes URLs end with 100x100bb.jpg etc.
    return re.sub(r"\d+x\d+bb", f"{size}x{size}bb", artwork_url)


def prepare_track(
    path: Path,
    force_artwork: bool = False,
    log: LogFn | None = None,
) -> bool:
    title, artist, album = _guess_from_filename(path)
    search_term = " ".join(x for x in (artist, title) if x) or path.stem
    meta = search_itunes_artwork(search_term)

    if meta:
        title = meta.get("trackName") or title
        artist = meta.get("artistName") or artist
        album = meta.get("collectionName") or album
        art_url = meta.get("artworkUrl100") or meta.get("artworkUrl60")
    else:
        art_url = None
        if log:
            log(f"Sin resultado iTunes para: {path.name}")

    has_art = _has_artwork(path)
    need_art = force_artwork or not has_art
    art_path: Path | None = None

    if need_art and art_url:
        hires = artwork_url_hires(art_url, 600)
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            art_path = Path(tmp.name)
        try:
            urlretrieve(hires, str(art_path))
        except Exception as exc:
            if log:
                log(f"No se pudo descargar portada: {exc}")
            art_path = None

    # Nothing useful to do
    if not title and not artist and not album and not (art_path and art_path.is_file()):
        if log:
            log(f"Nada que etiquetar: {path.name}")
        return True

    # Already tagged + artwork and no new art → skip rewrite
    if has_art and not force_artwork and not (art_path and art_path.is_file()) and meta is None:
        if log:
            log(f"Skip (ya tiene artwork, sin meta iTunes): {path.name}")
        return True

    cmd = [_atomicparsley_bin(), str(path), "--overWrite"]
    if title:
        cmd += ["--title", title]
    if artist:
        cmd += ["--artist", artist]
    if album:
        cmd += ["--album", album]
    if art_path and art_path.is_file():
        cmd += ["--artwork", str(art_path)]

    if len(cmd) == 3:
        if log:
            log(f"Nada que etiquetar: {path.name}")
        return True

    result = subprocess.run(cmd, capture_output=True, text=True)
    if art_path and art_path.exists():
        art_path.unlink(missing_ok=True)

    if result.returncode != 0:
        if log:
            log(f"FAIL tags {path.name}: {(result.stderr or result.stdout).strip()}")
        return False
    if log:
        log(f"OK tags: {path.name} → {artist} — {title}")
    return True


def prepare_folder(
    folder: Path,
    force_artwork: bool = False,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[int, int]:
    files = sorted(folder.glob("*.m4a")) + sorted(folder.glob("*.M4A"))
    ok = fail = 0
    for path in files:
        if cancel_check and cancel_check():
            break
        if prepare_track(path, force_artwork=force_artwork, log=log):
            ok += 1
        else:
            fail += 1
    return ok, fail
