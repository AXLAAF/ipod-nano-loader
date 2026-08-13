#!/usr/bin/env python3
"""Descarga álbum/playlist de Spotify.

Por defecto usa Spotdown (spotdown.org) — no requiere Premium ni Client ID.
Opcional: --backend spotify (API oficial, necesita Premium + credenciales).

Playlists → ~/Música/Playlist/<nombre>/
Álbumes   → ~/Música/Albunes/<Artista - Álbum>/

Uso:
  cd herramienta
  python download_spotify.py "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
  python download_spotify.py "https://open.spotify.com/album/…"
  python download_spotify.py --meta-only "https://open.spotify.com/album/…"

Importante: pega el link real (Spotify → Compartir). No uses TU_LINK / TU_ID_REAL.

Deps (Fish o bash; evita paru python-cloudscraper):
  python -m venv .venv
  source .venv/bin/activate.fish   # fish
  # source .venv/bin/activate      # bash/zsh
  pip install -r requirements.txt
  # o sin activar: .venv/bin/pip install -r requirements.txt
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import load_config


def main() -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(
        description="Descargar Spotify → Playlist/Albunes (Spotdown por defecto)"
    )
    ap.add_argument("url", help="Link open.spotify.com de álbum o playlist")
    ap.add_argument("--bitrate", default=cfg.get("bitrate", "256k"))
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument(
        "--backend",
        choices=("spotdown", "spotify"),
        default="spotdown",
        help="spotdown = sin Premium (default); spotify = API oficial",
    )
    ap.add_argument(
        "--meta-only",
        action="store_true",
        help="Solo listar pistas (no descarga)",
    )
    args = ap.parse_args()

    if args.meta_only:
        if args.backend == "spotify":
            from core.spotify import resolve_spotify_url

            meta = resolve_spotify_url(args.url, cfg=cfg)
        else:
            from core.spotdown import resolve_spotdown

            meta = resolve_spotdown(args.url, log=print)
        print(f"{meta['kind']}: {meta.get('name')} ({len(meta.get('tracks') or [])})")
        for t in meta.get("tracks") or []:
            print(f"  {int(t['number']):02d}. {t.get('query') or t.get('title')}")
        return 0

    if args.backend == "spotify":
        from core.spotify import download_spotify_url

        result = download_spotify_url(
            args.url,
            bitrate=args.bitrate,
            log=print,
            prepare=not args.skip_prepare,
        )
    else:
        from core.spotdown import download_spotify_via_spotdown

        result = download_spotify_via_spotdown(
            args.url,
            bitrate=args.bitrate,
            log=print,
            prepare=not args.skip_prepare,
        )

    print(
        f"\n[{'OK' if result.get('ok') else 'FAIL'}] "
        f"{result.get('backend', args.backend)} {result.get('kind')} "
        f"«{result.get('name')}» → {result.get('folder')} "
        f"({result.get('tracks')} pistas)"
    )
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
