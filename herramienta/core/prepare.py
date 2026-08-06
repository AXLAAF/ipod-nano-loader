"""Portadas oficiales de Deezer y etiquetado con AtomicParsley."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Callable

import requests

LogFn = Callable[[str], None]

ExportEntry = tuple[str, str]  # (artist, title) exactos de Apple Music

# Sesión única (keep-alive) y caché de álbumes: las pistas de un mismo álbum
# comparten albumartist/género, no hay que pedirlo a Deezer una vez por pista.
_SESSION = requests.Session()
_ALBUM_CACHE: dict[str, dict] = {}

_YT_JUNK = re.compile(
    r"(?i)("
    r"official(?:\s+(?:music\s+)?(?:video|audio|visualizer|lyric\s+video|loop))?|"
    r"(?:video|audio)\s+oficial|"
    r"visualizer|vizualizer|"
    r"360\s*°?\s*visualizer|"
    r"lyric\s+video|letra(?:\s*/\s*lyrics)?|lyrics|"
    r"music\s+video|videoclip(?:\s+oficial)?|"
    r"hq|hd|"
    r"revisitado|"
    r"soundtrack[^\)]*"
    r")"
)


def _strip_youtube_noise(stem: str) -> str:
    """Quita basura típica de títulos de YouTube del nombre de archivo."""
    s = stem
    s = re.sub(r"^\d+\s*[-.)]\s*", "", s)
    # Normaliza caracteres raros de YouTube (： ⧸ ＂ …)
    s = s.replace("：", ":").replace("⧸", "/").replace("＂", '"').replace("？", "?")
    s = s.replace("—", "-").replace("–", "-")

    def _drop_if_junk(match: re.Match[str]) -> str:
        return " " if _YT_JUNK.search(match.group(0)) else match.group(0)

    # "Artista - Título ｜ Álbum" → izquierda; "Artista ｜ Título (Video)" → une ambos.
    pipe_parts = re.split(r"\s*[|｜]\s*", s)
    if len(pipe_parts) >= 2:
        left, right = pipe_parts[0].strip(), pipe_parts[1].strip()
        right = re.sub(r"[\(（][^\)）]*[\)）]", _drop_if_junk, right)
        right = re.sub(r"\[[^\]]*\]", _drop_if_junk, right)
        right = re.sub(r"\s+", " ", right).strip(" -._")
        if " - " not in left and right:
            s = f"{left} - {right}"
        else:
            s = left
    else:
        s = pipe_parts[0]

    s = re.sub(r"[\(（][^\)）]*[\)）]", _drop_if_junk, s)
    s = re.sub(r"\[[^\]]*\]", _drop_if_junk, s)
    s = re.sub(r"(?i)\s*[-:]\s*official\s*$", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -–—._/")
    # Normaliza "x" de colaboración entre tokens (Artista x Artista), no toca feat.
    s = re.sub(r"(?i)\s+x\s+", " & ", s)
    return s


def _looks_like_artist_list(s: str) -> bool:
    """Lista de artistas (comas / &), no un título con '(feat. …)'."""
    if re.search(r"(?i)\b(ft|feat|featuring)\b", s):
        # "3 Am (feat. Na$ty V)" es título, no lista de artistas.
        if re.search(r"(?i)\([^)]*\b(?:ft|feat|featuring)\b", s):
            return False
        return True
    return bool(re.search(r",|&", s))


def _guess_from_filename(path: Path) -> tuple[str, str, str]:
    """Devuelve (title, artist, album)."""
    stem = _strip_youtube_noise(path.stem)
    parts = [p.strip() for p in re.split(r"\s+-\s+", stem) if p.strip()]
    if len(parts) >= 2:
        left, right = parts[0], " - ".join(parts[1:])
        # YouTube a veces pone "TÍTULO - Artista, Artista2"
        if _looks_like_artist_list(right) and not _looks_like_artist_list(left):
            return left, right, ""
        return right, left, ""
    return stem, "", ""


def safe_track_filename(artist: str, title: str, max_len: int = 160) -> str:
    name = f"{artist} - {title}".strip(" -")
    # FAT/iPod no permiten *; 'v***a' → 'vxxxa' (mejor que truncar a 'va').
    name = name.replace("*", "x")
    name = re.sub(r'[<>:"/\\|?]', "", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    return name or "track"


def _title_for_search(title: str) -> str:
    """Título limpio para queries (sin feat./remix ruidoso extremo)."""
    t = re.sub(r"(?i)\s*\((?:ft|feat|featuring)\.?\s*[^)]+\)", "", title)
    t = re.sub(r"(?i)\s+(?:ft|feat|featuring)\.?\s+.+$", "", t)
    return re.sub(r"\s+", " ", t).strip() or title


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


def _has_official_artwork(path: Path) -> bool:
    """Portada Deezer optimizada = JPEG cuadrado 240×240 (no thumbnail 16:9)."""
    from .library_check import is_official_cover

    return is_official_cover(path)


def _read_tags(path: Path) -> dict[str, str]:
    """Tags actuales del archivo (claves en minúsculas) vía ffprobe."""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
        capture_output=True,
        text=True,
    )
    try:
        fmt = json.loads(result.stdout or "{}").get("format", {})
    except json.JSONDecodeError:
        return {}
    return {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}


def _already_prepared(tags: dict[str, str], title: str, artist: str) -> bool:
    """True si el archivo ya tiene todo lo que produce esta etapa (sin portada)."""
    if (tags.get("title") or "").strip() != title:
        return False
    if (tags.get("artist") or "").strip() != artist:
        return False
    genre = (tags.get("genre") or "").strip()
    # 'Music' es el género basura que deja yt-dlp/YouTube.
    if not genre or genre.lower() == "music":
        return False
    if not (tags.get("album") or "").strip():
        return False
    if not (tags.get("album_artist") or tags.get("albumartist") or "").strip():
        return False
    return True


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


def split_artists(artist: str) -> list[str]:
    """Separa créditos en artistas individuales.

    Parte en ',' y ' & '. No parte en ' Y ' para no romper nombres como
    'Jowell Y Randy'.
    """
    if not artist:
        return []
    parts = re.split(r"\s*,\s*|\s+&\s+", artist)
    seen: set[str] = set()
    out: list[str] = []
    for part in parts:
        name = part.strip()
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def _first_artist(artist: str) -> str:
    parts = split_artists(artist)
    return parts[0] if parts else ""


def _pick_genre(genres: list[str]) -> str:
    """Prefiere un género concreto (Reggaetón) frente a genéricos (Latino)."""
    if not genres:
        return ""
    preferred = ("reggaetón", "reggaeton", "latin urban", "trap", "hip hop", "pop")
    lower = [g.casefold() for g in genres]
    for want in preferred:
        for i, g in enumerate(lower):
            if want in g:
                return genres[i]
    return genres[0]


def _deezer_query(q: str, timeout: float = 12.0) -> list[dict]:
    try:
        resp = _SESSION.get(
            "https://api.deezer.com/search",
            params={"q": q, "limit": 10},
            timeout=timeout,
        )
        resp.raise_for_status()
        return list(resp.json().get("data") or [])
    except Exception:
        return []


def _deezer_album_extras(album_id: int | str, timeout: float = 12.0) -> dict:
    """Álbum artist + géneros desde /album/{id} (con caché por álbum)."""
    key = str(album_id)
    if key in _ALBUM_CACHE:
        return _ALBUM_CACHE[key]
    try:
        resp = _SESSION.get(
            f"https://api.deezer.com/album/{album_id}", timeout=timeout
        )
        resp.raise_for_status()
        data = resp.json() or {}
        genres = [
            g.get("name") or ""
            for g in (data.get("genres") or {}).get("data") or []
            if g.get("name")
        ]
        extras = {
            "albumArtist": (data.get("artist") or {}).get("name") or "",
            "genre": _pick_genre(genres),
        }
    except Exception:
        return {}
    _ALBUM_CACHE[key] = extras
    return extras


def _query_has_artist(q: str, artist: str) -> bool:
    """True si la query incluye algún token de artista (evita soft ciego por título)."""
    qn = _norm(q)
    for part in split_artists(artist) or [artist]:
        words = [w for w in _norm(part).split() if len(w) > 2]
        if words and any(w in qn for w in words):
            return True
        # Iniciales / nombres cortos tipo "obs", "yeyo"
        short = [w for w in _norm(part).split() if len(w) >= 2]
        if short and all(w in qn for w in short):
            return True
    return False


def search_official(
    title: str, artist: str, *, soft: bool = False
) -> dict | None:
    """Álbum, portada, albumartist y género desde Deezer.

    `soft=True`: acepta título fuerte aunque Deezer atribuya el track a un
    colectivo/sello distinto (p. ej. LA OBSESIÓN vs Yeyo & Doony Graff),
    siempre que la query haya incluido al artista pedido.
    """
    first = _first_artist(artist)
    title_q = _title_for_search(title)
    artists = split_artists(artist) or ([first] if first else [])

    queries: list[str] = []
    if first:
        queries.append(f'artist:"{first}" track:"{title_q}"')
        queries.append(f"{first} {title_q}")
    if artist and artist.casefold() != (first or "").casefold():
        queries.append(f"{artist} {title_q}")
    for a in artists[1:4]:
        queries.append(f"{a} {title_q}")
    queries.append(title_q)
    # Dedup preservando orden
    seen_q: set[str] = set()
    uniq_q: list[str] = []
    for q in queries:
        key = q.casefold()
        if q and key not in seen_q:
            seen_q.add(key)
            uniq_q.append(q)

    best: dict | None = None
    best_score = 0.0
    for q in uniq_q:
        for item in _deezer_query(q):
            album = item.get("album") or {}
            candidate = {
                "trackName": item.get("title") or "",
                "artistName": (item.get("artist") or {}).get("name") or "",
                "collectionName": album.get("title") or "",
                # cover_big es 500x500: suficiente para convertir a 240x240.
                "artworkUrl100": album.get("cover_big") or "",
                "albumId": album.get("id"),
            }
            score = _match_score(candidate, title, artist)
            if score == 0:
                tr = _title_related(title, candidate["trackName"])
                if tr < 2.5:
                    tr = _title_related(title_q, candidate["trackName"])
                # Soft: título OK solo si la query incluía al artista pedido
                # (colectivos tipo LA OBSESIÓN). Nunca soft con query solo-título
                # (evita 'Marroneo' → King Doudou u otros homónimos).
                if tr >= 2.5 and _query_has_artist(q, artist):
                    got_art = candidate.get("artistName") or ""
                    ov = max(
                        _artist_overlap(artist, got_art),
                        _artist_overlap(got_art, artist),
                    )
                    if ov >= 0.25 or tr >= 4.0 or soft:
                        score = 1.5 + tr * 0.25
            if score > best_score:
                best, best_score = candidate, score
        if best_score >= 3:
            break
    if not best or best_score <= 0:
        return None
    extras = _deezer_album_extras(best["albumId"]) if best.get("albumId") else {}
    best["albumArtist"] = extras.get("albumArtist") or first or best.get("artistName")
    best["genre"] = extras.get("genre") or ""
    return best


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


def _artist_overlap(a: str, b: str) -> float:
    wa = [w for w in _norm(a).split() if len(w) > 2]
    wb = _norm(b)
    if not wa:
        return 0.0
    return sum(1 for w in wa if w in wb) / len(wa)


def _title_related(a: str, b: str) -> float:
    """0 = no relacionado; ≥2 usable; 4 = exacto."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 4.0
    if len(na) >= 4 and (na in nb or nb in na):
        return 2.5
    wa, wb = set(na.split()), set(nb.split())
    if not wa or not wb:
        return 0.0
    overlap = len(wa & wb) / max(len(wa), len(wb))
    if overlap >= 0.7:
        return 2.0
    return 0.0


