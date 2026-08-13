#!/usr/bin/env python3
"""Descarga álbum o playlist de Spotify por URL.

Playlists → ~/Música/Playlist/<nombre>/
Álbumes   → ~/Música/Albunes/<Artista - Álbum>/

Requiere Client ID/Secret en config.json o env SPOTIPY_CLIENT_ID/SECRET
(https://developer.spotify.com/dashboard). Playlists deben ser públicas.

Uso:
  cd herramienta
  pip install -r requirements.txt --user
  python download_spotify.py "https://open.spotify.com/playlist/…"
  python download_spotify.py "https://open.spotify.com/album/…"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import load_config
from core.spotify import download_spotify_url, resolve_spotify_url


def main() -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Descargar Spotify → Playlist/Albunes")
    ap.add_argument("url", help="Link open.spotify.com de álbum o playlist")
    ap.add_argument("--bitrate", default=cfg.get("bitrate", "256k"))
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument(
        "--meta-only",
        action="store_true",
        help="Solo listar pistas (no descarga)",
    )
    args = ap.parse_args()

    if args.meta_only:
        meta = resolve_spotify_url(args.url, cfg=cfg)
        print(f"{meta['kind']}: {meta.get('name')} ({len(meta.get('tracks') or [])})")
        for t in meta.get("tracks") or []:
            print(f"  {int(t['number']):02d}. {t['query']}")
        return 0

    result = download_spotify_url(
        args.url,
        bitrate=args.bitrate,
        log=print,
        prepare=not args.skip_prepare,
    )
    print(
        f"\n[{'OK' if result.get('ok') else 'FAIL'}] {result.get('kind')} "
        f"«{result.get('name')}» → {result.get('folder')} "
        f"({result.get('tracks')} pistas)"
    )
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
