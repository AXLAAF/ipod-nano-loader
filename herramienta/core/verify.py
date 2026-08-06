"""Verificación post-sincronización del iPod."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .config import load_config
from .detect import DeviceStatus, inspect_device


@dataclass
class VerifyReport:
    ok: bool
    status: DeviceStatus
    checks: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def _count_library_items(mount: Path) -> int | None:
    db = mount / "iPod_Control/iTunes/iTunes Library.itlp/Library.itdb"
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        with con:
            n = con.execute("SELECT COUNT(*) FROM item").fetchone()[0]
        con.close()
        return int(n)
    except sqlite3.Error:
        return None


def _count_orphans(mount: Path) -> int | None:
    """M4A en Music/F* no referenciados por Locations.itdb."""
    music = mount / "iPod_Control" / "Music"
    locations = (
        mount / "iPod_Control" / "iTunes" / "iTunes Library.itlp" / "Locations.itdb"
    )
    if not locations.is_file() or not music.is_dir():
        return None
    try:
        con = sqlite3.connect(f"file:{locations}?mode=ro", uri=True)
        with con:
            keep = {music / row[0] for row in con.execute("SELECT location FROM location")}
        con.close()
    except sqlite3.Error:
        return None
    orphans = 0
    for path in music.glob("F*/*"):
        if path.is_file() and path not in keep:
            orphans += 1
    return orphans


def verify_sync(min_files: int = 1, cfg: dict | None = None) -> VerifyReport:
    cfg = cfg or load_config()
    status = inspect_device(cfg)
    report = VerifyReport(ok=True, status=status)

    def check(cond: bool, good: str, bad: str) -> None:
        if cond:
            report.checks.append(good)
        else:
            report.failures.append(bad)
            report.ok = False

    check(status.mounted, "iPod montado", "iPod no montado")
    if not status.mounted:
        return report

    mount = Path(status.mount_path) if status.mount_path else None

    check(
        status.f_folders >= 50,
        f"Carpetas F00–F49 OK ({status.f_folders})",
        f"Faltan carpetas Fxx ({status.f_folders}/50)",
    )
    check(
        status.hashab_ok or status.hashinfo_ok,
        "Firma de DB disponible (libhashab / HashInfo)",
        "Falta libhashab (AUR: libhashab-git) — la DB no se puede firmar",
    )
    check(
        status.itunescdb_size > 0,
        f"iTunesCDB OK ({status.itunescdb_size} bytes)",
        "iTunesCDB vacío o ausente — el Nano mostrará 0 canciones",
    )
    check(
        status.itlp_ok,
        "Bases sqlite (iTunes Library.itlp) OK",
        "Faltan las bases sqlite que lee el Nano 6G — re-sincroniza",
    )
    check(
        status.music_files >= min_files,
        f"Archivos en Music/F*: {status.music_files}",
        f"Pocos/ningún archivo de audio ({status.music_files}, mínimo {min_files})",
    )
    check(
        status.sysinfo_ok,
        "SysInfo verificado",
        "SysInfo no verificado (model/serial)",
    )
    check(
        status.sysinfo_extended_ok,
        "SysInfoExtended OK (XML real)",
        "SysInfoExtended mínimo o ausente — usa Reparar",
    )

    if mount:
        items = _count_library_items(mount)
        if items is not None:
            check(
                items >= min_files,
                f"Pistas en Library.itdb: {items}",
                f"Library.itdb con pocas pistas ({items})",
            )
        orphans = _count_orphans(mount)
        if orphans is not None:
            check(
                orphans == 0,
                "Sin archivos huérfanos en Music/F*",
                f"{orphans} archivos huérfanos en Music/F* (sync con la herramienta actual los limpia)",
            )
        artwork = mount / "iPod_Control" / "Artwork"
        if artwork.is_dir():
            ithmb = list(artwork.glob("*.ithmb")) + list(artwork.glob("ArtworkDB*"))
            check(
                len(ithmb) > 0,
                f"Artwork presente ({len(ithmb)} archivos)",
                "Sin ArtworkDB/.ithmb — re-sincroniza tras Preparar con portadas",
            )
        if status.free_gb < 0.05:
            report.failures.append(
                f"Poco espacio libre ({status.free_gb:.2f} GB) — el Nano puede fallar al escribir"
            )
            report.ok = False
        else:
            report.checks.append(f"Espacio libre OK ({status.free_gb:.2f} GB)")

    return report


def format_report(report: VerifyReport) -> str:
    lines = []
    if report.status.mount_path:
        lines.append(f"Mount: {report.status.mount_path}")
        lines.append(
            f"Espacio: {report.status.free_gb:.2f} GB libres / "
            f"{report.status.total_gb:.2f} GB"
        )
    for c in report.checks:
        lines.append(f"✓ {c}")
    for f in report.failures:
        lines.append(f"✗ {f}")
    lines.append("RESULTADO: " + ("OK" if report.ok else "FALLÓ"))
    return "\n".join(lines)
