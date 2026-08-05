"""Verificación post-sincronización."""

from __future__ import annotations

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
