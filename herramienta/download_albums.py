#!/usr/bin/env python3
"""Descarga álbumes desde un .txt «Artista - Álbum».

Uso:
  cd herramienta
  python download_albums.py ~/Música/Albunes/Albunes\\ variados.txt --check
  python download_albums.py ~/Música/Albunes/Albunes\\ variados.txt --resume
  python download_albums.py lista.txt --out ~/Música/Albunes
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.albums import (
    check_albums_from_list,
    download_albums_from_list,
    format_album_verify_report,
)
from core.config import load_config


def main() -> int:
    cfg = load_config()
    default_out = str(Path(cfg.get("library_dir", "~/Música")).expanduser() / "Albunes")
    ap = argparse.ArgumentParser(description="Descargar álbumes (Deezer tracklist + yt-dlp)")
    ap.add_argument("lista", help="TXT con líneas Artista - Álbum")
    ap.add_argument(
        "--out",
        default=None,
        help=f"Carpeta base (default: padre del txt o {default_out})",
    )
    ap.add_argument("--bitrate", default=cfg.get("bitrate", "256k"))
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument(
        "--check",
        "--verify",
        action="store_true",
        help="Verificar colección: faltantes, duplicados, tags, huérfanas (no descarga)",
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="Solo completar pistas faltantes; omite álbumes ya completos",
    )
    args = ap.parse_args()

    lista = Path(args.lista).expanduser()
    if not lista.is_file():
        print(f"No existe: {lista}", file=sys.stderr)
        return 1

    out = Path(args.out).expanduser() if args.out else None

    if args.check:
        report = check_albums_from_list(lista, base_dir=out, log=print, deep=True)
        print("\n" + format_album_verify_report(report))
        counts = report.get("counts") or {}
        problems = (
            counts.get("partial", 0)
            + counts.get("missing", 0)
            + counts.get("no_deezer", 0)
            + counts.get("quality_problems", 0)
            + counts.get("collection_issues", 0)
        )
        return 0 if problems == 0 else 2

    results = download_albums_from_list(
        lista,
        base_dir=out,
        bitrate=args.bitrate,
        log=print,
        prepare=not args.skip_prepare,
        only_incomplete=args.resume,
    )
    ok = sum(1 for r in results if r.get("ok"))
    skipped = sum(1 for r in results if r.get("skipped_complete"))
    print(f"\nResumen: {ok}/{len(results)} álbumes OK ({skipped} ya completos)")
    for r in results:
        if r.get("skipped_complete"):
            status = "SKIP"
        else:
            status = "OK" if r.get("ok") else "FAIL"
        found = r.get("found")
        expected = r.get("expected") or r.get("tracks")
        extra = f" {found}/{expected}" if found is not None else ""
        print(
            f"  [{status}]{extra} {r.get('artist')} — {r.get('album')} "
            f"→ {r.get('folder', r.get('reason', ''))}"
        )
    return 0 if ok == len(results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
