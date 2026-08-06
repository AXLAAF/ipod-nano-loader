"""Auditoría de carpetas locales: portadas Deezer, duplicados y tags."""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

LogFn = Callable[[str], None]

AUDIO_GLOBS = ("*.m4a", "*.M4A", "*.mp3", "*.MP3")


@dataclass
class TrackIssue:
    path: Path
    kind: str
    detail: str


@dataclass
class LibraryReport:
    folder: Path
    total: int = 0
    ok_covers: int = 0
    youtube_covers: int = 0
    no_cover: int = 0
    bad_genre: int = 0
    missing_albumartist: int = 0
    missing_album: int = 0
    duplicates: int = 0
    issues: list[TrackIssue] = field(default_factory=list)
    duplicate_groups: list[list[Path]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.no_cover == 0
            and self.youtube_covers == 0
            and self.duplicates == 0
            and self.bad_genre == 0
            and self.missing_albumartist == 0
        )


def _read_tags(path: Path) -> dict[str, str]:
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
        capture_output=True,
        text=True,
    )
    try:
        fmt = json.loads(result.stdout or "{}").get("format", {})
    except json.JSONDecodeError:
        return {}
    return {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}


def cover_dimensions(path: Path) -> tuple[int, int] | None:
    """Ancho×alto de la portada embebida, o None si no hay."""
    with tempfile.TemporaryDirectory(prefix="ipod_cov_") as td:
        out = Path(td) / "c.jpg"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(path),
                "-an",
                "-frames:v",
                "1",
                str(out),
            ],
            capture_output=True,
        )
        if not out.is_file() or out.stat().st_size == 0:
            return None
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(out),
            ],
            capture_output=True,
            text=True,
        )
        text = (probe.stdout or "").strip()
        if "," not in text:
            return None
        try:
            w, h = text.split(",", 1)
            return int(w), int(h)
        except ValueError:
            return None


def is_official_cover(path: Path) -> bool:
    """True si la portada es cuadrada 240×240 (salida de Preparar/Deezer)."""
    dims = cover_dimensions(path)
    return dims == (240, 240)


def list_audio(folder: Path) -> list[Path]:
    files: list[Path] = []
    for pattern in AUDIO_GLOBS:
        files.extend(folder.glob(pattern))
    return sorted(files)


def audit_folder(folder: Path, log: LogFn | None = None) -> LibraryReport:
    """Revisa portadas, tags y duplicados en una carpeta de playlist."""
    report = LibraryReport(folder=folder)
    files = list_audio(folder)
    report.total = len(files)
    if log:
        log(f"Auditando {folder} ({report.total} archivos)…")

    groups: dict[tuple[str, str], list[Path]] = defaultdict(list)

    for path in files:
        tags = _read_tags(path)
        title = (tags.get("title") or "").strip()
        artist = (tags.get("artist") or "").strip()
        album = (tags.get("album") or "").strip()
        albumartist = (
            tags.get("album_artist") or tags.get("albumartist") or ""
        ).strip()
        genre = (tags.get("genre") or "").strip()

        key = (title.casefold() or path.stem.casefold(), artist.casefold())
        groups[key].append(path)

        dims = cover_dimensions(path)
        if dims is None:
            report.no_cover += 1
            report.issues.append(
                TrackIssue(path, "sin_portada", "sin artwork embebido")
            )
        elif dims == (240, 240):
            report.ok_covers += 1
        else:
            report.youtube_covers += 1
            w, h = dims
            report.issues.append(
                TrackIssue(
                    path,
                    "portada_no_oficial",
                    f"{w}×{h} (esperado 240×240 Deezer)",
                )
            )

        if not genre or genre.lower() == "music":
            report.bad_genre += 1
            report.issues.append(
                TrackIssue(path, "genero", f"género={genre or '(vacío)'}")
            )
        if not albumartist:
            report.missing_albumartist += 1
            report.issues.append(TrackIssue(path, "albumartist", "falta albumartist"))
        if not album:
            report.missing_album += 1
            report.issues.append(TrackIssue(path, "album", "falta álbum"))

    for key, paths in groups.items():
        if len(paths) > 1 and key[0]:
            report.duplicates += len(paths) - 1
            report.duplicate_groups.append(paths)
            names = ", ".join(p.name for p in paths)
            report.issues.append(
                TrackIssue(paths[0], "duplicado", f"{len(paths)} copias: {names}")
            )

    if log:
        log(format_library_report(report))
    return report


