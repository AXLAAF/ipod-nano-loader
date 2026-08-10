"""Descarga de álbumes completos desde una lista 'Artista - Álbum'."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from .download import download_songs, find_existing_m4a, safe_filename
from .prepare import (
    _SESSION,
    _atomicparsley_bin,
    _download_optimized_cover,
    _first_artist,
    _norm,
    _norm_full,
    _pick_genre,
    safe_track_filename,
    split_artists,
)

LogFn = Callable[[str], None]

AlbumEntry = tuple[str, str]  # (artist, album)


def parse_album_list(text: str) -> list[AlbumEntry]:
    """Líneas 'Artista - Álbum' (primer ' - ' separa artista)."""
    out: list[AlbumEntry] = []
    text = text.lstrip("\ufeff")
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if " - " not in line:
            continue
        artist, _, album = line.partition(" - ")
        artist, album = artist.strip(), album.strip()
        if artist and album:
            out.append((artist, album))
    return out


def load_album_list_file(path: Path) -> list[AlbumEntry]:
    return parse_album_list(path.read_text(encoding="utf-8-sig", errors="ignore"))


def album_folder_name(artist: str, album: str, max_len: int = 120) -> str:
    return safe_filename(f"{artist} - {album}", max_len=max_len)


def _album_match_score(candidate: dict, want_artist: str, want_album: str) -> float:
    got_album = _norm(candidate.get("title") or "")
    got_artist = _norm((candidate.get("artist") or {}).get("name") or "")
    wa = _norm(want_album)
    wart = _norm(want_artist)
    if not wa or not got_album:
        return 0.0
    # Título de álbum debe solapar fuerte
    if not (wa in got_album or got_album in wa or _token_overlap(wa, got_album) >= 0.7):
        return 0.0
    # Artista
    art_ov = max(
        _token_overlap(wart, got_artist),
        _token_overlap(got_artist, wart),
    )
    # Algunos créditos vienen como "Charli XCX" vs "Charli xcx"
    if art_ov < 0.35 and not any(
        _norm(a) in got_artist for a in split_artists(want_artist) if len(_norm(a)) > 2
    ):
        # Soft: si el álbum es muy exacto, aceptar
        if wa != got_album and _token_overlap(wa, got_album) < 0.9:
            return 0.0
        art_ov = 0.3
    score = 1.0 + _token_overlap(wa, got_album) + art_ov
    if wa == got_album:
        score += 1.5
    if wart == got_artist:
        score += 1.0
    # Preferir álbum completo frente a singles cuando el pedido no dice Single
    rec = (candidate.get("record_type") or "").lower()
    if "single" in _norm(want_album) and rec == "single":
        score += 0.4
    if "single" not in _norm(want_album) and rec == "album":
        score += 0.3
    if "ep" in _norm(want_album) and rec == "ep":
        score += 0.3
    # "Vol. 1 & 2" no debe caer en solo Vol. 1 o Vol. 2
    want_full = _norm_full(want_album)
    got_full = _norm_full(candidate.get("title") or "")
    want_has_both = _want_combined_vols(want_album)
    got_only_one = bool(
        re.search(r"vol\.?\s*[12]\b", got_full)
        and not re.search(r"vol\.?\s*1\s+2\b", got_full)
    )
    if want_has_both and got_only_one:
        score -= 1.5
    nb = int(candidate.get("nb_tracks") or 0)
    if want_has_both and nb >= 8:
        score += 0.8
    return score


def _token_overlap(a: str, b: str) -> float:
    aw = [w for w in a.split() if len(w) > 1]
    if not aw:
        return 0.0
    return sum(1 for w in aw if w in b) / len(aw)


def _want_combined_vols(album: str) -> bool:
    # _norm borra paréntesis; _norm_full convierte '&' en espacio → "vol 1 2".
    n = _norm_full(album)
    raw = album.casefold()
    return bool(
        re.search(r"vol\.?\s*1\s*&\s*2", raw)
        or re.search(r"vol\.?\s*1\s+and\s+2", n)
        or re.search(r"vol\.?\s*1\s+y\s+2", n)
        or re.search(r"vol\.?\s*1\s+2\b", n)
    )


def _album_detail(album_id: int | str) -> dict:
    try:
        resp = _SESSION.get(f"https://api.deezer.com/album/{album_id}", timeout=15)
        resp.raise_for_status()
        return resp.json() or {}
    except Exception:
        return {}


def _meta_from_deezer_album(
    detail: dict,
    *,
    fallback_artist: str,
    fallback_title: str,
    tracks: list[dict] | None = None,
    score: float = 0.0,
) -> dict:
    album_id = detail.get("id")
    tr = tracks if tracks is not None else _fetch_album_tracks(album_id)
    genres = [
        g.get("name") or ""
        for g in (detail.get("genres") or {}).get("data") or []
        if g.get("name")
    ]
    return {
        "id": album_id,
        "title": detail.get("title") or fallback_title,
        "artist": (detail.get("artist") or {}).get("name") or fallback_artist,
        "albumArtist": (detail.get("artist") or {}).get("name")
        or _first_artist(fallback_artist)
        or fallback_artist,
        "genre": _pick_genre(genres),
        "cover": detail.get("cover_big") or "",
        "nb_tracks": detail.get("nb_tracks") or len(tr),
        "record_type": detail.get("record_type") or "",
        "tracks": tr,
        "score": score,
    }


def _search_combined_vols(artist: str, album: str) -> dict | None:
    """Si Deezer no tiene 'Vol. 1 & 2', junta Vol. 1 + Vol. 2 en un meta."""
    base = re.sub(
        r"(?i)\s*\(?\s*vol\.?\s*1\s*&\s*2\s*\)?\s*",
        " ",
        album,
    )
    base = re.sub(r"\s+", " ", base).strip(" -")
    if not base:
        base = album
    m1 = search_deezer_album(artist, f"{base} (Vol. 1)", _allow_combined=False)
    if not m1:
        m1 = search_deezer_album(artist, f"{base} (VOL. 1)", _allow_combined=False)
    m2 = search_deezer_album(artist, f"{base} (Vol. 2)", _allow_combined=False)
    if not m2:
        m2 = search_deezer_album(artist, f"{base} (VOL. 2)", _allow_combined=False)
    if not m1 or not m2:
        return None
    tracks: list[dict] = []
    n = 1
    for src in (m1, m2):
        for t in src.get("tracks") or []:
            tracks.append({**t, "number": n, "disk": 1})
            n += 1
    return {
        "id": m1.get("id"),
        "title": album,
        "artist": m1.get("artist") or artist,
        "albumArtist": m1.get("albumArtist") or artist,
        "genre": m1.get("genre") or m2.get("genre") or "",
        "cover": m1.get("cover") or m2.get("cover") or "",
        "nb_tracks": len(tracks),
        "record_type": "album",
        "tracks": tracks,
        "score": 4.0,
        "combined_from": [m1.get("id"), m2.get("id")],
    }


def search_deezer_album(
    artist: str, album: str, *, _allow_combined: bool = True
) -> dict | None:
    """Busca el álbum en Deezer. Devuelve meta + tracks ordenados."""
    if _allow_combined and _want_combined_vols(album):
        combined = _search_combined_vols(artist, album)
        if combined:
            return combined

    first = _first_artist(artist)
    queries = [
        f'artist:"{first}" album:"{album}"',
        f"{first} {album}",
        f"{artist} {album}",
        album,
    ]
    # Quitar sufijos tipo "- EP" / "- Single" para ampliar búsqueda
    soft_album = re.sub(r"(?i)\s*-\s*(ep|single)\s*$", "", album).strip()
    if soft_album and soft_album != album:
        queries.insert(1, f'artist:"{first}" album:"{soft_album}"')
        queries.insert(2, f"{first} {soft_album}")

    seen_q: set[str] = set()
    best: dict | None = None
    best_score = 0.0
    for q in queries:
        key = q.casefold()
        if not q or key in seen_q:
            continue
        seen_q.add(key)
        try:
            resp = _SESSION.get(
                "https://api.deezer.com/search/album",
                params={"q": q, "limit": 12},
                timeout=15,
            )
            resp.raise_for_status()
            items = list(resp.json().get("data") or [])
        except Exception:
            items = []
        for item in items:
            score = _album_match_score(item, artist, album)
            if score > best_score:
                best, best_score = item, score
        if best_score >= 3.2:
            break

    if not best or best_score <= 0:
        return None

    album_id = best.get("id")
    if not album_id:
        return None

    detail = _album_detail(album_id) or dict(best)
    meta = _meta_from_deezer_album(
        detail,
        fallback_artist=artist,
        fallback_title=album,
        score=best_score,
    )
    # Si pedían single y Deezer devolvió el álbum largo, ok; al revés también.
    return meta


def _fetch_album_tracks(album_id: int | str) -> list[dict]:
    tracks: list[dict] = []
    url: str | None = f"https://api.deezer.com/album/{album_id}/tracks"
    while url:
        try:
            resp = _SESSION.get(url, params={"limit": 100}, timeout=15)
            resp.raise_for_status()
            data = resp.json() or {}
        except Exception:
            break
        for item in data.get("data") or []:
            tracks.append(
                {
                    "number": int(item.get("track_position") or len(tracks) + 1),
                    "disk": int(item.get("disk_number") or 1),
                    "title": (item.get("title") or "").strip(),
                    "artist": (item.get("artist") or {}).get("name") or "",
                    "duration": int(item.get("duration") or 0),
                }
            )
        url = data.get("next")
    tracks.sort(key=lambda t: (t["disk"], t["number"]))
    return tracks


def _write_album_meta(folder: Path, meta: dict) -> None:
    payload = {
        "id": meta.get("id"),
        "title": meta.get("title"),
        "artist": meta.get("artist"),
        "albumArtist": meta.get("albumArtist"),
        "genre": meta.get("genre"),
        "cover": meta.get("cover"),
        "nb_tracks": meta.get("nb_tracks"),
        "record_type": meta.get("record_type"),
        "tracks": meta.get("tracks") or [],
    }
    (folder / "album.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _tag_album_track(
    path: Path,
    *,
    title: str,
    artist: str,
    album: str,
    albumartist: str,
    genre: str,
    track_nr: int,
    track_total: int,
    cover_path: Path | None,
) -> bool:
    cmd = [_atomicparsley_bin(), str(path), "--overWrite"]
    if title:
        cmd += ["--title", title]
    if artist:
        cmd += ["--artist", artist]
    if album:
        cmd += ["--album", album]
    if albumartist:
        cmd += ["--albumArtist", albumartist]
    if genre:
        cmd += ["--genre", genre]
    if track_nr > 0:
        # AtomicParsley acepta "n" o "n/total"
        track_arg = f"{track_nr}/{track_total}" if track_total > 0 else str(track_nr)
        cmd += ["--tracknum", track_arg]
    if cover_path and cover_path.is_file():
        cmd += ["--artwork", "REMOVE_ALL", "--artwork", str(cover_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0


def prepare_album_folder(
    folder: Path,
    meta: dict | None = None,
    log: LogFn | None = None,
) -> tuple[int, int]:
    """Etiqueta pistas de un álbum con meta Deezer forzada + track numbers.

    Conserva prefijo NN en el nombre: '01 - Artista - Título.m4a'.
    """
    if meta is None:
        meta_path = folder / "album.json"
        if not meta_path.is_file():
            if log:
                log(f"Sin album.json en {folder}")
            return 0, 0
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    tracks = list(meta.get("tracks") or [])
    by_title: dict[str, dict] = {}
    for t in tracks:
        key = _norm(t.get("title") or "")
        if key:
            by_title[key] = t

    cover_path: Path | None = None
    cover_url = meta.get("cover") or ""
    if cover_url:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            cover_path = Path(tmp.name)
        try:
            _download_optimized_cover(cover_url, cover_path)
        except Exception as exc:
            if log:
                log(f"Portada álbum falló: {exc}")
            cover_path.unlink(missing_ok=True)
            cover_path = None

    album = meta.get("title") or folder.name
    albumartist = meta.get("albumArtist") or meta.get("artist") or ""
    genre = meta.get("genre") or "Latino"
    total = int(meta.get("nb_tracks") or len(tracks) or 0)

    files = sorted(folder.glob("*.m4a")) + sorted(folder.glob("*.M4A"))
    # Dedup
    seen: set[Path] = set()
    unique: list[Path] = []
    for p in files:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)

    ok = fail = 0
    for path in unique:
        # Adivina título desde nombre (quita NN -)
        stem = path.stem
        stem = re.sub(r"^\d+\s*[-.)]\s*", "", stem)
        if " - " in stem:
            left, _, right = stem.partition(" - ")
            # 'Artista - Título' o solo título tras NN
            title_guess, artist_guess = right.strip(), left.strip()
        else:
            title_guess, artist_guess = stem.strip(), albumartist

        tmeta = by_title.get(_norm(title_guess))
        if not tmeta:
            # fuzzy
            for key, t in by_title.items():
                if key in _norm(title_guess) or _norm(title_guess) in key:
                    tmeta = t
                    break
        title = (tmeta or {}).get("title") or title_guess
        artist = (tmeta or {}).get("artist") or artist_guess or albumartist
        track_nr = int((tmeta or {}).get("number") or 0)
        if track_nr <= 0:
            # fallback: prefijo del archivo
            m = re.match(r"^(\d+)\s*[-.)]", path.stem)
            track_nr = int(m.group(1)) if m else 0

        if _tag_album_track(
            path,
            title=title,
            artist=artist,
            album=album,
            albumartist=albumartist,
            genre=genre,
            track_nr=track_nr,
            track_total=total,
            cover_path=cover_path,
        ):
            # Renombra a NN - Artista - Título.m4a
            base = safe_track_filename(artist, title)
            if track_nr > 0:
                target_name = f"{track_nr:02d} - {base}.m4a"
            else:
                target_name = f"{base}.m4a"
            target = path.with_name(target_name)
            if target != path:
                if target.exists() and target.resolve() != path.resolve():
                    # ya hay otro con ese nombre
                    pass
                else:
                    path.rename(target)
                    path = target
            ok += 1
            if log:
                log(
                    f"OK álbum: {path.name} → {artist} — {title} "
                    f"[{track_nr}/{total}] [{album}]"
                )
        else:
            fail += 1
            if log:
                log(f"FAIL tags álbum: {path.name}")

    if cover_path:
        cover_path.unlink(missing_ok=True)
    return ok, fail


def _resolve_album_entries(
    entries: list[AlbumEntry] | Path | str,
    base_dir: Path | None,
) -> tuple[list[AlbumEntry], Path]:
    from .config import load_config

    cfg = load_config()
    library = Path(cfg.get("library_dir", "~/Música")).expanduser()
    if isinstance(entries, (str, Path)):
        list_path = Path(entries).expanduser()
        album_entries = load_album_list_file(list_path)
        if base_dir is None:
            base_dir = list_path.parent
    else:
        album_entries = list(entries)
        if base_dir is None:
            base_dir = library / "Albunes"
    return album_entries, Path(base_dir).expanduser()


def check_album(
    artist: str,
    album: str,
    base_dir: Path,
    *,
    meta: dict | None = None,
    log: LogFn | None = None,
) -> dict:
    """Compara tracklist Deezer vs M4A locales. No descarga."""
    if meta is None:
        meta = search_deezer_album(artist, album)
    folder = base_dir / album_folder_name(artist, album)
    if not meta or not meta.get("tracks"):
        status = {
            "artist": artist,
            "album": album,
            "folder": str(folder),
            "state": "no_deezer",
            "expected": 0,
            "found": 0,
            "missing": [],
            "missing_queries": [],
            "complete": False,
        }
        if log:
            log(f"FAIL Deezer: {artist} — {album}")
        return status

    tracks = meta["tracks"]
    missing: list[str] = []
    missing_queries: list[str] = []
    found = 0
    for t in tracks:
        tr_artist = t.get("artist") or meta.get("artist") or artist
        query = f"{tr_artist} - {t['title']}"
        if find_existing_m4a(folder, query) is not None:
            found += 1
        else:
            label = f"{int(t['number']):02d}. {tr_artist} — {t['title']}"
            missing.append(label)
            missing_queries.append(query)

    expected = len(tracks)
    if not folder.is_dir() or found == 0:
        state = "missing"
    elif missing:
        state = "partial"
    else:
        state = "complete"

    status = {
        "artist": artist,
        "album": album,
        "folder": str(folder),
        "deezer_title": meta.get("title"),
        "state": state,
        "expected": expected,
        "found": found,
        "missing": missing,
        "missing_queries": missing_queries,
        "complete": state == "complete",
        "meta": meta,
    }
    if log:
        if state == "complete":
            log(f"OK completo: {artist} — {album} ({found}/{expected})")
        elif state == "partial":
            log(
                f"INCOMPLETO: {artist} — {album} ({found}/{expected}) "
                f"faltan {len(missing)}"
            )
            for line in missing[:8]:
                log(f"  · {line}")
            if len(missing) > 8:
                log(f"  · … y {len(missing) - 8} más")
        else:
            log(f"SIN DESCARGAR: {artist} — {album} (0/{expected})")
    return status


def check_albums_from_list(
    entries: list[AlbumEntry] | Path | str,
    base_dir: Path | None = None,
    *,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[dict]:
    """Audita todos los álbumes de la lista contra el disco local."""
    album_entries, base_dir = _resolve_album_entries(entries, base_dir)
    if log:
        log(f"Comprobando {len(album_entries)} álbumes en {base_dir}")

    reports: list[dict] = []
    for artist, album in album_entries:
        if cancel_check and cancel_check():
            if log:
                log("Comprobación cancelada")
            break
        reports.append(check_album(artist, album, base_dir, log=log))

    complete = sum(1 for r in reports if r.get("state") == "complete")
    partial = sum(1 for r in reports if r.get("state") == "partial")
    missing = sum(1 for r in reports if r.get("state") == "missing")
    fail = sum(1 for r in reports if r.get("state") == "no_deezer")
    if log:
        log(
            f"Resumen: {complete} completos · {partial} incompletos · "
            f"{missing} sin empezar · {fail} sin Deezer"
        )
    return reports


def format_album_check_report(reports: list[dict]) -> str:
    """Texto legible para la GUI / CLI."""
    lines: list[str] = []
    for r in reports:
        state = r.get("state")
        mark = {
            "complete": "OK",
            "partial": "PARCIAL",
            "missing": "FALTA",
            "no_deezer": "DEEZER",
        }.get(state, "?")
        lines.append(
            f"[{mark}] {r.get('artist')} — {r.get('album')} "
            f"({r.get('found', 0)}/{r.get('expected', 0)})"
        )
        for miss in (r.get("missing") or [])[:6]:
            lines.append(f"     · {miss}")
        extra = len(r.get("missing") or []) - 6
        if extra > 0:
            lines.append(f"     · … y {extra} más")
    complete = sum(1 for r in reports if r.get("state") == "complete")
    partial = sum(1 for r in reports if r.get("state") == "partial")
    missing = sum(1 for r in reports if r.get("state") == "missing")
    fail = sum(1 for r in reports if r.get("state") == "no_deezer")
    lines.append("")
    lines.append(
        f"Total: {complete} completos · {partial} incompletos · "
        f"{missing} sin empezar · {fail} sin Deezer"
    )
    return "\n".join(lines)


def download_album(
    artist: str,
    album: str,
    base_dir: Path,
    *,
    bitrate: str = "256k",
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    prepare: bool = True,
    skip_if_complete: bool = False,
    status: dict | None = None,
) -> dict:
    """Descarga un álbum a base_dir/<Artista - Álbum>/."""
    if log:
        log(f"--- Álbum: {artist} — {album} ---")

    if status is None:
        status = check_album(artist, album, base_dir, log=None)
    meta = status.get("meta") or search_deezer_album(artist, album)
    if not meta or not meta.get("tracks"):
        if log:
            log(f"FAIL: sin tracklist Deezer para {artist} — {album}")
        return {"ok": False, "artist": artist, "album": album, "reason": "no_deezer"}

    folder = base_dir / album_folder_name(artist, album)
    folder.mkdir(parents=True, exist_ok=True)
    _write_album_meta(folder, meta)

    tracks = meta["tracks"]
    if log:
        log(
            f"Deezer: «{meta['title']}» — {meta['artist']} "
            f"({len(tracks)} pistas, id={meta['id']}) "
            f"[{status.get('found', 0)}/{status.get('expected', len(tracks))} en disco]"
        )

    if skip_if_complete and status.get("complete"):
        if log:
            log(f"YA COMPLETO: {folder.name} — se omite")
        return {
            "ok": True,
            "artist": artist,
            "album": album,
            "folder": str(folder),
            "deezer_title": meta.get("title"),
            "tracks": len(tracks),
            "downloaded_ok": status.get("found", 0),
            "downloaded_fail": 0,
            "prepare_ok": 0,
            "prepare_fail": 0,
            "skipped_complete": True,
        }

    # Export completo para Preparar
    lines: list[str] = []
    for t in tracks:
        tr_artist = t.get("artist") or meta.get("artist") or artist
        lines.append(f"{tr_artist} - {t['title']}")
    (folder / "canciones.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Solo pedir a yt-dlp lo que falte (resume)
    missing_queries = list(status.get("missing_queries") or [])
    if not missing_queries:
        # Recheck por si el status venía stale
        status = check_album(artist, album, base_dir, meta=meta, log=None)
        missing_queries = list(status.get("missing_queries") or [])

    ok_dl = status.get("found", 0)
    fail_dl = 0
    if missing_queries:
        if log:
            log(f"Descargando faltantes: {len(missing_queries)} pistas")
        got, fail_dl = download_songs(
            missing_queries,
            folder,
            bitrate=bitrate,
            log=log,
            cancel_check=cancel_check,
        )
        ok_dl = got
    elif log:
        log("Nada que descargar (todas las pistas ya están)")

    # Renombra a NN - Artista - Título.m4a cuando se pueda mapear
    for t in tracks:
        tr_artist = t.get("artist") or meta.get("artist") or artist
        query = f"{tr_artist} - {t['title']}"
        existing = find_existing_m4a(folder, query)
        if existing is None:
            continue
        base = safe_track_filename(tr_artist, t["title"])
        target = folder / f"{int(t['number']):02d} - {base}.m4a"
        if existing.resolve() != target.resolve():
            if not target.exists():
                existing.rename(target)

    # Estado final post-descarga
    final = check_album(artist, album, base_dir, meta=meta, log=None)

    prep_ok = prep_fail = 0
    if prepare and (not cancel_check or not cancel_check()):
        if log:
            log(f"Preparar álbum: {folder.name}")
        prep_ok, prep_fail = prepare_album_folder(folder, meta=meta, log=log)

    result = {
        "ok": final.get("complete", False) and prep_fail == 0,
        "artist": artist,
        "album": album,
        "folder": str(folder),
        "deezer_title": meta.get("title"),
        "tracks": len(tracks),
        "found": final.get("found", 0),
        "expected": final.get("expected", len(tracks)),
        "downloaded_ok": ok_dl,
        "downloaded_fail": fail_dl,
        "prepare_ok": prep_ok,
        "prepare_fail": prep_fail,
        "skipped_complete": False,
    }
    if log:
        log(
            f"Listo álbum: {folder.name} — "
            f"{result['found']}/{result['expected']} en disco · "
            f"dl_fail={fail_dl} prep=({prep_ok},{prep_fail})"
        )
    return result


def download_albums_from_list(
    entries: list[AlbumEntry] | Path | str,
    base_dir: Path | None = None,
    *,
    bitrate: str | None = None,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    prepare: bool = True,
    only_incomplete: bool = False,
) -> list[dict]:
    """Descarga varios álbumes. Con only_incomplete=True solo completa faltantes."""
    from .config import load_config

    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    album_entries, base_dir = _resolve_album_entries(entries, base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    if log:
        mode = "completar faltantes" if only_incomplete else "descargar/actualizar"
        log(f"Álbumes ({mode}): {len(album_entries)} → {base_dir}")

    results: list[dict] = []
    for artist, album in album_entries:
        if cancel_check and cancel_check():
            if log:
                log("Descarga de álbumes cancelada")
            break
        status = check_album(artist, album, base_dir, log=None)
        if only_incomplete and status.get("complete"):
            if log:
                log(f"YA COMPLETO: {artist} — {album}")
            results.append(
                {
                    "ok": True,
                    "artist": artist,
                    "album": album,
                    "folder": status.get("folder"),
                    "tracks": status.get("expected", 0),
                    "found": status.get("found", 0),
                    "expected": status.get("expected", 0),
                    "downloaded_ok": 0,
                    "downloaded_fail": 0,
                    "prepare_ok": 0,
                    "prepare_fail": 0,
                    "skipped_complete": True,
                }
            )
            continue
        results.append(
            download_album(
                artist,
                album,
                base_dir,
                bitrate=bitrate,
                log=log,
                cancel_check=cancel_check,
                prepare=prepare,
                skip_if_complete=only_incomplete,
                status=status,
            )
        )
    ok_n = sum(1 for r in results if r.get("ok"))
    skipped = sum(1 for r in results if r.get("skipped_complete"))
    if log:
        log(f"Álbumes terminados: {ok_n}/{len(results)} OK ({skipped} ya completos)")
    return results
