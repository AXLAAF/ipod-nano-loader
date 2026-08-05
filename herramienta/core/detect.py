"""Detección y reparación de la estructura del iPod Nano 6G."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import NATIVE_BIN, load_config

LogFn = Callable[[str], None]

HASHAB_PATH = Path("/usr/lib/libgpod/libhashab.so")


@dataclass
class DeviceStatus:
    mounted: bool = False
    mount_path: Path | None = None
    mount_name: str | None = None
    free_bytes: int = 0
    total_bytes: int = 0
    itunesdb_size: int = 0
    itunescdb_size: int = 0
    itunescdb_ok: bool = False
    hashinfo_ok: bool = False
    hashinfo_size: int = 0
    hashab_ok: bool = False
    itlp_ok: bool = False
    f_folders: int = 0
    music_files: int = 0
    sysinfo_ok: bool = False
    sysinfo_extended_ok: bool = False
    sysinfo_path: Path | None = None
    issues: list[str] = field(default_factory=list)

    @property
    def free_gb(self) -> float:
        return self.free_bytes / (1024**3)

    @property
    def total_gb(self) -> float:
        return self.total_bytes / (1024**3)


def _candidates(cfg: dict | None = None) -> list[Path]:
    cfg = cfg or load_config()
    base = Path(cfg.get("mount_base", "/run/media/axelmc"))
    names = cfg.get("mount_names", ["IPOD DE AXL", "IPOD"])
    return [base / name for name in names]


def find_mount(cfg: dict | None = None) -> Path | None:
    for path in _candidates(cfg):
        if path.is_dir() and (path / "iPod_Control").exists():
            return path
    # Fallback: any mounted volume under mount_base with iPod_Control
    cfg = cfg or load_config()
    base = Path(cfg.get("mount_base", "/run/media/axelmc"))
    if base.is_dir():
        for child in base.iterdir():
            if child.is_dir() and (child / "iPod_Control").exists():
                return child
    return None


def _dir_size_stats(path: Path) -> tuple[int, int]:
    usage = shutil.disk_usage(path)
    return usage.free, usage.total


def _count_f_folders(music: Path) -> int:
    if not music.is_dir():
        return 0
    return sum(1 for i in range(50) if (music / f"F{i:02d}").is_dir())


def _count_music_files(music: Path) -> int:
    if not music.is_dir():
        return 0
    n = 0
    for folder in music.glob("F*"):
        if folder.is_dir():
            n += sum(1 for p in folder.iterdir() if p.is_file())
    return n


def _check_sysinfo(mount: Path, cfg: dict) -> tuple[bool, Path | None]:
    device = mount / "iPod_Control" / "Device"
    for name in ("SysInfo", "SysInfoExtended"):
        path = device / name
        if not path.is_file():
            continue
        text = path.read_text(errors="ignore")
        serial = cfg.get("serial", "")
        model = cfg.get("model", "")
        ok = (serial in text or serial.lower() in text.lower()) and (
            model in text or "C525" in text
        )
        return ok, path
    return False, None


def inspect_device(cfg: dict | None = None) -> DeviceStatus:
    cfg = cfg or load_config()
    status = DeviceStatus()
    mount = find_mount(cfg)
    if not mount:
        status.issues.append("iPod no montado (busca IPOD / IPOD DE AXL)")
        return status

    status.mounted = True
    status.mount_path = mount
    status.mount_name = mount.name
    status.free_bytes, status.total_bytes = _dir_size_stats(mount)

    itunes = mount / "iPod_Control" / "iTunes"
    device = mount / "iPod_Control" / "Device"
    db = itunes / "iTunesDB"
    cdb = itunes / "iTunesCDB"
    hashinfo = device / "HashInfo"
    status.itunesdb_size = db.stat().st_size if db.is_file() else 0
    status.itunescdb_size = cdb.stat().st_size if cdb.is_file() else 0
    status.itunescdb_ok = status.itunescdb_size > 0
    status.hashinfo_size = hashinfo.stat().st_size if hashinfo.is_file() else 0
    status.hashinfo_ok = status.hashinfo_size > 0
    status.hashab_ok = HASHAB_PATH.is_file()
    itlp = itunes / "iTunes Library.itlp" / "Library.itdb"
    status.itlp_ok = itlp.is_file() and itlp.stat().st_size > 0

    music = mount / "iPod_Control" / "Music"
    status.f_folders = _count_f_folders(music)
    status.music_files = _count_music_files(music)
    status.sysinfo_ok, status.sysinfo_path = _check_sysinfo(mount, cfg)

    ext = device / "SysInfoExtended"
    if ext.is_file():
        head = ext.read_bytes()[:200]
        status.sysinfo_extended_ok = b"<" in head  # XML/plist
    else:
        status.sysinfo_extended_ok = False

    if status.f_folders < 50:
        status.issues.append(f"Faltan carpetas F00–F49 ({status.f_folders}/50)")
    if not status.hashab_ok and not status.hashinfo_ok:
        status.issues.append(
            "Falta libhashab (AUR: libhashab-git) — sin él libgpod no puede "
            "firmar la base del Nano 6G (hashAB)."
        )
    if not status.itunescdb_ok:
        status.issues.append("iTunesCDB ausente o vacío (el Nano 6G mostrará 0 canciones)")
    if not status.sysinfo_ok:
        status.issues.append("SysInfo incompleto o no verificado")
    if not status.sysinfo_extended_ok or _sysinfo_extended_minimal(mount):
        status.issues.append(
            "SysInfoExtended ausente o mínimo — usar Reparar para leerlo del iPod por USB"
        )
    return status


def _sysinfo_extended_minimal(mount: Path) -> bool:
    ext = mount / "iPod_Control" / "Device" / "SysInfoExtended"
    return not ext.is_file() or ext.stat().st_size < 1000


def refresh_sysinfo_extended(mount: Path, log: LogFn | None = None) -> bool:
    """Lee el SysInfoExtended real del iPod vía USB (ipod-read-sysinfo-extended)."""
    result = subprocess.run(["lsusb"], capture_output=True, text=True)
    for line in result.stdout.splitlines():
        if "05ac" in line.lower() and "ipod" in line.lower():
            parts = line.split()
            bus, dev = int(parts[1]), int(parts[3].rstrip(":"))
            res = subprocess.run(
                ["ipod-read-sysinfo-extended", str(bus), str(dev), str(mount)],
                capture_output=True,
                text=True,
            )
            ok = res.returncode == 0 and not _sysinfo_extended_minimal(mount)
            if log:
                log(
                    f"SysInfoExtended {'actualizado' if ok else 'no se pudo leer'} "
                    f"vía USB (bus {bus} dev {dev})"
                )
            return ok
    if log:
        log("No se encontró el iPod por USB (lsusb)")
    return False


def ensure_music_folders(mount: Path, log: LogFn | None = None) -> None:
    music = mount / "iPod_Control" / "Music"
    music.mkdir(parents=True, exist_ok=True)
    for i in range(50):
        (music / f"F{i:02d}").mkdir(parents=True, exist_ok=True)
    (mount / "iPod_Control" / "iTunes").mkdir(parents=True, exist_ok=True)
    (mount / "iPod_Control" / "Device").mkdir(parents=True, exist_ok=True)
    if log:
        log("Carpetas F00–F49 e iTunes/Device listas")


def write_sysinfo(mount: Path, cfg: dict | None = None, log: LogFn | None = None) -> None:
    """Actualiza solo SysInfo (texto). Nunca sobrescribe SysInfoExtended XML ni HashInfo."""
    cfg = cfg or load_config()
    device = mount / "iPod_Control" / "Device"
    device.mkdir(parents=True, exist_ok=True)

    path = device / "SysInfo"
    lines: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(errors="ignore").splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                lines[k.strip()] = v.strip()
    lines["ModelNumStr"] = cfg["model"]
    lines["FirewireGuid"] = cfg["firewire_guid"]
    lines["SerialNum"] = cfg["serial"]
    path.write_text("\n".join(f"{k}: {v}" for k, v in lines.items()) + "\n")
    if log:
        log(f"Actualizado SysInfo")

    ext = device / "SysInfoExtended"
    if ext.is_file():
        head = ext.read_bytes()[:64]
        if b"<" not in head and b"ModelNumStr" in head:
            if log:
                log(
                    "AVISO: SysInfoExtended parece texto plano (debería ser XML). "
                    "No se toca; regenera con iTunes o ipod-read-sysinfo-extended."
                )
    elif log:
        log("SysInfoExtended ausente (recomendado generarlo con iTunes / udev)")

    hashinfo = device / "HashInfo"
    if hashinfo.is_file():
        if log:
            log(f"HashInfo OK ({hashinfo.stat().st_size} bytes)")
    elif log:
        log(
            "AVISO: falta HashInfo — el Nano 6G no podrá firmar la DB. "
            "Restaura con iTunes una vez o recupera HashInfo de un backup."
        )


def try_extract_hashinfo(mount: Path, log: LogFn | None = None) -> bool:
    """Parsea la DB existente para que libgpod genere HashInfo si es posible."""
    binary = ensure_native_binary(log=log)
    # init-only without --replace will parse existing DB first
    cmd = [
        str(binary),
        "--mount",
        str(mount),
        "--init-only",
        "--device-name",
        mount.name,
    ]
    # Only parse+write if HashInfo missing but a CDB/DB from iTunes exists
    itunes = mount / "iPod_Control" / "iTunes"
    has_db = (itunes / "iTunesCDB").is_file() or (itunes / "iTunesDB").is_file()
    if not has_db:
        if log:
            log("No hay iTunesDB/CDB para extraer HashInfo")
        return False
    if log:
        log("Intentando extraer HashInfo desde DB existente…")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if log and result.stdout:
        for line in result.stdout.splitlines():
            log(line)
    if result.returncode != 0 and log and result.stderr:
        for line in result.stderr.splitlines():
            log(line)
    return (mount / "iPod_Control" / "Device" / "HashInfo").is_file()


def ensure_native_binary(log: LogFn | None = None) -> Path:
    if NATIVE_BIN.is_file() and os_access_exec(NATIVE_BIN):
        return NATIVE_BIN
    makefile_dir = NATIVE_BIN.parent
    if log:
        log("Compilando sync_ipod…")
    result = subprocess.run(
        ["make", "-C", str(makefile_dir)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"No se pudo compilar sync_ipod:\n{result.stdout}\n{result.stderr}"
        )
    if log:
        log(result.stdout.strip() or "sync_ipod compilado")
    return NATIVE_BIN


def os_access_exec(path: Path) -> bool:
    import os

    return os.access(path, os.X_OK)


def repair_structure(
    cfg: dict | None = None,
    init_db: bool = True,
    log: LogFn | None = None,
) -> DeviceStatus:
    cfg = cfg or load_config()
    mount = find_mount(cfg)
    if not mount:
        raise RuntimeError("iPod no montado")

    ensure_music_folders(mount, log=log)
    write_sysinfo(mount, cfg, log=log)

    if _sysinfo_extended_minimal(mount):
        refresh_sysinfo_extended(mount, log=log)

    if not HASHAB_PATH.is_file():
        if log:
            log(
                "AVISO: falta libhashab. Instálalo con: paru -S libhashab-git "
                "— sin él la base no se firma y el Nano mostrará 0 canciones."
            )

    if init_db:
        binary = ensure_native_binary(log=log)
        cmd = [
            str(binary),
            "--mount",
            str(mount),
            "--init-only",
            "--replace",
            "--device-name",
            cfg.get("device_playlist_name", mount.name),
            "--model",
            cfg["model"],
            "--firewire-guid",
            cfg["firewire_guid"],
            "--serial",
            cfg["serial"],
        ]
        if log:
            log("Inicializando DB vacía (conservando HashInfo)…")
        result = subprocess.run(cmd, capture_output=True, text=True)
        if log and result.stdout:
            for line in result.stdout.splitlines():
                log(line)
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(err or "Fallo al inicializar DB")

    return inspect_device(cfg)
