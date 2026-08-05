"""Ventana principal del iPod Nano Loader."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import load_config
from core.detect import inspect_device
from core.download import load_list_file, parse_song_list
from core.verify import format_report, verify_sync
from ui.workers import (
    LogWorker,
    run_download,
    run_eject,
    run_prepare,
    run_repair,
    run_sync,
)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("iPod Nano Loader — MC525")
        self.resize(920, 680)
        self.cfg = load_config()
        self._worker: LogWorker | None = None

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        header = QLabel("iPod Nano Loader")
        header_font = QFont()
        header_font.setPointSize(18)
        header_font.setBold(True)
        header.setFont(header_font)
        sub = QLabel("Pipeline completo: descarga → tags → sync dual DB → verificar → eject")
        sub.setStyleSheet("color: #666;")
        layout.addWidget(header)
        layout.addWidget(sub)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, stretch=1)

        self.tabs.addTab(self._build_device_tab(), "1. Dispositivo")
        self.tabs.addTab(self._build_download_tab(), "2. Descargar")
        self.tabs.addTab(self._build_prepare_tab(), "3. Preparar")
        self.tabs.addTab(self._build_sync_tab(), "4. Sincronizar")
        self.tabs.addTab(self._build_verify_tab(), "5. Verificar y expulsar")

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setPlaceholderText("Registro de operaciones…")
        mono = QFont("Cascadia Code")
        if not mono.exactMatch():
            mono = QFont("monospace")
        mono.setPointSize(10)
        self.log.setFont(mono)
        layout.addWidget(self.log, stretch=1)

        self.refresh_device()

    # --- logging / workers -------------------------------------------------
    def append_log(self, text: str) -> None:
        self.log.appendPlainText(text)
        self.log.moveCursor(QTextCursor.MoveOperation.End)

    def _busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _start_worker(self, job) -> None:
        if self._busy():
            QMessageBox.warning(self, "Ocupado", "Ya hay una operación en curso.")
            return
        self._worker = LogWorker(job, self)
        self._worker.log.connect(self.append_log)
        self._worker.failed.connect(self._on_fail)
        self._worker.finished_ok.connect(self._on_ok)
        self._worker.start()

    def _on_fail(self, msg: str) -> None:
        self.append_log(f"ERROR: {msg}")
        QMessageBox.critical(self, "Error", msg)
        self.refresh_device()

    def _on_ok(self, result) -> None:
        self.append_log(f"Listo: {result!r}")
        self.refresh_device()

    # --- Device tab --------------------------------------------------------
    def _build_device_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        self.device_info = QLabel("Buscando iPod…")
        self.device_info.setWordWrap(True)
        self.device_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box = QGroupBox("Estado")
        box_l = QVBoxLayout(box)
        box_l.addWidget(self.device_info)
        v.addWidget(box)

        row = QHBoxLayout()
        btn_refresh = QPushButton("Actualizar")
        btn_refresh.clicked.connect(self.refresh_device)
        btn_repair = QPushButton("Reparar estructura + DB vacía")
        btn_repair.clicked.connect(self._repair)
        row.addWidget(btn_refresh)
        row.addWidget(btn_repair)
        row.addStretch()
        v.addLayout(row)
        v.addStretch()
        return w

    def refresh_device(self) -> None:
        st = inspect_device(self.cfg)
        if not st.mounted:
            self.device_info.setText(
                "No montado.\nConecta el iPod y ábrelo en el gestor de archivos "
                f"(busca en {self.cfg.get('mount_base')} / "
                f"{', '.join(self.cfg.get('mount_names', []))})."
            )
            return
        issues = "\n".join(f"• {i}" for i in st.issues) if st.issues else "Ninguno"
        self.device_info.setText(
            f"Montaje: {st.mount_path}\n"
            f"Espacio: {st.free_gb:.2f} GB libres / {st.total_gb:.2f} GB\n"
            f"iTunesCDB: {st.itunescdb_size} bytes "
            f"{'OK' if st.itunescdb_ok else '⚠ VACÍO'}\n"
            f"Bases sqlite (.itlp): {'OK' if st.itlp_ok else '⚠ faltan'}\n"
            f"libhashab (firma hashAB): "
            f"{'OK' if st.hashab_ok else '⚠ FALTA (instala libhashab-git)'}\n"
            f"Carpetas Fxx: {st.f_folders}/50\n"
            f"Archivos en Music: {st.music_files}\n"
            f"SysInfo: {'OK' if st.sysinfo_ok else '⚠ revisar'}\n"
            f"SysInfoExtended: {'OK (XML)' if st.sysinfo_extended_ok else '⚠'}\n"
            f"Problemas:\n{issues}"
        )

    def _repair(self) -> None:
        self.append_log("--- Reparar estructura ---")
        self._start_worker(run_repair(init_db=True))

    # --- Download tab ------------------------------------------------------
    def _build_download_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        form = QFormLayout()
        self.dl_outdir = QLineEdit(
            str(Path(self.cfg["library_dir"]) / "Playlist" / "Nueva")
        )
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        browse.clicked.connect(self._browse_dl_out)
        out_row = QHBoxLayout()
        out_row.addWidget(self.dl_outdir)
        out_row.addWidget(browse)
        form.addRow("Carpeta destino", out_row)

        self.dl_bitrate = QLineEdit(self.cfg.get("bitrate", "256k"))
        form.addRow("Bitrate AAC", self.dl_bitrate)
        v.addLayout(form)

        self.dl_list = QPlainTextEdit()
        self.dl_list.setPlaceholderText(
            "Una canción por línea, p.ej.:\n"
            "Bad Bunny - Yonaguni\n"
            "Mora & JHAYCO - 512\n"
        )
        v.addWidget(self.dl_list, stretch=1)

        row = QHBoxLayout()
        btn_file = QPushButton("Cargar lista (.txt / .xspf)")
        btn_file.clicked.connect(self._load_list_file)
        btn_dl = QPushButton("Descargar con yt-dlp")
        btn_dl.clicked.connect(self._download)
        btn_cancel = QPushButton("Cancelar")
        btn_cancel.clicked.connect(self._cancel_worker)
        row.addWidget(btn_file)
        row.addWidget(btn_dl)
        row.addWidget(btn_cancel)
        row.addStretch()
        v.addLayout(row)
        return w

    def _browse_dl_out(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Carpeta destino", self.dl_outdir.text()
        )
        if path:
            self.dl_outdir.setText(path)

    def _load_list_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Lista de canciones",
            self.cfg["library_dir"],
            "Listas (*.txt *.xspf);;Todos (*)",
        )
        if not path:
            return
        songs = load_list_file(Path(path))
        self.dl_list.setPlainText("\n".join(songs))
        self.append_log(f"Cargadas {len(songs)} entradas desde {path}")

    def _download(self) -> None:
        queries = parse_song_list(self.dl_list.toPlainText())
        if not queries:
            QMessageBox.information(self, "Lista vacía", "Pega al menos una canción.")
            return
        out = Path(self.dl_outdir.text()).expanduser()
        self.append_log(f"--- Descargar {len(queries)} → {out} ---")
        self._start_worker(run_download(queries, out, self.dl_bitrate.text().strip()))

    def _cancel_worker(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self.append_log("Cancelación solicitada…")

    # --- Prepare tab -------------------------------------------------------
    def _build_prepare_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        form = QFormLayout()
        default = str(Path(self.cfg["library_dir"]) / "Playlist")
        self.prep_dir = QLineEdit(default)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        browse.clicked.connect(lambda: self._browse_into(self.prep_dir))
        row = QHBoxLayout()
        row.addWidget(self.prep_dir)
        row.addWidget(browse)
        form.addRow("Carpeta M4A", row)
        self.prep_force = QCheckBox("Forzar re-descarga de portadas")
        form.addRow("", self.prep_force)
        v.addLayout(form)

        help_l = QLabel(
            "Si la carpeta tiene un export de TuneMyMusic (.txt, 'Artista - Título'), "
            "se usa como fuente de verdad para los tags. La API de iTunes aporta "
            "álbum y portada oficial 600×600 solo con match confiable; se incrusta "
            "con atomicparsley. Marca 'Forzar' para reemplazar portadas de YouTube."
        )
        help_l.setWordWrap(True)
        v.addWidget(help_l)

        btn = QPushButton("Preparar metadatos y portadas")
        btn.clicked.connect(self._prepare)
        v.addWidget(btn)
        v.addStretch()
        return w

    def _browse_into(self, line: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(self, "Carpeta", line.text())
        if path:
            line.setText(path)

    def _browse_sync_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Carpeta fuente", self.sync_dir.text()
        )
        if path:
            self.sync_dir.setText(path)
            # Continuidad: la playlist del iPod se llama como la carpeta
            self.sync_playlist.setText(Path(path).name)

    def _prepare(self) -> None:
        folder = Path(self.prep_dir.text()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {folder}")
            return
        self.append_log(f"--- Preparar {folder} ---")
        self._start_worker(run_prepare(folder, self.prep_force.isChecked()))

    # --- Sync tab ----------------------------------------------------------
    def _build_sync_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        form = QFormLayout()
        default = str(Path(self.cfg["library_dir"]) / "Playlist")
        self.sync_dir = QLineEdit(default)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        browse.clicked.connect(self._browse_sync_dir)
        row = QHBoxLayout()
        row.addWidget(self.sync_dir)
        row.addWidget(browse)
        form.addRow("Carpeta fuente", row)

        self.sync_playlist = QLineEdit("")
        self.sync_playlist.setPlaceholderText(
            "(vacío = nombre de la carpeta fuente)"
        )
        form.addRow("Nombre playlist", self.sync_playlist)
        self.sync_replace = QCheckBox("Reemplazar base de datos (empezar de cero)")
        form.addRow("", self.sync_replace)
        v.addLayout(form)

        warn = QLabel(
            "Usa libgpod vía sync_ipod y escribe iTunesDB + iTunesCDB. "
            "No uses Rhythmbox para esta carga."
        )
        warn.setWordWrap(True)
        v.addWidget(warn)

        btn = QPushButton("Sincronizar al iPod")
        btn.clicked.connect(self._sync)
        v.addWidget(btn)
        v.addStretch()
        return w

    def _sync(self) -> None:
        source = Path(self.sync_dir.text()).expanduser()
        if not source.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {source}")
            return
        st = inspect_device(self.cfg)
        if not st.mounted:
            QMessageBox.warning(self, "iPod", "Conecta y monta el iPod primero.")
            return
        if not st.hashab_ok and not st.hashinfo_ok:
            QMessageBox.warning(
                self,
                "Falta libhashab",
                "El Nano 6G necesita libhashab para firmar la base de datos "
                "(sin él mostrará 0 canciones).\n\n"
                "Instálalo con:\n    paru -S libhashab-git\n\n"
                "y vuelve a intentar el sync.",
            )
            return
        self.append_log(f"--- Sync {source} → {st.mount_path} ---")
        self._start_worker(
            run_sync(source, self.sync_playlist.text().strip(), self.sync_replace.isChecked())
        )

    # --- Verify / eject ----------------------------------------------------
    def _build_verify_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        form = QFormLayout()
        self.min_files = QSpinBox()
        self.min_files.setRange(0, 100000)
        self.min_files.setValue(1)
        form.addRow("Mínimo archivos esperados", self.min_files)
        v.addLayout(form)

        self.verify_out = QPlainTextEdit()
        self.verify_out.setReadOnly(True)
        v.addWidget(self.verify_out, stretch=1)

        row = QHBoxLayout()
        btn_v = QPushButton("Verificar")
        btn_v.clicked.connect(self._verify)
        btn_e = QPushButton("Expulsar de forma segura")
        btn_e.clicked.connect(self._eject)
        row.addWidget(btn_v)
        row.addWidget(btn_e)
        row.addStretch()
        v.addLayout(row)
        return w

    def _verify(self) -> None:
        report = verify_sync(min_files=self.min_files.value(), cfg=self.cfg)
        text = format_report(report)
        self.verify_out.setPlainText(text)
        self.append_log("--- Verificar ---\n" + text)
        self.refresh_device()

    def _eject(self) -> None:
        report = verify_sync(min_files=self.min_files.value(), cfg=self.cfg)
        if not report.ok:
            ans = QMessageBox.question(
                self,
                "Verificación falló",
                "La verificación encontró problemas. ¿Expulsar de todos modos?\n\n"
                + format_report(report),
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.append_log("--- Expulsar ---")
        self._start_worker(run_eject())