def format_library_report(report: LibraryReport, max_issues: int = 40) -> str:
    lines = [
        f"Carpeta: {report.folder}",
        f"Archivos: {report.total}",
        f"Portadas Deezer 240×240: {report.ok_covers}",
        f"Portadas no oficiales (YouTube/otra): {report.youtube_covers}",
        f"Sin portada: {report.no_cover}",
        f"Género vacío/'Music': {report.bad_genre}",
        f"Sin albumartist: {report.missing_albumartist}",
        f"Sin álbum: {report.missing_album}",
        f"Duplicados (copias de más): {report.duplicates}",
        "RESULTADO: " + ("OK" if report.ok else "HAY PROBLEMAS"),
    ]
    if report.issues:
        lines.append("")
        lines.append(f"Detalle (máx. {max_issues}):")
        for issue in report.issues[:max_issues]:
            lines.append(f"  · [{issue.kind}] {issue.path.name}: {issue.detail}")
        if len(report.issues) > max_issues:
            lines.append(f"  … y {len(report.issues) - max_issues} más")
        if report.youtube_covers or report.no_cover:
            lines.append("")
            lines.append(
                "Sugerencia: Preparar con 'Forzar re-descarga de portadas' "
                "(o deja que Preparar detecte portadas ≠ 240×240)."
            )
        if report.duplicates:
            lines.append(
                "Sugerencia: usa 'Quitar duplicados' en Preparar antes del sync."
            )
    return "\n".join(lines)


def _has_artwork_quick(path: Path) -> bool:
    from shutil import which

    bin_name = which("atomicparsley") or which("AtomicParsley") or "atomicparsley"
    result = subprocess.run(
        [bin_name, str(path), "-t"], capture_output=True, text=True
    )
    text = (result.stdout or "") + (result.stderr or "")
    return "covr" in text.lower() or "cover art" in text.lower() or "artwork" in text.lower()


def dedupe_folder(
    folder: Path, log: LogFn | None = None, dry_run: bool = False
) -> tuple[int, int]:
    """Borra copias extra del mismo título+artista. Devuelve (borrados, grupos)."""
    groups: dict[tuple[str, str], list[Path]] = defaultdict(list)
    for path in list_audio(folder):
        tags = _read_tags(path)
        key = (
            (tags.get("title") or path.stem).casefold(),
            (tags.get("artist") or "").casefold(),
        )
        groups[key].append(path)

    removed = 0
    groups_hit = 0
    for key, paths in groups.items():
        if len(paths) < 2 or not key[0]:
            continue
        groups_hit += 1

        def score(p: Path) -> tuple:
            name_pen = (
                1
                if " (" in p.stem
                and p.stem.rsplit(" (", 1)[-1].rstrip(")").isdigit()
                else 0
            )
            art = 1 if is_official_cover(p) else (1 if _has_artwork_quick(p) else 0)
            return (art, -name_pen, p.stat().st_size, -len(p.name))

        paths.sort(key=score, reverse=True)
        keep = paths[0]
        if log:
            log(f"KEEP {keep.name}")
        for path in paths[1:]:
            if log:
                log(f"  DEL {path.name}")
            if not dry_run:
                path.unlink(missing_ok=True)
            removed += 1
    if log:
        left = len(list_audio(folder))
        log(f"Duplicados: {removed} borrados en {groups_hit} grupos; quedan {left}")
    return removed, groups_hit
