"""Descarga links de Spotify sin Premium API.

Flujo actual (2026):
1) Metadatos: embed público de Spotify
   GET https://open.spotify.com/embed/{playlist|album|track}/{id}
2) Audio: yt-dlp (YouTube/SoundCloud) → AAC iPod-safe
   → Playlist/ o Albunes/

La API de audio de spotdown.org (/api/download, /api/song-details) responde
404 en producción; por eso el audio usa el mismo pipeline yt-dlp que el resto
de la herramienta. El nombre del módulo/backend «spotdown» se mantiene por
compatibilidad con la GUI/CLI.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

import requests

from .albums import album_folder_name, prepare_album_folder, _write_album_meta
from .config import load_config
from .download import download_songs, find_existing_m4a, safe_filename
from .prepare import safe_track_filename
from .spotify import parse_spotify_url

LogFn = Callable[[str], None]

EMBED_BASE = "https://open.spotify.com/embed"
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# IDs de Spotify son base62; los reales suelen tener 22 chars.
_SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{10,}$")
_PLACEHOLDER_IDS = {
    "tu_link",
    "tu_id_real",
    "tu_id",
    "your_link",
    "your_id",
    "playlist_id",
    "album_id",
    "track_id",
    "xxx",
    "xxxx",
    "id",
}


def validate_spotify_url(spotify_url: str) -> tuple[str, str]:
    """Valida y devuelve (kind, id). Rechaza placeholders tipo TU_LINK."""
    text = (spotify_url or "").strip()
    # Segmento crudo del path (antes de ?/#); detecta TU_LINK aunque "_" corte el parseo.
    m_seg = re.search(
        r"(?:open\.spotify\.com/(?:intl-[a-z]{2}/)?|spotify:)"
        r"(album|playlist|track)[:/]([^/?#]+)",
        text,
        re.I,
    )
    raw_id = unquote(m_seg.group(2)) if m_seg else ""
    # quitar slash final / query residual
    raw_id = raw_id.strip().rstrip("/")

    parsed = parse_spotify_url(text)
    if not parsed:
        raise RuntimeError(
            "URL de Spotify no válida. Ejemplo:\n"
            "  https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M\n"
            "  https://open.spotify.com/album/…\n"
            "  https://open.spotify.com/track/…"
        )
    kind, sp_id = parsed
    check = raw_id or sp_id
    if (
        check.lower() in _PLACEHOLDER_IDS
        or sp_id.lower() in _PLACEHOLDER_IDS
        or not _SPOTIFY_ID_RE.match(sp_id)
        or ("_" in check or "-" in check and not sp_id)
        or check != sp_id
    ):
        # p.ej. TU_LINK → parseo solo "TU"
        shown = check if check != sp_id else sp_id
        raise RuntimeError(
            f"ID de Spotify inválido o placeholder: «{shown}».\n"
            "Sustituye TU_LINK por el ID real del enlace (22 caracteres típicos).\n"
            "Ejemplo: https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        )
    return kind, sp_id


def _cover_from_entity(entity: dict) -> str:
    cover_art = entity.get("coverArt") or {}
    sources = cover_art.get("sources") if isinstance(cover_art, dict) else None
    if isinstance(sources, list) and sources:
        url = (sources[0] or {}).get("url") or ""
        if url:
            return str(url)
    visual = entity.get("visualIdentity") or {}
    images = visual.get("image") if isinstance(visual, dict) else None
    if isinstance(images, list) and images:
        # Preferir ~300px
        best = sorted(
            (img for img in images if isinstance(img, dict) and img.get("url")),
            key=lambda img: abs(int(img.get("maxWidth") or img.get("maxHeight") or 0) - 300),
        )
        if best:
            return str(best[0]["url"])
    return ""


def _artists_from_entity(entity: dict) -> str:
    artists = entity.get("artists")
    if isinstance(artists, list) and artists:
        names = [
            str(a.get("name") or "").strip()
            for a in artists
            if isinstance(a, dict) and a.get("name")
        ]
        if names:
            return " & ".join(names)
    authors = entity.get("authors")
    if isinstance(authors, list) and authors:
        names = [
            str(a.get("name") or "").strip()
            for a in authors
            if isinstance(a, dict) and a.get("name")
        ]
        if names:
            return " & ".join(names)
    sub = (entity.get("subtitle") or "").strip()
    if sub and sub.lower() not in ("spotify",):
        return sub.replace("\xa0", " ").strip()
    return ""


def _track_id_from_uri(uri: str) -> str:
    text = (uri or "").strip()
    if text.startswith("spotify:track:"):
        return text.split(":")[-1]
    m = re.search(r"open\.spotify\.com/(?:intl-[a-z]{2}/)?track/([A-Za-z0-9]+)", text)
    return m.group(1) if m else text


def fetch_spotify_embed(kind: str, sp_id: str, *, sess: requests.Session | None = None) -> dict:
    """Lee metadatos/pistas del embed público de Spotify (sin Premium API)."""
    sess = sess or requests.Session()
    url = f"{EMBED_BASE}/{kind}/{sp_id}"
    resp = sess.get(
        url,
        headers={
            "user-agent": UA,
            "accept": "text/html,application/xhtml+xml",
        },
        timeout=45,
    )
    if resp.status_code == 404:
        raise RuntimeError(
            f"Spotify embed 404 para {kind}/{sp_id}. ¿Link público y válido?"
        )
    if not resp.ok:
        raise RuntimeError(f"Spotify embed HTTP {resp.status_code}")

    m = re.search(
        r'<script[^>]*type="application/json"[^>]*>(.*?)</script>',
        resp.text,
        re.S,
    )
    if not m:
        raise RuntimeError("Spotify embed sin JSON embebido (¿bloqueo de red?)")
    try:
        payload = json.loads(m.group(1))
    except Exception as exc:
        raise RuntimeError("Spotify embed JSON inválido") from exc

    page_props = (payload.get("props") or {}).get("pageProps") or {}
    if page_props.get("status") in (404, 500) or "state" not in page_props:
        title = page_props.get("title") or "Page not available"
        raise RuntimeError(
            f"Spotify no encontró ese {kind} («{title}»). "
            "Comprueba que el link sea público y no un placeholder."
        )
    entity = ((page_props.get("state") or {}).get("data") or {}).get("entity")
    if not isinstance(entity, dict):
        raise RuntimeError("Spotify embed sin entity")
    return entity


def _songs_from_embed(entity: dict, kind: str) -> list[dict]:
    out: list[dict] = []
    if kind == "track" or entity.get("type") == "track":
        tid = entity.get("id") or _track_id_from_uri(entity.get("uri") or "")
        title = (entity.get("title") or entity.get("name") or "").strip()
        artist = _artists_from_entity(entity) or "Unknown"
        if title and tid:
            out.append(
                {
                    "number": 1,
                    "title": title,
                    "artist": artist,
                    "query": f"{artist} - {title}",
                    "url": f"https://open.spotify.com/track/{tid}",
                    "duration": int(entity.get("duration") or 0),
                    "thumbnail": _cover_from_entity(entity),
                }
            )
        return out

    raw = entity.get("trackList") or []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or item.get("name") or "").strip()
        artist = (item.get("subtitle") or "").replace("\xa0", " ").strip()
        tid = _track_id_from_uri(item.get("uri") or item.get("uid") or "")
        if not title or not tid or not _SPOTIFY_ID_RE.match(tid):
            continue
        if not artist:
            artist = "Unknown"
        out.append(
            {
                "number": i,
                "title": title,
                "artist": artist,
                "query": f"{artist} - {title}",
                "url": f"https://open.spotify.com/track/{tid}",
                "duration": int(item.get("duration") or 0),
                "thumbnail": "",
            }
        )
    return out


def resolve_spotdown(spotify_url: str, *, log: LogFn | None = None) -> dict:
    """Resuelve playlist/álbum/track → metadatos + lista de pistas (vía embed)."""
    kind, sp_id = validate_spotify_url(spotify_url)
    if log:
        log(f"Spotify embed: {kind}/{sp_id}…")
    entity = fetch_spotify_embed(kind, sp_id)
    songs = _songs_from_embed(entity, kind)
    if not songs:
        raise RuntimeError(
            "El embed de Spotify no devolvió pistas. "
            "¿Playlist vacía, privada o región bloqueada?"
        )

    name = (
        entity.get("name") or entity.get("title") or f"Spotify-{sp_id[:8]}"
    ).strip()
    artist = _artists_from_entity(entity)
    if kind == "album" and not artist and songs:
        artist = songs[0].get("artist") or "Unknown"
    cover = _cover_from_entity(entity) or (songs[0].get("thumbnail") if songs else "")
    # Portada común para pistas de álbum/playlist
    if cover:
        for s in songs:
            if not s.get("thumbnail"):
                s["thumbnail"] = cover

    if log:
        log(
            f"Spotify {kind}: «{name}» "
            f"({len(songs)} pistas"
            + (f", {artist}" if artist else "")
            + ")"
        )
        if kind == "playlist" and len(songs) >= 100:
            log(
                "Aviso: el embed público suele limitar ~100 pistas. "
                "Para listas enormes usa --backend spotify (API oficial)."
            )

    return {
        "kind": kind if kind in ("album", "playlist", "track") else "playlist",
        "id": sp_id,
        "name": name,
        "artist": artist,
        "cover": cover,
        "tracks": songs,
        "source": "spotify-embed+ytdlp",
    }


def _rename_album_tracks(folder: Path, tracks: list[dict]) -> None:
    for t in tracks:
        existing = find_existing_m4a(folder, t["query"])
        if existing is None:
            continue
        base = safe_track_filename(t["artist"], t["title"])
        target = folder / f"{int(t['number']):02d} - {base}.m4a"
        if existing.resolve() != target.resolve() and not target.exists():
            existing.rename(target)


def download_spotify_via_spotdown(
    spotify_url: str,
    *,
    library_dir: Path | None = None,
    playlist_dir: Path | None = None,
    albums_dir: Path | None = None,
    bitrate: str | None = None,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    prepare: bool = True,
) -> dict[str, Any]:
    """Descarga playlist/álbum: embed Spotify + yt-dlp → carpetas locales."""
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    library = Path(library_dir or cfg.get("library_dir", "~/Música")).expanduser()
    playlist_root = Path(playlist_dir or (library / "Playlist")).expanduser()
    albums_root = Path(albums_dir or (library / "Albunes")).expanduser()

    if log:
        log(f"--- Spotify (embed+yt-dlp): {spotify_url.strip()} ---")
    meta = resolve_spotdown(spotify_url, log=log)
    kind = meta["kind"]
    tracks = meta["tracks"]
    queries = [t["query"] for t in tracks]
    if log:
        log(
            "Audio vía yt-dlp (la API de spotdown.org /api/download responde 404). "
            "Necesitas yt-dlp en PATH (paru -S yt-dlp)."
        )

    if kind == "album":
        artist = meta.get("artist") or "Unknown"
        album = meta.get("name") or "Album"
        folder = albums_root / album_folder_name(artist, album)
        folder.mkdir(parents=True, exist_ok=True)
        album_meta = {
            "id": meta.get("id"),
            "title": album,
            "artist": artist,
            "albumArtist": artist,
            "genre": "",
            "cover": meta.get("cover") or "",
            "nb_tracks": len(tracks),
            "record_type": "album",
            "source": "spotify-embed",
            "tracks": [
                {
                    "number": t["number"],
                    "disk": 1,
                    "title": t["title"],
                    "artist": t["artist"],
                    "duration": t.get("duration") or 0,
                }
                for t in tracks
            ],
        }
        _write_album_meta(folder, album_meta)
        (folder / "canciones.txt").write_text(
            "\n".join(queries) + "\n", encoding="utf-8"
        )
        missing = [q for q in queries if find_existing_m4a(folder, q) is None]
        if log:
            log(f"Destino álbum: {folder} (faltan {len(missing)}/{len(queries)})")
        if missing:
            ok, fail = download_songs(
                missing, folder, bitrate=bitrate, log=log, cancel_check=cancel_check
            )
        else:
            ok, fail = len(queries), 0
            if log:
                log("Todas las pistas ya estaban en disco")
        _rename_album_tracks(folder, tracks)
        prep_ok = prep_fail = 0
        if prepare and (not cancel_check or not cancel_check()):
            if log:
                log(f"Preparar álbum: {folder.name}")
            prep_ok, prep_fail = prepare_album_folder(
                folder, meta=album_meta, log=log
            )
        if log:
            log(f"Listo álbum: dl=({ok},{fail}) prep=({prep_ok},{prep_fail})")
        return {
            "ok": fail == 0 and prep_fail == 0,
            "kind": "album",
            "backend": "spotdown",
            "name": album,
            "artist": artist,
            "folder": str(folder),
            "tracks": len(tracks),
            "downloaded_ok": ok,
            "downloaded_fail": fail,
            "prepare_ok": prep_ok,
            "prepare_fail": prep_fail,
        }

    # playlist / track → Playlist/
    pl_name = safe_filename(meta.get("name") or "Spotify", max_len=80) or "Spotify"
    folder = playlist_root / pl_name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "canciones.txt").write_text(
        "\n".join(queries) + "\n", encoding="utf-8"
    )
    (folder / "spotify_embed.json").write_text(
        json.dumps(
            {
                "id": meta.get("id"),
                "kind": kind,
                "name": meta.get("name"),
                "artist": meta.get("artist"),
                "tracks": tracks,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    missing = [q for q in queries if find_existing_m4a(folder, q) is None]
    if log:
        log(f"Destino playlist: {folder} (faltan {len(missing)}/{len(queries)})")
    if missing:
        ok, fail = download_songs(
            missing, folder, bitrate=bitrate, log=log, cancel_check=cancel_check
        )
    else:
        ok, fail = len(queries), 0
        if log:
            log("Todas las pistas ya estaban en disco")
    if log:
        log(
            f"Listo {kind}: {folder.name} — dl=({ok},{fail}). "
            "Usa Preparar para tags/portadas Deezer."
        )
    return {
        "ok": fail == 0,
        "kind": kind,
        "backend": "spotdown",
        "name": meta.get("name"),
        "folder": str(folder),
        "tracks": len(tracks),
        "downloaded_ok": ok,
        "downloaded_fail": fail,
    }


# Compat: antiguos imports
def fetch_song_details(spotify_url: str, *, sess: requests.Session | None = None) -> dict:
    """Compat: ahora resuelve vía embed y devuelve forma {songs: [...]}."""
    meta = resolve_spotdown(spotify_url)
    return {
        "title": meta.get("name"),
        "name": meta.get("name"),
        "artist": meta.get("artist"),
        "cover": meta.get("cover"),
        "songs": meta.get("tracks") or [],
    }
