#!/usr/bin/env python3
"""Descarga álbumes desde un .txt «Artista - Álbum».

Uso:
  cd herramienta
  python download_albums.py ~/Música/Albunes/Albunes\\ variados.txt
  python download_albums.py lista.txt --out ~/Música/Albunes
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.albums import download_albums_from_list
from core.config import load_config


def main() -> int:
    cfg = load_config()
    default_out = str(Path(cfg.get("library_dir", "~/Música")).expanduser() / "Albunes")
    ap = argparse.ArgumentParser(description="Descargar álbumes (Deezer tracklist + yt-dlp)")
    ap.add_argument("lista", help="TXT con líneas Artista - Álbum")
    ap.add_argument("--out", default=None, help=f"Carpeta base (default: padre del txt o {default_out})")
    ap.add_argument("--bitrate", default=cfg.get("bitrate", "256k"))
    ap.add_argument("--skip-prepare", action="store_true")
    args = ap.parse_args()

    lista = Path(args.lista).expanduser()
    if not lista.is_file():
        print(f"No existe: {lista}", file=sys.stderr)
        return 1

    results = download_albums_from_list(
        lista,
        base_dir=Path(args.out).expanduser() if args.out else None,
        bitrate=args.bitrate,
        log=print,
        prepare=not args.skip_prepare,
    )
    ok = sum(1 for r in results if r.get("ok"))
    print(f"\nResumen: {ok}/{len(results)} álbumes OK")
    for r in results:
        status = "OK" if r.get("ok") else "FAIL"
        print(
            f"  [{status}] {r.get('artist')} — {r.get('album')} "
            f"→ {r.get('folder', r.get('reason', ''))}"
        )
    return 0 if ok == len(results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
