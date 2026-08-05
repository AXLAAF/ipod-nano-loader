"""Portadas oficiales (iTunes API) y etiquetado con AtomicParsley."""

from __future__ import annotations

import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus
from urllib.request import urlretrieve

import requests

LogFn = Callable[[str], None]

ExportEntry = tuple[str, str]  # (artist, title) exactos de Apple Music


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
    """minúsculas + sin acentos + sin paréntesis/puntuación (DÁKITI == Dakiti)."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_full(s: str) -> str:
    """Como _norm pero conservando el contenido de paréntesis (Remix, etc.)."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _match_score(meta: dict, want_title: str, want_artist: str) -> float:
    """0 = rechazado. Exige título coincidente y solapamiento fuerte de artistas
    en al menos una dirección (evita 'Yostin Mora' para 'Mora & JHAYCO')."""
    got_title = _norm(meta.get("trackName") or "")
    got_artist = _norm(meta.get("artistName") or "")
    wt = _norm(want_title)
    if not wt or not (wt in got_title or got_title in wt):
        return 0.0

    want_words = [w for w in _norm(want_artist).split() if len(w) > 2]
    got_words = [w for w in got_artist.split() if len(w) > 2]
    if not want_words or not got_words:
        return 0.0

    want_hits = sum(1 for w in want_words if w in got_artist) / len(want_words)
    got_hits = sum(1 for w in got_words if w in _norm(want_artist)) / len(got_words)
    if max(want_hits, got_hits) < 0.6:
        return 0.0

    score = 1.0 + want_hits + got_hits
    # Bonus si el título completo (con Remix/paréntesis) coincide exacto
    if _norm_full(meta.get("trackName") or "") == _norm_full(want_title):
        score += 1.0
    return score


def _first_artist(artist: str) -> str:
    return re.split(r"\s*[,&]\s*|\s+y\s+", artist)[0].strip() if artist else ""


def search_itunes_confident(title: str, artist: str) -> dict | None:
    """Busca en iTunes y devuelve el mejor resultado que coincida título+artista."""
    first_artist = _first_artist(artist)
    raw_queries = [f"{artist} {title}", f"{first_artist} {title}", title]
    queries: list[str] = []
    for q in raw_queries:
        q = re.sub(r"\b(feat\.?|ft\.?)\b", " ", q, flags=re.I)
        q = re.sub(r"[&,]", " ", q)
        q = re.sub(r"\s+", " ", q).strip()
        if q and q.lower() not in [x.lower() for x in queries]:
            queries.append(q)

    best: dict | None = None
    best_score = 0.0
    for q in queries:
        for meta in _itunes_query(q):
            score = _match_score(meta, title, artist)
            if score > best_score:
                best, best_score = meta, score
    return best if best_score > 0 else None


def _deezer_query(q: str, timeout: float = 12.0) -> list[dict]:
    try:
        resp = requests.get(
            "https://api.deezer.com/search",
            params={"q": q, "limit": 10},
            timeout=timeout,
        )
        resp.raise_for_status()
        return list(resp.json().get("data") or [])
    except Exception:
        return []


def search_official(title: str, artist: str) -> dict | None:
    """Álbum + portada oficial del track.

    1) iTunes Search API (solo cubre la iTunes Store: sellos como Rimas /
       Bad Bunny no aparecen ahí).
    2) Deezer API (catálogo completo, misma portada oficial del álbum,
       cover_xl 1000×1000) con la misma validación estricta.
    """
    meta = search_itunes_confident(title, artist)
    if meta:
        return meta

    first = _first_artist(artist)
    queries = [f'artist:"{first}" track:"{title}"', f"{first} {title}"]
    if artist.lower() != first.lower():
        queries.append(f"{artist} {title}")

    best: dict | None = None
    best_score = 0.0
    for q in queries:
        for item in _deezer_query(q):
            album = item.get("album") or {}
            candidate = {
                "trackName": item.get("title") or "",
                "artistName": (item.get("artist") or {}).get("name") or "",
                "collectionName": album.get("title") or "",
                "artworkUrl100": album.get("cover_xl") or album.get("cover_big") or "",
            }
            score = _match_score(candidate, title, artist)
            if score > best_score:
                best, best_score = candidate, score
        if best_score >= 3:
            break
    return best if best_score > 0 else None


def load_export(folder: Path) -> list[ExportEntry]:
    """Carga exports de TuneMyMusic (líneas 'Artista - Título') de la carpeta."""
    entries: list[ExportEntry] = []
    for txt in sorted(folder.glob("*.txt")):
        for line in txt.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            line = line.strip()
            if not line or " - " not in line:
                continue
            art, _, tit = line.partition(" - ")
            if art.strip() and tit.strip():
                entries.append((art.strip(), tit.strip()))
    return entries


def find_in_export(
    entries: list[ExportEntry], f_artist: str, f_title: str
) -> ExportEntry | None:
    """Empareja el (artista, título) del filename con la entrada exacta del export."""
    na, nt = _norm(f_artist), _norm(f_title)
    for art, tit in entries:
        if _norm(art) == na and _norm(tit) == nt:
            return art, tit
    for art, tit in entries:
        if _norm(tit) == nt:
            return art, tit
    return None


def artwork_url_hires(artwork_url: str, size: int = 600) -> str:
    # iTunes: ...100x100bb.jpg → 600x600bb.jpg; URLs de Deezer pasan intactas.
    return re.sub(r"\d+x\d+bb", f"{size}x{size}bb", artwork_url)


def prepare_track(
    path: Path,
    force_artwork: bool = False,
    log: LogFn | None = None,
    export_entries: list[ExportEntry] | None = None,
) -> bool:
    """Tags con nombres exactos de Apple Music.

    Fuente de verdad: el export de TuneMyMusic ('Artista - Título') si existe
    en la carpeta; si no, el nombre de archivo 'NN - Artista - Título.m4a'.
    iTunes API aporta álbum y portada oficial solo con match confiable.
    """
    f_title, f_artist, _ = _guess_from_filename(path)

    if export_entries:
        hit = find_in_export(export_entries, f_artist, f_title)
        if hit:
            f_artist, f_title = hit
        elif log:
            log(f"No está en el export: {path.name}")

    title, artist, album = f_title, f_artist, ""
    art_url = None

    # Los tags SIEMPRE salen del export/filename (nombres exactos de Apple Music);
    # el servicio solo aporta álbum y portada oficial.
    meta = search_official(f_title, f_artist) if f_title else None
    if meta:
        album = meta.get("collectionName") or ""
        art_url = meta.get("artworkUrl100") or meta.get("artworkUrl60")
    elif log:
        log(f"Sin portada oficial encontrada: {path.name} (conserva la actual)")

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
    entries = load_export(folder)
    if log and entries:
        log(f"Export TuneMyMusic detectado: {len(entries)} entradas (fuente de verdad)")
    ok = fail = 0
    for path in files:
        if cancel_check and cancel_check():
            break
        if prepare_track(
            path, force_artwork=force_artwork, log=log, export_entries=entries
        ):
            ok += 1
        else:
            fail += 1
    return ok, fail
