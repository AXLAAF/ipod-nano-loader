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


def _itunes_query(term: str, timeout: float = 12.0) -> list[dict]:
    url = (
        f"https://itunes.apple.com/search?term={quote_plus(term)}"
        f"&media=music&entity=song&limit=10"
    )
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        return list(resp.json().get("results") or [])
    except Exception:
        return []


def _norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", s)
    s = re.sub(r"[^\w\sáéíóúüñ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _is_confident_match(meta: dict, want_title: str, want_artist: str) -> bool:
    """El resultado de iTunes debe coincidir con título Y artista del filename."""
    got_title = _norm(meta.get("trackName") or "")
    got_artist = _norm(meta.get("artistName") or "")
    wt = _norm(want_title)
    title_ok = bool(wt) and (wt in got_title or got_title in wt)

    artist_words = {w for w in _norm(want_artist).split() if len(w) > 2}
    artist_ok = (
        any(w in got_artist for w in artist_words) if artist_words else True
    )
    return title_ok and artist_ok


def search_itunes_confident(title: str, artist: str) -> dict | None:
    """Busca en iTunes y solo devuelve resultados que coincidan con título+artista."""
    queries = [f"{artist} {title}".strip()]
    simple = re.sub(r"\b(feat\.?|ft\.?|remix|&|,)\b", " ", queries[0], flags=re.I)
    simple = re.sub(r"\s+", " ", simple).strip()
    if simple.lower() != queries[0].lower():
        queries.append(simple)
    if title and title.lower() not in [q.lower() for q in queries]:
        queries.append(title)

    for q in queries:
        for meta in _itunes_query(q):
            if _is_confident_match(meta, title, artist):
                return meta
    return None


def artwork_url_hires(artwork_url: str, size: int = 600) -> str:
    # iTunes URLs end with 100x100bb.jpg etc.
    return re.sub(r"\d+x\d+bb", f"{size}x{size}bb", artwork_url)


def prepare_track(
    path: Path,
    force_artwork: bool = False,
    log: LogFn | None = None,
) -> bool:
    """El nombre de archivo manda: 'NN - Artista - Título.m4a' define los tags.

    iTunes API solo aporta álbum y portada cuando el resultado coincide de
    verdad con título+artista (evita tags de versiones equivocadas).
    """
    f_title, f_artist, _ = _guess_from_filename(path)
    title, artist, album = f_title, f_artist, ""
    art_url = None

    meta = search_itunes_confident(f_title, f_artist) if f_title else None
    if meta:
        # Usar la forma canónica de iTunes (mayúsculas, acentos correctos)
        title = meta.get("trackName") or f_title
        artist = meta.get("artistName") or f_artist
        album = meta.get("collectionName") or ""
        art_url = meta.get("artworkUrl100") or meta.get("artworkUrl60")
    elif log:
        log(f"Sin match confiable en iTunes: {path.name} (tags del filename)")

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
        cover = "portada 600×600" if art_url and need_art else "portada existente"
        log(f"OK: {path.name} → {artist} — {title} [{cover}]")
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