def find_in_export(
    entries: list[ExportEntry], f_artist: str, f_title: str
) -> ExportEntry | None:
    """Empareja filename (a menudo basura de YouTube) con el export TuneMyMusic."""
    candidates = [(f_artist, f_title), (f_title, f_artist)]  # a veces Título - Artista
    best: ExportEntry | None = None
    best_score = 0.0

    for guess_art, guess_tit in candidates:
        if not _norm(guess_tit) and not _norm(guess_art):
            continue
        for art, tit in entries:
            tscore = _title_related(guess_tit, tit)
            if tscore < 2.0:
                continue
            score = tscore
            if _norm(guess_art) and _norm(art):
                if _norm(guess_art) == _norm(art):
                    score += 2.0
                else:
                    ov = max(
                        _artist_overlap(guess_art, art), _artist_overlap(art, guess_art)
                    )
                    if ov < 0.35:
                        if tscore < 4.0:
                            continue
                    else:
                        score += ov
            if score > best_score:
                best, best_score = (art, tit), score

    return best if best_score >= 2.5 else None


def _ffmpeg_square_cover(source: Path, destination: Path) -> None:
    """Convierte cualquier imagen/video embebido a JPEG 240×240 sin metadata."""
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(source),
            "-vf",
            "scale=240:240:force_original_aspect_ratio=increase,crop=240:240",
            "-frames:v",
            "1",
            "-map_metadata",
            "-1",
            "-q:v",
            "4",
            str(destination),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not destination.is_file():
        raise RuntimeError(result.stderr.strip() or "ffmpeg no generó la portada")


