"""Backend Spotdown (spotdown.org) para links de Spotify sin Premium API.

Flujo actual (2026):
1) Metadatos: embed público de Spotify
   GET https://open.spotify.com/embed/{playlist|album|track}/{id}
2) Audio: POST https://spotdown.org/api/download  {url} + header x-api-key
3) Re-encode a AAC iPod-safe → Playlist/ o Albunes/

Nota: /api/song-details ya no existe en Spotdown (404). La clave por defecto
es la misma que usan apps open-source públicas; se puede sobreescribir en
config.json → spotdown_api_key.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

import requests

from .albums import album_folder_name, prepare_album_folder, _write_album_meta
from .config import load_config
from .download import _ffmpeg_to_m4a, find_existing_m4a, safe_filename
from .prepare import safe_track_filename
from .spotify import parse_spotify_url

LogFn = Callable[[str], None]

BASE = "https://spotdown.org"
EMBED_BASE = "https://open.spotify.com/embed"
# Clave pública usada por clientes open-source (p.ej. JUKES). Sobreescribible.
_DEFAULT_API_KEY = (
    "b7dced12866eeef7ada4537c3fa952135e6c9680b0b332bcad99866823b6199b"
)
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


def _api_key(cfg: dict[str, Any] | None = None) -> str:
    cfg = cfg or load_config()
    return (
        (cfg.get("spotdown_api_key") or "").strip()
        or os.environ.get("SPOTDOWN_API_KEY", "").strip()
        or _DEFAULT_API_KEY
    )


def _session() -> requests.Session:
    """Sesión con headers de navegador; cloudscraper / curl_cffi si hay."""
    headers = {
        "accept": "application/json, text/plain, */*",
        "origin": BASE,
        "referer": f"{BASE}/",
        "user-agent": UA,
    }
    try:
        import cloudscraper  # type: ignore

        sess = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "linux", "mobile": False}
        )
    except Exception:
        sess = requests.Session()
    sess.headers.update(headers)
    return sess


def _raise_if_bad_http(resp: requests.Response, *, what: str = "Spotdown") -> None:
    text = resp.text or ""
    low = text.lower()
    if resp.status_code in (403, 503) and (
        "just a moment" in text
        or "cf-browser-verification" in low
        or "cloudflare" in low
    ):
        raise RuntimeError(
            f"{what} bloqueó la petición (Cloudflare).\n"
            "Instala cloudscraper en un venv:\n"
            "  python -m venv .venv && source .venv/bin/activate\n"
            "  pip install -r requirements.txt\n"
            "Abre https://spotdown.org en el navegador una vez y reintenta."
        )
    if resp.status_code == 404 or (
        not resp.ok and ("/default/404" in text or "page not found" in low)
    ):
        raise RuntimeError(
            f"{what} HTTP 404. ¿El link de Spotify es real?\n"
            "No uses el placeholder TU_LINK; pega un URL completo, p.ej.:\n"
            "  https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M\n"
            f"Respuesta: {text[:180].replace(chr(10), ' ')}"
        )
    if not resp.ok:
        raise RuntimeError(
            f"{what} HTTP {resp.status_code}: {text[:240] or resp.reason}"
        )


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
        "source": "spotify-embed+spotdown",
    }


def download_track_audio(
    track_url: str,
    dest_raw: Path,
    *,
    sess: requests.Session | None = None,
    api_key: str | None = None,
) -> Path:
    """POST /api/download → archivo crudo (mp3/m4a/…)."""
    if not track_url:
        raise RuntimeError("Pista sin URL de Spotify")
    # Normalizar a URL open.spotify.com/track/…
    if track_url.startswith("spotify:track:"):
        track_url = f"https://open.spotify.com/track/{track_url.split(':')[-1]}"
    sess = sess or _session()
    key = api_key or _api_key()
    resp = sess.post(
        f"{BASE}/api/download",
        json={"url": track_url},
        headers={
            "accept": "*/*",
            "content-type": "application/json",
            "origin": BASE,
            "referer": f"{BASE}/",
            "user-agent": UA,
            "x-api-key": key,
        },
        timeout=180,
    )
    _raise_if_bad_http(resp)
    ctype = (resp.headers.get("content-type") or "").lower()
    data: bytes
    if "json" in ctype or (
        resp.content[:1] in (b"{", b"[") and len(resp.content) < 50_000
    ):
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
        _raise_if_bad_http(resp)
        data = resp.content
    else:
        data = resp.content

    if not data or len(data) < 10_000:
        # ¿HTML de error?
        head = data[:200].decode("utf-8", errors="ignore") if data else ""
        raise RuntimeError(
            f"Audio Spotdown demasiado pequeño ({len(data) if data else 0} bytes)"
            + (f": {head[:120]}" if head.startswith("<") else "")
        )

    suffix = ".mp3"
    if data[:3] == b"ID3" or (data[:1] == b"\xff" and len(data) > 1 and (data[1] & 0xE0) == 0xE0):
        suffix = ".mp3"
    elif data[:4] == b"fLaC":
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
    api_key: str,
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
        raw = download_track_audio(
            track["url"], raw_base, sess=sess, api_key=api_key
        )
        base = safe_track_filename(track["artist"], track["title"])
        if numbered:
            final = folder / f"{int(track['number']):02d} - {base}.m4a"
        else:
            final = folder / f"{base}.m4a"
        tmp_m4a = folder / f".sd_{stamp}_conv.m4a"
        if not _ffmpeg_to_m4a(raw, tmp_m4a, bitrate):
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
    """Descarga playlist/álbum de Spotify usando embed + Spotdown → carpetas locales."""
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    library = Path(library_dir or cfg.get("library_dir", "~/Música")).expanduser()
    playlist_root = Path(playlist_dir or (library / "Playlist")).expanduser()
    albums_root = Path(albums_dir or (library / "Albunes")).expanduser()
    api_key = _api_key(cfg)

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
                t, folder, bitrate, sess=sess, numbered=True, api_key=api_key, log=log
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
            t, folder, bitrate, sess=sess, numbered=False, api_key=api_key, log=log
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
