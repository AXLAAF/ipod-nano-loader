"""Backend Spotdown (spotdown.org) para links de Spotify sin Premium API.

1) GET  /api/song-details?url=…  → lista de pistas (playlist/álbum/track)
2) POST /api/download {url}      → audio (suele ser MP3)
3) Re-encode a AAC iPod-safe y guarda en Playlist/ o Albunes/
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import requests

from .albums import album_folder_name, prepare_album_folder, _write_album_meta
from .config import load_config
from .download import _ffmpeg_to_m4a, find_existing_m4a, safe_filename
from .prepare import safe_track_filename
from .spotify import parse_spotify_url

LogFn = Callable[[str], None]

BASE = "https://spotdown.org"
UA = (
    "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36"
)


def _session() -> requests.Session:
    """Sesión con headers de navegador; cloudscraper si está instalado."""
    headers = {
        "accept": "application/json, text/plain, */*",
        "origin": BASE,
        "referer": f"{BASE}/",
        "user-agent": UA,
    }
    try:
        import cloudscraper  # type: ignore

        sess = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "android", "mobile": True}
        )
    except Exception:
        sess = requests.Session()
    sess.headers.update(headers)
    return sess


def _raise_if_cloudflare(resp: requests.Response) -> None:
    text = resp.text or ""
    if resp.status_code in (403, 503) and (
        "Just a moment" in text
        or "cf-browser-verification" in text
        or "cloudflare" in text.lower()
    ):
        raise RuntimeError(
            "Spotdown bloqueó la petición (Cloudflare). "
            "Abre https://spotdown.org en el navegador una vez y reintenta, "
            "o usa otra red/VPN."
        )
    if not resp.ok:
        raise RuntimeError(
            f"Spotdown HTTP {resp.status_code}: {text[:240] or resp.reason}"
        )


def fetch_song_details(spotify_url: str, *, sess: requests.Session | None = None) -> dict:
    """Resuelve playlist/álbum/track vía Spotdown → {songs: [...], ...}."""
    sess = sess or _session()
    api = f"{BASE}/api/song-details?url={quote(spotify_url.strip(), safe='')}"
    resp = sess.get(api, timeout=60)
    _raise_if_cloudflare(resp)
    try:
        data = resp.json()
    except Exception as exc:
        raise RuntimeError(
            f"Spotdown no devolvió JSON (¿Cloudflare?): {resp.text[:200]}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Respuesta Spotdown inesperada: {type(data)}")
    return data


def _normalize_songs(data: dict) -> list[dict]:
    raw = data.get("songs") or data.get("tracks") or data.get("data") or []
    if isinstance(data.get("song"), dict):
        raw = [data["song"]]
    out: list[dict] = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            continue
        title = (
            item.get("title")
            or item.get("name")
            or item.get("trackName")
            or ""
        ).strip()
        artist = (
            item.get("artist")
            or item.get("artists")
            or item.get("singer")
            or ""
        )
        if isinstance(artist, list):
            artist = " & ".join(str(a) for a in artist if a)
        artist = str(artist).strip()
        track_url = (
            item.get("url")
            or item.get("link")
            or item.get("spotify_url")
            or item.get("trackUrl")
            or ""
        ).strip()
        if not title:
            continue
        out.append(
            {
                "number": int(item.get("trackNumber") or item.get("number") or i),
                "title": title,
                "artist": artist or "Unknown",
                "query": f"{artist} - {title}" if artist else title,
                "url": track_url,
                "duration": item.get("duration") or item.get("duration_ms") or 0,
                "thumbnail": item.get("thumbnail")
                or item.get("cover")
                or item.get("image")
                or "",
            }
        )
    return out


def _guess_collection_meta(spotify_url: str, data: dict, songs: list[dict]) -> dict:
    parsed = parse_spotify_url(spotify_url) or ("playlist", "")
    kind, sp_id = parsed
    name = (
        data.get("title")
        or data.get("name")
        or data.get("playlistName")
        or data.get("albumName")
        or ""
    ).strip()
    artist = (
        data.get("artist")
        or data.get("albumArtist")
        or data.get("owner")
        or ""
    )
    if isinstance(artist, list):
        artist = " & ".join(str(a) for a in artist if a)
    artist = str(artist).strip()
    cover = (
        data.get("cover")
        or data.get("thumbnail")
        or data.get("image")
        or (songs[0].get("thumbnail") if songs else "")
        or ""
    )
    if not name:
        if kind == "album" and artist and songs:
            name = data.get("album") or "Album"
        elif kind == "track" and songs:
            name = songs[0]["title"]
        else:
            name = f"Spotify-{sp_id[:8]}" if sp_id else "Spotdown"
    if kind == "album" and not artist and songs:
        artist = songs[0].get("artist") or "Unknown"
    return {
        "kind": kind if kind in ("album", "playlist", "track") else "playlist",
        "id": sp_id,
        "name": name,
        "artist": artist,
        "cover": cover,
        "tracks": songs,
        "source": "spotdown",
        "raw_keys": sorted(data.keys()),
    }


def resolve_spotdown(spotify_url: str, *, log: LogFn | None = None) -> dict:
    if not parse_spotify_url(spotify_url):
        raise RuntimeError(
            "URL de Spotify no válida. Ejemplo:\n"
            "  https://open.spotify.com/playlist/…\n"
            "  https://open.spotify.com/album/…"
        )
    if log:
        log("Spotdown: consultando song-details…")
    data = fetch_song_details(spotify_url)
    songs = _normalize_songs(data)
    if not songs:
        raise RuntimeError(
            "Spotdown no devolvió pistas. ¿Link válido? "
            f"Claves en respuesta: {sorted(data.keys())}"
        )
    meta = _guess_collection_meta(spotify_url, data, songs)
    if log:
        log(
            f"Spotdown {meta['kind']}: «{meta['name']}» "
            f"({len(songs)} pistas"
            + (f", {meta['artist']}" if meta.get("artist") else "")
            + ")"
        )
    return meta


def download_track_audio(
    track_url: str,
    dest_raw: Path,
    *,
    sess: requests.Session | None = None,
) -> Path:
    """POST /api/download → archivo crudo (mp3/m4a/…)."""
    if not track_url:
        raise RuntimeError("Pista sin URL de Spotdown")
    sess = sess or _session()
    resp = sess.post(
        f"{BASE}/api/download",
        json={"url": track_url},
        headers={
            "accept": "*/*",
            "content-type": "application/json",
            "origin": BASE,
            "referer": f"{BASE}/",
            "user-agent": UA,
        },
        timeout=180,
    )
    _raise_if_cloudflare(resp)
    ctype = (resp.headers.get("content-type") or "").lower()
    if "json" in ctype:
        # A veces devuelve {"download_url": "..."} o error
        try:
            payload = resp.json()
        except Exception:
            payload = {}
        dl = (
            payload.get("download_url")
            or payload.get("url")
            or payload.get("link")
            or ""
        )
        if not dl:
            raise RuntimeError(f"Spotdown download JSON sin audio: {payload!r}"[:300])
        resp = sess.get(dl, timeout=180)
        _raise_if_cloudflare(resp)
    data = resp.content
    if not data or len(data) < 10_000:
        raise RuntimeError(
            f"Audio Spotdown demasiado pequeño ({len(data) if data else 0} bytes)"
        )
    # Detectar extensión simple
    suffix = ".mp3"
    if data[:4] == b"fLaC":
        suffix = ".flac"
    elif data[4:8] == b"ftyp" or (len(data) > 8 and b"ftyp" in data[:32]):
        suffix = ".m4a"
    elif data[:4] == b"OggS":
        suffix = ".ogg"
    dest = dest_raw.with_suffix(suffix)
    dest.write_bytes(data)
    return dest


def _download_one_ipod(
    track: dict,
    folder: Path,
    bitrate: str,
    *,
    sess: requests.Session,
    numbered: bool,
    log: LogFn | None = None,
) -> bool:
    query = track["query"]
    existing = find_existing_m4a(folder, query)
    if existing is not None:
        if log:
            log(f"YA EXISTE: {existing.name}")
        if numbered:
            base = safe_track_filename(track["artist"], track["title"])
            target = folder / f"{int(track['number']):02d} - {base}.m4a"
            if existing.resolve() != target.resolve() and not target.exists():
                existing.rename(target)
        return True

    if not track.get("url"):
        if log:
            log(f"FAIL Spotdown (sin url): {query}")
        return False

    stamp = int(time.time() * 1000) % 10_000_000
    raw_base = folder / f".sd_{stamp}"
    try:
        if log:
            log(f"Spotdown ↓ {query}")
        raw = download_track_audio(track["url"], raw_base, sess=sess)
        base = safe_track_filename(track["artist"], track["title"])
        if numbered:
            final = folder / f"{int(track['number']):02d} - {base}.m4a"
        else:
            final = folder / f"{base}.m4a"
        tmp_m4a = folder / f".sd_{stamp}_conv.m4a"
        if not _ffmpeg_to_m4a(raw, tmp_m4a, bitrate):
            # Si ya venía m4a usable, copiar
            if raw.suffix.lower() == ".m4a" and raw.stat().st_size > 50_000:
                raw.replace(final)
            else:
                if log:
                    log(f"FAIL convert AAC: {query}")
                raw.unlink(missing_ok=True)
                tmp_m4a.unlink(missing_ok=True)
                return False
        else:
            raw.unlink(missing_ok=True)
            if final.exists():
                final.unlink()
            tmp_m4a.replace(final)
        if log:
            log(f"OK: {final.name}")
        return True
    except Exception as exc:
        if log:
            log(f"FAIL Spotdown: {query} → {exc}")
        for junk in folder.glob(f".sd_{stamp}*"):
            junk.unlink(missing_ok=True)
        return False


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
    """Descarga playlist/álbum de Spotify usando Spotdown → carpetas locales."""
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    library = Path(library_dir or cfg.get("library_dir", "~/Música")).expanduser()
    playlist_root = Path(playlist_dir or (library / "Playlist")).expanduser()
    albums_root = Path(albums_dir or (library / "Albunes")).expanduser()

    if log:
        log(f"--- Spotdown: {spotify_url.strip()} ---")
    meta = resolve_spotdown(spotify_url, log=log)
    kind = meta["kind"]
    tracks = meta["tracks"]
    sess = _session()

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
            "source": "spotdown",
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
            "\n".join(t["query"] for t in tracks) + "\n", encoding="utf-8"
        )
        if log:
            log(f"Destino álbum: {folder}")
        ok = fail = 0
        for t in tracks:
            if cancel_check and cancel_check():
                if log:
                    log("Descarga Spotdown cancelada")
                break
            if _download_one_ipod(
                t, folder, bitrate, sess=sess, numbered=True, log=log
            ):
                ok += 1
            else:
                fail += 1
            time.sleep(0.35)
        prep_ok = prep_fail = 0
        if prepare and (not cancel_check or not cancel_check()):
            if log:
                log(f"Preparar álbum: {folder.name}")
            prep_ok, prep_fail = prepare_album_folder(
                folder, meta=album_meta, log=log
            )
        if log:
            log(f"Listo Spotdown álbum: dl=({ok},{fail}) prep=({prep_ok},{prep_fail})")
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
    pl_name = safe_filename(meta.get("name") or "Spotdown", max_len=80) or "Spotdown"
    folder = playlist_root / pl_name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "canciones.txt").write_text(
        "\n".join(t["query"] for t in tracks) + "\n", encoding="utf-8"
    )
    (folder / "spotdown.json").write_text(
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
    if log:
        log(f"Destino playlist: {folder}")
    ok = fail = 0
    for t in tracks:
        if cancel_check and cancel_check():
            if log:
                log("Descarga Spotdown cancelada")
            break
        if _download_one_ipod(
            t, folder, bitrate, sess=sess, numbered=False, log=log
        ):
            ok += 1
        else:
            fail += 1
        time.sleep(0.35)
    if log:
        log(
            f"Listo Spotdown {kind}: {folder.name} — dl=({ok},{fail}). "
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
