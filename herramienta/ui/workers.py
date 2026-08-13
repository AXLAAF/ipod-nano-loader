"""Workers en segundo plano para no congelar la GUI."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal


class LogWorker(QThread):
    log = Signal(str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def is_cancelled(self) -> bool:
        return self._cancel

    def run(self) -> None:
        try:
            result = self._fn(self.log.emit, self.is_cancelled)
            if not self._cancel:
                self.finished_ok.emit(result)
        except Exception as exc:  # noqa: BLE001 — mostrar en UI
            self.failed.emit(str(exc))


def run_download(queries: list[str], output_dir: Path, bitrate: str):
    from core.download import download_songs

    def job(log, cancel_check):
        return download_songs(
            queries, output_dir, bitrate=bitrate, log=log, cancel_check=cancel_check
        )

    return job


def run_download_albums(
    list_path: Path,
    base_dir: Path | None,
    bitrate: str,
    *,
    only_incomplete: bool = False,
):
    from core.albums import download_albums_from_list

    def job(log, cancel_check):
        return download_albums_from_list(
            list_path,
            base_dir=base_dir,
            bitrate=bitrate,
            log=log,
            cancel_check=cancel_check,
            prepare=True,
            only_incomplete=only_incomplete,
        )

    return job


def run_check_albums(list_path: Path, base_dir: Path | None):
    from core.albums import check_albums_from_list, format_album_verify_report

    def job(log, cancel_check):
        report = check_albums_from_list(
            list_path,
            base_dir=base_dir,
            log=log,
            cancel_check=cancel_check,
            deep=True,
        )
        text = format_album_verify_report(report)
        log("--- Resumen verificación ---\n" + text)
        return report

    return job


def run_spotify_download(url: str, bitrate: str, *, backend: str = "spotdown"):
    """backend: spotdown (default, sin Premium) | spotify (API oficial)."""

    def job(log, cancel_check):
        if backend == "spotify":
            from core.spotify import download_spotify_url

            return download_spotify_url(
                url,
                bitrate=bitrate,
                log=log,
                cancel_check=cancel_check,
                prepare=True,
            )
        from core.spotdown import download_spotify_via_spotdown

        return download_spotify_via_spotdown(
            url,
            bitrate=bitrate,
            log=log,
            cancel_check=cancel_check,
            prepare=True,
        )

    return job


def run_prepare(folder: Path, force: bool):
    from core.prepare import prepare_folder

    def job(log, cancel_check):
        return prepare_folder(
            folder, force_artwork=force, log=log, cancel_check=cancel_check
        )

    return job


def run_audit_library(folder: Path):
    from core.library_check import audit_folder

    def job(log, cancel_check):
        _ = cancel_check
        return audit_folder(folder, log=log)

    return job


def run_dedupe_library(folder: Path):
    from core.library_check import dedupe_folder

    def job(log, cancel_check):
        _ = cancel_check
        return dedupe_folder(folder, log=log)

    return job


def run_reencode_ipod(folder: Path, bitrate: str = "256k"):
    from core.download import reencode_folder_ipod_safe

    def job(log, cancel_check):
        return reencode_folder_ipod_safe(
            folder, bitrate=bitrate, log=log, cancel_check=cancel_check
        )

    return job


def run_sync(source: Path, playlist: str, replace: bool, collabs: str = "artists"):
    from core.sync import sync_folder

    def job(log, cancel_check):
        _ = cancel_check
        return sync_folder(
            source,
            playlist_name=playlist,
            replace=replace,
            log=log,
            collabs=collabs,
        )

    return job


def run_repair(init_db: bool):
    from core.detect import repair_structure

    def job(log, cancel_check):
        _ = cancel_check
        return repair_structure(init_db=init_db, log=log)

    return job


def run_eject():
    from core.eject import safe_eject

    def job(log, cancel_check):
        _ = cancel_check
        safe_eject(log=log)
        return True

    return job
