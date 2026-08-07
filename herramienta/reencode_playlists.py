#!/usr/bin/env python3
"""Re-codifica playlists locales a AAC iPod-safe y vuelve a Preparar tags/portadas.

Uso en tu máquina:
  cd herramienta
  python reencode_playlists.py                  # todas bajo ~/Música/Playlist
  python reencode_playlists.py Be ChilaMusic.org
  python reencode_playlists.py --dir ~/Música/Playlist/Be
  python reencode_playlists.py --skip-prepare   # solo re-encode
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import load_config
from core.download import reencode_folder_ipod_safe
from core.prepare import prepare_folder


def _playlist_dirs(base: Path, names: list[str] | None) -> list[Path]:
    if names:
        dirs: list[Path] = []
        for name in names:
            p = Path(name).expanduser()
            if not p.is_absolute():
                p = base / name
            if p.is_dir():
                dirs.append(p)
            else:
                print(f"AVISO: no existe carpeta {p}", file=sys.stderr)
        return dirs
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))


def main() -> int:
    cfg = load_config()
    library = Path(cfg.get("library_dir", "~/Música")).expanduser()
    default_base = library / "Playlist"
    bitrate = cfg.get("bitrate", "256k")

    ap = argparse.ArgumentParser(description="Re-encode AAC iPod-safe + Preparar")
    ap.add_argument(
        "playlists",
        nargs="*",
        help="Nombres bajo Playlist/ o rutas (default: todas)",
    )
    ap.add_argument(
        "--dir",
        action="append",
        default=[],
        help="Ruta absoluta/relativa extra a procesar",
    )
    ap.add_argument(
        "--base",
        default=str(default_base),
        help=f"Carpeta base de playlists (default: {default_base})",
    )
    ap.add_argument("--bitrate", default=bitrate)
    ap.add_argument(
        "--skip-prepare",
        action="store_true",
        help="Solo re-codificar (no restaurar tags/portadas)",
    )
    ap.add_argument(
        "--force-artwork",
        action="store_true",
        help="En Preparar, forzar re-descarga de portadas",
    )
    args = ap.parse_args()

    base = Path(args.base).expanduser()
    folders = _playlist_dirs(base, args.playlists or None)
    for extra in args.dir:
        p = Path(extra).expanduser()
        if p.is_dir() and p not in folders:
            folders.append(p)

    if not folders:
        print(f"No hay carpetas que procesar bajo {base}", file=sys.stderr)
        return 1

    print(f"Base: {base}")
    print(f"Bitrate: {args.bitrate}")
    print(f"Playlists ({len(folders)}):")
    for d in folders:
        n = len(list(d.glob("*.m4a"))) + len(list(d.glob("*.M4A")))
        print(f"  - {d}  ({n} m4a)")

    total_ok = total_fail = 0
    for folder in folders:
        m4a = sorted(folder.glob("*.m4a")) + sorted(folder.glob("*.M4A"))
        if not m4a:
            print(f"\n=== {folder.name}: vacía, se omite ===")
            continue
        print(f"\n=== Re-encode: {folder} ({len(m4a)} archivos) ===")
        ok, fail = reencode_folder_ipod_safe(
            folder, bitrate=args.bitrate, log=print
        )
        total_ok += ok
        total_fail += fail
        if args.skip_prepare:
            continue
        print(f"=== Preparar tags/portadas: {folder.name} ===")
        p_ok, p_fail = prepare_folder(
            folder, force_artwork=args.force_artwork, log=print
        )
        print(f"Preparar: ok={p_ok} fail={p_fail}")

    print(f"\nListo. Re-encode: ok={total_ok} fail={total_fail}")
    print(
        "Siguiente: sincroniza al iPod con «Reemplazar base» "
        "(si no, se quedan los AAC viejos en el dispositivo)."
    )
    return 0 if total_fail == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
