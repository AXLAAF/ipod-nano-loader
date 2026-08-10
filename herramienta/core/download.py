"""Descarga de audio AAC 256k con yt-dlp."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Callable, Iterable

from .config import load_config

LogFn = Callable[[str], None]

_AUDIO_EXTS = {".m4a", ".mp4", ".m4b", ".aac", ".webm", ".opus", ".ogg", ".mp3"}


def parse_song_list(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return lines


def load_list_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix.lower() == ".xspf":
        titles = re.findall(r"<title>(.*?)</title>", text, flags=re.I | re.S)
        cleaned = [t.strip() for t in titles[1:] if t.strip()]
        if cleaned:
            return cleaned
        locs = re.findall(r"<location>(.*?)</location>", text, flags=re.I | re.S)
        return [l.strip() for l in locs if l.strip()]
    return parse_song_list(text)


def safe_filename(query: str, max_len: int = 160) -> str:
    """Nombre de archivo limpio a partir de 'Artista - Título'."""
    name = query.strip()
    # '*' no es válido en FAT; 'v***a' → 'vxxxa' (evitar truncar a 'va').
    name = name.replace("*", "x")
    name = re.sub(r'[<>:"/\\|?]', "", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    return name or "track"


def _unique_path(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    n = 2
    while True:
        candidate = dest.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def _norm_key(s: str) -> str:
    s = s.casefold()
    s = s.replace("*", "x")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^\w\s]", " ", s, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip()


def find_existing_m4a(output_dir: Path, query: str) -> Path | None:
    """M4A ya descargado para esta query (nombre exacto o fuzzy).

    También reconoce nombres de álbum con prefijo de pista:
    «01 - Artista - Título.m4a».
    """
    target = output_dir / f"{safe_filename(query)}.m4a"
    if target.is_file() and target.stat().st_size > 50_000:
        return target
    want = _norm_key(safe_filename(query))
    if not want:
        return None
    # Sin número inicial por si el query viniera como "01 - Artista - Título"
    want_bare = _norm_key(re.sub(r"^\d+\s+", "", want)).strip()
    best: Path | None = None
    for path in output_dir.glob("*.m4a"):
        if path.stat().st_size <= 50_000:
            continue
        got = _norm_key(path.stem)
        got_bare = _norm_key(re.sub(r"^\d+\s+", "", got)).strip()
        if (
            got == want
            or want in got
            or got in want
            or (want_bare and (got_bare == want_bare or want_bare in got_bare or got_bare in want_bare))
        ):
            best = path
            break
    return best


def _search_queries(query: str) -> list[str]:
    """Variantes de búsqueda si yt-dlp no deja archivo usable."""
    base = query.strip()
    variants = [base]
    # Quita feat. para búsquedas más simples
    no_feat = re.sub(r"(?i)\s*\((?:ft|feat|featuring)\.?\s*[^)]+\)", "", base)
    no_feat = re.sub(r"(?i)\s+(?:ft|feat|featuring)\.?\s+.+$", "", no_feat)
    no_feat = re.sub(r"\s+", " ", no_feat).strip(" -")
    if no_feat and no_feat.casefold() != base.casefold():
        variants.append(no_feat)
    # Sin puntuación ruidosa / censura
    soft = base.replace("*", "").replace("$", "s").replace(".", " ")
    soft = re.sub(r"\s+", " ", soft).strip()
    if soft and soft not in variants:
        variants.append(soft)
    # Solo "Artista Título" sin guión
    parts = [p.strip() for p in re.split(r"\s+-\s+", base, maxsplit=1) if p.strip()]
    if len(parts) == 2:
        variants.append(f"{parts[0]} {parts[1]}")
        # Primer artista + título
        first = re.split(r"\s*,\s*|\s+&\s+", parts[0])[0].strip()
        if first:
            variants.append(f"{first} {parts[1]}")
    # Dedup
    seen: set[str] = set()
    out: list[str] = []
    for v in variants:
        key = v.casefold()
        if v and key not in seen:
            seen.add(key)
            out.append(v)
    return out


def ipod_aac_args(bitrate: str) -> list[str]:
    """Flags AAC compatibles con Nano 6G (sin PNS; 44.1 kHz stereo LC).

    El AAC de ffmpeg activa PNS por defecto; el decodificador HW del Nano no lo
    soporta bien y produce pitidos/zumbidos cortos (a menudo en un solo oído).
    """
    return [
        "-c:a",
        "aac",
        "-b:a",
        bitrate,
        "-ar",
        "44100",
        "-ac",
        "2",
        "-profile:a",
        "aac_low",
        "-aac_pns",
        "0",
        "-movflags",
        "+faststart",
    ]


def _ffmpeg_to_m4a(src: Path, dest: Path, bitrate: str) -> bool:
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(src),
            "-vn",
            *ipod_aac_args(bitrate),
            str(dest),
        ],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and dest.is_file() and dest.stat().st_size > 50_000


def reencode_folder_ipod_safe(
    folder: Path,
    bitrate: str | None = None,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[int, int]:
    """Re-codifica todos los .m4a de una carpeta a AAC-LC iPod-safe (in-place)."""
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    files = sorted(folder.glob("*.m4a")) + sorted(folder.glob("*.M4A"))
    # Dedup case-insensitive paths
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in files:
        key = path.resolve()
        if key not in seen:
            seen.add(key)
            unique.append(path)

    ok = 0
    fail = 0
    if log:
        log(f"Re-encode iPod-safe: {len(unique)} archivos @ {bitrate}")
    for path in unique:
        if cancel_check and cancel_check():
            if log:
                log("Re-encode cancelado")
            break
        tmp = path.with_name(f".reenc_{path.stem}.m4a")
        try:
            if not _ffmpeg_to_m4a(path, tmp, bitrate):
                fail += 1
                tmp.unlink(missing_ok=True)
                if log:
                    log(f"FAIL re-encode: {path.name}")
                continue
            tmp.replace(path)
            ok += 1
            if log:
                log(f"OK re-encode: {path.name}")
        except OSError as exc:
            fail += 1
            tmp.unlink(missing_ok=True)
            if log:
                log(f"FAIL re-encode: {path.name} → {exc}")
    if log:
        log(f"Re-encode listo: ok={ok} fail={fail}")
    return ok, fail


def _find_download_product(output_dir: Path, stamp: int, before: float) -> Path | None:
    """Localiza el archivo que dejó yt-dlp (m4a u otro audio temporal)."""
    # Prefijo .dl_<stamp>_
    stamped = sorted(
        output_dir.glob(f".dl_{stamp}_*"),
        key=lambda p: p.stat().st_mtime if p.is_file() else 0,
        reverse=True,
    )
    for cand in stamped:
        if cand.is_file() and cand.suffix.lower() in _AUDIO_EXTS and cand.stat().st_size > 10_000:
            return cand

    # Cualquier audio nuevo en la carpeta
    newest: Path | None = None
    newest_mtime = before - 0.001
    for path in output_dir.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() not in _AUDIO_EXTS:
            continue
        if path.name.startswith(".") and f".dl_{stamp}_" not in path.name:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime >= newest_mtime and path.stat().st_size > 10_000:
            newest = path
            newest_mtime = mtime
    return newest


def _run_ytdlp(
    query: str,
    outtmpl: str,
    bitrate: str,
    *,
    default_search: str = "ytsearch1",
) -> tuple[int, str, str]:
    # Si ya viene con prefijo de extractor (ytsearch1:, scsearch1:), no forzar otro.
    search_args: list[str] = []
    if not re.match(r"^(yt|sc)search\d*:", query):
        search_args = ["--default-search", default_search]
    cmd = [
        "yt-dlp",
        "--extractor-args",
        "youtube:player_client=android,mweb,web",
        *search_args,
        "-f",
        "bestaudio/best",
        "-x",
        "--audio-format",
        "m4a",
        "--audio-quality",
        "0",
        # Nano 6G: AAC-LC 44.1 kHz stereo, PNS off (evita pitidos/zumbidos).
        "--postprocessor-args",
        "ExtractAudio:" + " ".join(ipod_aac_args(bitrate)),
        "--embed-thumbnail",
        "--embed-metadata",
        "--no-playlist",
        "--no-mtime",
        "--print",
        "after_move:filepath",
        "--print",
        "filepath",
        "-o",
        outtmpl,
        query,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode, result.stdout or "", result.stderr or ""


def _attempt_specs(query: str) -> list[tuple[str, str]]:
    """(search_string, label) — YouTube primero, SoundCloud si YT no indexa."""
    specs: list[tuple[str, str]] = []
    for v in _search_queries(query):
        specs.append((v, "youtube"))
        specs.append((f"ytsearch1:{v} audio", "youtube"))
        specs.append((f"ytsearch1:{v} video oficial", "youtube"))
    # SoundCloud: útil para underground MX / Six Sex cuando ytsearch devuelve 0.
    for v in _search_queries(query)[:3]:
        specs.append((f"scsearch1:{v}", "soundcloud"))
    # Dedup
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for q, label in specs:
        if q not in seen:
            seen.add(q)
            out.append((q, label))
    return out


def _path_from_ytdlp_output(stdout: str) -> Path | None:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        # yt-dlp a veces imprime varias rutas; coger la que exista
        path = Path(line)
        if path.is_file():
            return path
    return None


def download_songs(
    queries: Iterable[str],
    output_dir: Path,
    bitrate: str | None = None,
    log: LogFn | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[int, int]:
    cfg = load_config()
    bitrate = bitrate or cfg.get("bitrate", "256k")
    output_dir.mkdir(parents=True, exist_ok=True)

    query_list = [q.strip() for q in queries if q and str(q).strip()]
    # Export para Preparar: no pisar una lista más completa ya existente.
    if query_list:
        export_path = output_dir / "canciones.txt"
        try:
            existing_n = 0
            if export_path.is_file():
                existing_n = sum(
                    1
                    for line in export_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if line.strip() and not line.startswith("#")
                )
            if existing_n < len(query_list):
                export_path.write_text("\n".join(query_list) + "\n", encoding="utf-8")
                if log:
                    log(f"Export guardado: {export_path} ({len(query_list)} entradas)")
            elif log and existing_n:
                log(f"Export conservado: {export_path} ({existing_n} entradas)")
        except OSError as exc:
            if log:
                log(f"No se pudo escribir canciones.txt: {exc}")

    ok = 0
    fail = 0
    skipped = 0
    for query in query_list:
        if cancel_check and cancel_check():
            if log:
                log("Descarga cancelada")
            break

        target = output_dir / f"{safe_filename(query)}.m4a"
        existing = find_existing_m4a(output_dir, query)
        if existing is not None:
            # Unifica nombre al de la lista si era fuzzy (p. ej. v***a → vxxxa).
            if existing.resolve() != target.resolve():
                if not target.exists():
                    existing.rename(target)
                    existing = target
            skipped += 1
            ok += 1
            if log:
                log(f"YA EXISTE: {existing.name}")
            continue

        if log:
            log(f"Buscando: {query}")

        downloaded: Path | None = None
        last_err = ""
        for search_q, source in _attempt_specs(query):
            stamp = int(time.time() * 1000) % 10_000_000
            outtmpl = str(output_dir / f".dl_{stamp}_%(id)s.%(ext)s")
            before = time.time()
            default = "scsearch1" if source == "soundcloud" else "ytsearch1"
            code, stdout, stderr = _run_ytdlp(
                search_q, outtmpl, bitrate, default_search=default
            )
            # Playlist vacía (típico de ytsearch sin hits) → siguiente variante
            combined = (stdout + "\n" + stderr).lower()
            if "downloading 0 items" in combined:
                last_err = f"sin resultados ({source}): {search_q}"
                for junk in output_dir.glob(f".dl_{stamp}_*"):
                    junk.unlink(missing_ok=True)
                continue

            candidate = _path_from_ytdlp_output(stdout)
            if candidate is None:
                candidate = _find_download_product(output_dir, stamp, before)

            if candidate and candidate.is_file():
                # Siempre pasar por ffmpeg iPod-safe: yt-dlp a veces copia un
                # AAC de YouTube con PNS (pitidos en el Nano).
                tmp_m4a = output_dir / f".dl_{stamp}_conv.m4a"
                if _ffmpeg_to_m4a(candidate, tmp_m4a, bitrate):
                    if candidate.resolve() != tmp_m4a.resolve():
                        candidate.unlink(missing_ok=True)
                    downloaded = tmp_m4a
                else:
                    last_err = f"no se pudo convertir {candidate.suffix} a m4a iPod-safe"
                    if candidate.resolve() != tmp_m4a.resolve():
                        candidate.unlink(missing_ok=True)
                    tmp_m4a.unlink(missing_ok=True)
                    continue
                if log and (search_q != query or source != "youtube"):
                    log(f"  (vía {source}: {search_q})")
                break

            for junk in output_dir.glob(f".dl_{stamp}_*"):
                junk.unlink(missing_ok=True)
            if code != 0:
                err_lines = (stderr or stdout).strip().splitlines()
                last_err = err_lines[-1] if err_lines else f"yt-dlp exit {code}"
                # DRM de SoundCloud u otros → seguir con la siguiente fuente
                if "drm" in last_err.lower():
                    continue
            else:
                last_err = f"sin archivo de audio ({source})"

        if downloaded and downloaded.is_file():
            final = target if not target.exists() else _unique_path(target)
            if downloaded.resolve() != final.resolve():
                downloaded.rename(final)
            # Limpia otros .dl_ huérfanos recientes
            for junk in output_dir.glob(".dl_*"):
                try:
                    if junk.is_file() and time.time() - junk.stat().st_mtime < 120:
                        junk.unlink(missing_ok=True)
                except OSError:
                    pass
            if log:
                log(f"OK: {query} → {final.name}")
            ok += 1
        else:
            fail += 1
            if log:
                log(f"FAIL: {query} → {last_err or 'error desconocido'}")

    if log and skipped:
        log(f"Omitidas (ya existían): {skipped}")
    if log:
        log(f"Listo: ({ok}, {fail}) — en disco: {len(list(output_dir.glob('*.m4a')))} M4A")
    return ok, fail