def _download_optimized_cover(url: str, destination: Path) -> None:
    """Descarga desde Deezer y crea JPEG 240x240, calidad 85, sin metadata."""
    response = _SESSION.get(url, timeout=20)
    response.raise_for_status()
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as raw:
        raw.write(response.content)
        raw_path = Path(raw.name)
    try:
        _ffmpeg_square_cover(raw_path, destination)
    finally:
        raw_path.unlink(missing_ok=True)


def _optimize_embedded_cover(audio: Path, destination: Path) -> bool:
    """Extrae artwork del M4A y lo deja en 240×240. False si no hay cover."""
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as raw:
        raw_path = Path(raw.name)
    try:
        extract = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(audio),
                "-an",
                "-frames:v",
                "1",
                str(raw_path),
            ],
            capture_output=True,
            text=True,
        )
        if extract.returncode != 0 or not raw_path.is_file() or raw_path.stat().st_size < 100:
            return False
        _ffmpeg_square_cover(raw_path, destination)
        return destination.is_file()
    except Exception:
        return False
    finally:
        raw_path.unlink(missing_ok=True)


def prepare_track(
    path: Path,
    force_artwork: bool = False,
    log: LogFn | None = None,
    export_entries: list[ExportEntry] | None = None,
) -> bool:
    """Tags con nombres exactos de Apple Music.

    Fuente de verdad: el export de TuneMyMusic ('Artista - Título') si existe
    en la carpeta; si no, el nombre de archivo limpio. Deezer aporta álbum,
    albumartist, género y portada. Renombra el M4A a 'Artista - Título.m4a'.
    """
    work = path
    f_title, f_artist, _ = _guess_from_filename(work)
    from_export = False

    if export_entries:
        hit = find_in_export(export_entries, f_artist, f_title)
        if hit:
            f_artist, f_title = hit
            from_export = True
        elif log:
            log(f"No está en el export: {path.name} (guess: {f_artist} — {f_title})")

    # Sin 'Forzar': tags completos + portada Deezer 240×240. Si hay thumbnail
    # de YouTube (p. ej. 1280×720), hay que reemplazarla.
    if not force_artwork:
        current = _read_tags(work)
        if _already_prepared(current, f_title, f_artist) and _has_official_artwork(work):
            target_name = safe_track_filename(f_artist, f_title) + work.suffix.lower()
            if work.name != target_name:
                target = _unique_path(work.with_name(target_name))
                if target != work:
                    work.rename(target)
                    if log:
                        log(f"YA PREPARADO: {path.name} → {target.name}")
                    return True
            if log:
                log(f"YA PREPARADO: {work.name}")
            return True
        if _has_artwork(work) and not _has_official_artwork(work) and log:
            log(f"Portada no oficial (YouTube/otra) → Deezer: {path.name}")

    title, artist, album = f_title, f_artist, ""
    albumartist = ""
    genre = ""
    art_url = None
    cover_source = ""

    # Tags de título/artista: export/filename. Deezer: álbum, albumartist, género, portada.
    meta = search_official(f_title, f_artist) if f_title else None
    # Si el nombre venía al revés (Título - Artista) y falló, reintentar intercambiando.
    if not meta and f_title and f_artist:
        meta = search_official(f_artist, f_title)
        if meta:
            f_title, f_artist = f_artist, f_title
            title, artist = f_title, f_artist
    # Soft: colectivos Deezer (LA OBSESIÓN, etc.) o export confirmado.
    if not meta and f_title:
        meta = search_official(f_title, f_artist, soft=True)
    if meta:
        album = meta.get("collectionName") or ""
        albumartist = meta.get("albumArtist") or _first_artist(artist)
        genre = meta.get("genre") or ""
        art_url = meta.get("artworkUrl100") or meta.get("artworkUrl60")
        cover_source = "Deezer"

    # No dejar el género basura de YouTube/yt-dlp si Deezer no devolvió uno.
    current_genre = (_read_tags(work).get("genre") or "").strip()
    if not genre:
        if current_genre and current_genre.lower() != "music":
            genre = current_genre
        else:
            genre = "Latino"
    if not album:
        album = title
    if not albumartist:
        albumartist = _first_artist(artist) or artist

    need_art = force_artwork or not _has_official_artwork(work)
    art_path: Path | None = None

    if need_art and art_url:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            art_path = Path(tmp.name)
        try:
            _download_optimized_cover(art_url, art_path)
        except Exception as exc:
            if log:
                log(f"No se pudo descargar portada Deezer: {exc}")
            art_path.unlink(missing_ok=True)
            art_path = None
            art_url = None

    # Fallback: underground a menudo no está en Deezer → miniatura embebida a 240×240.
    if need_art and art_path is None:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            art_path = Path(tmp.name)
        if _optimize_embedded_cover(work, art_path):
            cover_source = "embebida→240×240"
            if log and not meta:
                log(
                    f"Sin Deezer; portada embebida optimizada: {path.name} "
                    f"({artist} — {title})"
                )
        else:
            art_path.unlink(missing_ok=True)
            art_path = None
            if log:
                log(
                    f"FAIL sin portada (ni Deezer ni embebida): {path.name} "
                    f"({artist} — {title})"
                )
            return False

    cmd = [_atomicparsley_bin(), str(work), "--overWrite"]
    if title:
        cmd += ["--title", title]
    if artist:
        # Crédito completo en el archivo; el sync lo parte en artistas individuales.
        cmd += ["--artist", artist]
    if album:
        cmd += ["--album", album]
    if albumartist:
        # Unifica álbumes en el iPod (p. ej. un solo YHLQMDLG bajo Bad Bunny).
        cmd += ["--albumArtist", albumartist]
    if genre:
        cmd += ["--genre", genre]
    if art_path and art_path.is_file():
        # Garantiza una sola portada y elimina cualquier thumbnail de YouTube.
        cmd += ["--artwork", "REMOVE_ALL", "--artwork", str(art_path)]

    if len(cmd) == 3:
        if log:
            log(f"Nada que etiquetar: {work.name}")
        return True

    result = subprocess.run(cmd, capture_output=True, text=True)
    if art_path and art_path.exists():
        art_path.unlink(missing_ok=True)

    if result.returncode != 0:
        if log:
            log(f"FAIL tags {work.name}: {(result.stderr or result.stdout).strip()}")
        return False

    # Nombre limpio para el próximo prepare/sync (sin basura de YouTube).
    target_name = safe_track_filename(artist, title) + work.suffix.lower()
    final = work
    if work.name != target_name:
        target = _unique_path(work.with_name(target_name))
        if target != work:
            work.rename(target)
            final = target

    if log:
        if cover_source == "Deezer" and need_art:
            cover = "Deezer 240×240 optimizada"
        elif cover_source.startswith("embebida"):
            cover = "embebida 240×240 (sin Deezer)"
        else:
            cover = "portada existente"
        arts = " · ".join(split_artists(artist)) or artist
        rename_note = f" → {final.name}" if final.name != path.name else ""
        log(
            f"OK: {path.name}{rename_note} → {arts} — {title} "
            f"[álbum={album or '?'} / albumartist={albumartist or '?'} / "
            f"género={genre or '?'} / {cover}]"
        )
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
