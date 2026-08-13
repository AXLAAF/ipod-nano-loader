"""Resolver links de Spotify (álbum / playlist) y descargar con el pipeline AAC."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable

from .albums import (
    album_folder_name,
    prepare_album_folder,
    _write_album_meta,
)
from .config import load_config
from .download import download_songs, find_existing_m4a, safe_filename
from .prepare import safe_track_filename

LogFn = Callable[[str], None]

_SPOTIFY_URL = re.compile(
    r"(?:https?://open\.spotify\.com/(?:intl-[a-z]{2}/)?|spotify:)"
    r"(album|playlist|track)[:/]([a-zA-Z0-9]+)",
    re.I,
)


def parse_spotify_url(url: str) -> tuple[str, str] | None:
    """Devuelve (kind, id) o None. kind ∈ album|playlist|track."""
    text = (url or "").strip()
    if not text:
        return None
    m = _SPOTIFY_URL.search(text)
    if not m:
        return None
    return m.group(1).lower(), m.group(2)


def _spotify_credentials(cfg: dict[str, Any] | None = None) -> tuple[str, str]:
    cfg = cfg or load_config()
    client_id = (
        (cfg.get("spotify_client_id") or "").strip()
        or os.environ.get("SPOTIPY_CLIENT_ID", "").strip()
        or os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    )
    client_secret = (
        (cfg.get("spotify_client_secret") or "").strip()
        or os.environ.get("SPOTIPY_CLIENT_SECRET", "").strip()
        or os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    )
    return client_id, client_secret


def spotify_client(cfg: dict[str, Any] | None = None):
    """Cliente spotipy (Client Credentials). Requiere app en developer.spotify.com."""
    try:
        import spotipy
        from spotipy.oauth2 import SpotifyClientCredentials
    except ImportError as exc:
        raise RuntimeError(
            "Falta spotipy. Instala con:\n  pip install spotipy --user"
        ) from exc

    client_id, client_secret = _spotify_credentials(cfg)
    if not client_id or not client_secret:
        raise RuntimeError(
            "Faltan credenciales de Spotify.\n\n"
            "1) Crea una app en https://developer.spotify.com/dashboard\n"
            "2) Copia Client ID y Client Secret en herramienta/config.json:\n"
            '   "spotify_client_id": "...",\n'
            '   "spotify_client_secret": "..."\n'
            "   (o exporta SPOTIPY_CLIENT_ID / SPOTIPY_CLIENT_SECRET)\n\n"
            "Las playlists deben ser públicas (Client Credentials no lee privadas)."
        )
    return spotipy.Spotify(
        auth_manager=SpotifyClientCredentials(
            client_id=client_id, client_secret=client_secret
        )
    )


def _artists_str(artists: list[dict] | None) -> str:
    names = [a.get("name") or "" for a in (artists or []) if a.get("name")]
    return " & ".join(names)


def _track_query(track: dict) -> str | None:
    if not track or track.get("is_local"):
        return None
    title = (track.get("name") or "").strip()
    artist = _artists_str(track.get("artists"))
    if not title or not artist:
        return None
    return f"{artist} - {title}"


def resolve_spotify_url(url: str, *, cfg: dict[str, Any] | None = None) -> dict:
    """Resuelve un link de Spotify a meta + lista de pistas.

    Retorno:
      kind: album|playlist|track
      id, name, artist (álbum), tracks: [{number, title, artist, query}]
    """
    parsed = parse_spotify_url(url)
    if not parsed:
        raise RuntimeError(
            "URL de Spotify no válida. Usa un link de álbum o playlist:\n"
            "  https://open.spotify.com/album/…\n"
            "  https://open.spotify.com/playlist/…"
        )
    kind, sp_id = parsed
    sp = spotify_client(cfg)

    if kind == "track":
        tr = sp.track(sp_id)
        query = _track_query(tr)
        if not query:
            raise RuntimeError("No se pudo leer la pista de Spotify")
        album = tr.get("album") or {}
        return {
            "kind": "track",
            "id": sp_id,
            "name": tr.get("name") or query,
            "artist": _artists_str(tr.get("artists")),
            "album": album.get("name") or "",
            "album_artist": _artists_str(album.get("artists")),
            "tracks": [
                {
                    "number": 1,
                    "title": tr.get("name") or "",
                    "artist": _artists_str(tr.get("artists")),
                    "query": query,
                    "duration": int((tr.get("duration_ms") or 0) / 1000),
                }
            ],
        }

    if kind == "album":
        album = sp.album(sp_id)
        tracks: list[dict] = []
        offset = 0
        while True:
            page = sp.album_tracks(sp_id, limit=50, offset=offset)
            for item in page.get("items") or []:
                query = _track_query(item)
                if not query:
                    continue
                tracks.append(
                    {
                        "number": int(item.get("track_number") or len(tracks) + 1),
                        "disk": int(item.get("disc_number") or 1),
                        "title": item.get("name") or "",
                        "artist": _artists_str(item.get("artists")),
                        "query": query,
                        "duration": int((item.get("duration_ms") or 0) / 1000),
                    }
                )
            if page.get("next") is None:
                break
            offset += len(page.get("items") or [])
        tracks.sort(key=lambda t: (t.get("disk", 1), t["number"]))
        # Renumerar continuo para carpeta local
        for i, t in enumerate(tracks, 1):
            t["number"] = i
        return {
            "kind": "album",
            "id": sp_id,
            "name": album.get("name") or "Album",
            "artist": _artists_str(album.get("artists")),
            "album_artist": _artists_str(album.get("artists")),
            "release_date": album.get("release_date") or "",
            "total_tracks": album.get("total_tracks") or len(tracks),
            "cover": (album.get("images") or [{}])[0].get("url") or "",
            "tracks": tracks,
        }

    # playlist
    try:
        playlist = sp.playlist(sp_id, fields="id,name,owner.display_name,tracks.total")
    except Exception as exc:
        raise RuntimeError(
            f"No se pudo leer la playlist (¿es pública?): {exc}"
        ) from exc
    tracks = []
    offset = 0
    while True:
        page = sp.playlist_items(
            sp_id,
            limit=100,
            offset=offset,
            additional_types=("track",),
        )
        for item in page.get("items") or []:
            tr = item.get("track") or {}
            if tr.get("type") and tr.get("type") != "track":
                continue
            query = _track_query(tr)
            if not query:
                continue
            tracks.append(
                {
                    "number": len(tracks) + 1,
                    "title": tr.get("name") or "",
                    "artist": _artists_str(tr.get("artists")),
                    "query": query,
                    "duration": int((tr.get("duration_ms") or 0) / 1000),
                }
            )
        if page.get("next") is None:
            break
        offset += len(page.get("items") or [])

    return {
        "kind": "playlist",
        "id": sp_id,
        "name": playlist.get("name") or f"spotify-{sp_id[:8]}",
        "owner": ((playlist.get("owner") or {}).get("display_name") or ""),
        "tracks": tracks,
    }


def _safe_playlist_folder(name: str) -> str:
    return safe_filename(name, max_len=80) or "Spotify"


def download_spotify_url(
    url: str,
    *,
    library_dir: Path | None = None,
    playlist_dir: Path | None = None,
    albums_dir: Path | None = None,
    bitrate: str | None = None,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
    prepare: bool = True,
) -> dict:
    """Descarga un link de Spotify al sitio correcto.

    - playlist / track → ~/Música/Playlist/<nombre>/
    - album → ~/Música/Albunes/<Artista - Álbum>/
    """
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    library = Path(library_dir or cfg.get("library_dir", "~/Música")).expanduser()
    playlist_root = Path(playlist_dir or (library / "Playlist")).expanduser()
    albums_root = Path(albums_dir or (library / "Albunes")).expanduser()

    if log:
        log(f"--- Spotify: {url.strip()} ---")
    meta = resolve_spotify_url(url, cfg=cfg)
    kind = meta["kind"]
    tracks = meta.get("tracks") or []
    if not tracks:
        raise RuntimeError("Spotify no devolvió pistas (playlist vacía o privada)")

    if log:
        log(
            f"Spotify {kind}: «{meta.get('name')}» "
            f"({len(tracks)} pistas"
            + (f", {meta.get('artist')}" if meta.get("artist") else "")
            + ")"
        )

    if kind == "album":
        artist = meta.get("artist") or meta.get("album_artist") or "Unknown"
        album = meta.get("name") or "Album"
        folder = albums_root / album_folder_name(artist, album)
        folder.mkdir(parents=True, exist_ok=True)

        # album.json compatible con prepare_album_folder
        album_meta = {
            "id": meta.get("id"),
            "title": album,
            "artist": artist,
            "albumArtist": meta.get("album_artist") or artist,
            "genre": "",
            "cover": meta.get("cover") or "",
            "nb_tracks": len(tracks),
            "record_type": "album",
            "source": "spotify",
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
        queries = [t["query"] for t in tracks]
        (folder / "canciones.txt").write_text(
            "\n".join(queries) + "\n", encoding="utf-8"
        )

        # Solo faltantes
        missing = [q for q in queries if find_existing_m4a(folder, q) is None]
        if log:
            log(
                f"Destino álbum: {folder} "
                f"(faltan {len(missing)}/{len(queries)})"
            )
        ok_dl = fail_dl = 0
        if missing:
            ok_dl, fail_dl = download_songs(
                missing, folder, bitrate=bitrate, log=log, cancel_check=cancel_check
            )
        else:
            ok_dl = len(queries)
            if log:
                log("Todas las pistas ya están en disco")

        for t in tracks:
            existing = find_existing_m4a(folder, t["query"])
            if existing is None:
                continue
            base = safe_track_filename(t["artist"], t["title"])
            target = folder / f"{int(t['number']):02d} - {base}.m4a"
            if existing.resolve() != target.resolve() and not target.exists():
                existing.rename(target)

        prep_ok = prep_fail = 0
        if prepare and (not cancel_check or not cancel_check()):
            # Portada Spotify si hay URL; prepare_album_folder la usa
            if log:
                log(f"Preparar álbum Spotify: {folder.name}")
            prep_ok, prep_fail = prepare_album_folder(
                folder, meta=album_meta, log=log
            )

        return {
            "ok": fail_dl == 0 and prep_fail == 0,
            "kind": "album",
            "name": album,
            "artist": artist,
            "folder": str(folder),
            "tracks": len(tracks),
            "downloaded_ok": ok_dl,
            "downloaded_fail": fail_dl,
            "prepare_ok": prep_ok,
            "prepare_fail": prep_fail,
        }

    # playlist o track suelto → Playlist/
    pl_name = _safe_playlist_folder(meta.get("name") or "Spotify")
    folder = playlist_root / pl_name
    folder.mkdir(parents=True, exist_ok=True)
    queries = [t["query"] for t in tracks]
    (folder / "canciones.txt").write_text("\n".join(queries) + "\n", encoding="utf-8")
    (folder / "spotify.json").write_text(
        __import__("json").dumps(
            {
                "id": meta.get("id"),
                "kind": kind,
                "name": meta.get("name"),
                "owner": meta.get("owner"),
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
        log(
            f"Destino playlist: {folder} "
            f"(faltan {len(missing)}/{len(queries)})"
        )
    ok_dl = fail_dl = 0
    if missing:
        ok_dl, fail_dl = download_songs(
            missing, folder, bitrate=bitrate, log=log, cancel_check=cancel_check
        )
    else:
        ok_dl = len(queries)
        if log:
            log("Todas las pistas ya están en disco")

    if log:
        log(
            f"Listo Spotify {kind}: {folder.name} — "
            f"dl=({ok_dl},{fail_dl}). Luego usa Preparar para tags/portadas."
        )
    return {
        "ok": fail_dl == 0,
        "kind": kind,
        "name": meta.get("name"),
        "folder": str(folder),
        "tracks": len(tracks),
        "downloaded_ok": ok_dl,
        "downloaded_fail": fail_dl,
    }


def looks_like_spotify_url(text: str) -> bool:
    return parse_spotify_url(text) is not None
