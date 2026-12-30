"""Ventana principal del iPod Nano Loader — chrome estilo Cursor."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import load_config
from core.detect import inspect_device
from core.download import load_list_file, parse_song_list
from core.library_check import format_library_report
from core.verify import format_report, verify_sync
from ui.theme import load_fonts, stylesheet
from ui.workers import (
    LogWorker,
    run_audit_library,
    run_dedupe_library,
    run_check_albums,
    run_download,
    run_download_albums,
    run_eject,
    run_spotify_download,
    run_prepare,
    run_reencode_ipod,
    run_repair,
    run_sync,
)

# (clave, etiqueta corta activity bar, tooltip)
_NAV = (
    ("device", "Dispo", "Dispositivo"),
    ("download", "Bajar", "Descargar"),
    ("albums", "Album", "Álbumes"),
    ("prepare", "Tags", "Preparar"),
    ("sync", "Sync", "Sincronizar"),
    ("verify", "Check", "Verificar"),
)


def _path_row(line: QLineEdit, on_browse) -> QHBoxLayout:
    browse = QPushButton("…")
    browse.setObjectName("ghostBtn")
    browse.setFixedWidth(36)
    browse.clicked.connect(on_browse)
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(line, stretch=1)
    row.addWidget(browse)
    return row


def _hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("sectionHint")
    lab.setWordWrap(True)
    lab.setProperty("class", "help")
    return lab


def _section_title(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("sectionTitle")
    return lab


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        load_fonts()
        self.setStyleSheet(stylesheet())
        self.setWindowTitle("Nano Loader")
        self.resize(1040, 740)
        self.setMinimumSize(880, 640)
        self.cfg = load_config()
        self._worker: LogWorker | None = None
        self._pulse: QPropertyAnimation | None = None
        self._nav_buttons: list[QPushButton] = []

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_titlebar())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, stretch=1)

        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(1)

        content = QFrame()
        content.setObjectName("contentPane")
        content_l = QVBoxLayout(content)
        content_l.setContentsMargins(0, 0, 0, 0)
        content_l.setSpacing(0)

        self.stack = QStackedWidget()
        content_l.addWidget(self.stack)
        self.stack.addWidget(self._build_device_tab())
        self.stack.addWidget(self._build_download_tab())
        self.stack.addWidget(self._build_albums_tab())
        self.stack.addWidget(self._build_prepare_tab())
        self.stack.addWidget(self._build_sync_tab())
        self.stack.addWidget(self._build_verify_tab())

        self.splitter.addWidget(content)
        self.splitter.addWidget(self._build_console())
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setSizes([460, 220])

        right_l.addWidget(self.splitter)
        # Activity bar after stack so nav can switch pages.
        body.addWidget(self._build_activity_bar())
        body.addWidget(right, stretch=1)

        self._nav_group.button(0).setChecked(True)
        self.refresh_device()
        QTimer.singleShot(60, self._intro_motion)

    # --- chrome ------------------------------------------------------------
    def _build_titlebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("titleBar")
        bar.setFixedHeight(44)
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 0, 14, 0)
        row.setSpacing(12)

        brand = QVBoxLayout()
        brand.setSpacing(0)
        title = QLabel("Nano Loader")
        title.setObjectName("brandMark")
        sub = QLabel("iPod MC525 · descarga · tags · sync · eject")
        sub.setObjectName("brandSub")
        brand.addWidget(title)
        brand.addWidget(sub)
        row.addLayout(brand, stretch=1)

        self.status_badge = QLabel("Buscando iPod…")
        self.status_badge.setObjectName("statusBadge")
        self.status_badge.setProperty("state", "off")
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setMinimumWidth(190)
        row.addWidget(self.status_badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _build_activity_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("activityBar")
        bar.setFixedWidth(56)
        col = QVBoxLayout(bar)
        col.setContentsMargins(0, 10, 0, 10)
        col.setSpacing(2)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_group.idClicked.connect(self.stack.setCurrentIndex)

        for i, (_key, label, tip) in enumerate(_NAV):
            btn = QPushButton(label)
            btn.setObjectName("navBtn")
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(52)
            self._nav_group.addButton(btn, i)
            self._nav_buttons.append(btn)
            col.addWidget(btn)

        col.addStretch(1)
        return bar

    def _build_console(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("terminalFrame")
        v = QVBoxLayout(frame)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(12, 8, 10, 4)
        title = QLabel("OUTPUT")
        title.setObjectName("consoleTitle")
        head.addWidget(title)
        head.addStretch()

        self.log = QPlainTextEdit()
        self.log.setObjectName("logView")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setPlaceholderText("Descargas, prepare, sync y verify aparecen aquí…")
        mono = QFont("IBM Plex Mono")
        mono.setPointSize(10)
        self.log.setFont(mono)
        self.log.setMinimumHeight(120)

        clear_btn = QPushButton("Limpiar")
        clear_btn.setObjectName("ghostBtn")
        clear_btn.setFixedHeight(26)
        clear_btn.clicked.connect(self.log.clear)
        head.addWidget(clear_btn)
        v.addLayout(head)
        v.addWidget(self.log, stretch=1)
        return frame

    def _intro_motion(self) -> None:
        effect = QGraphicsOpacityEffect(self.status_badge)
        self.status_badge.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(420)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._pulse = anim

        # Ligero fade-in del panel de contenido
        pane = self.stack.currentWidget()
        if pane is not None:
            pe = QGraphicsOpacityEffect(pane)
            pane.setGraphicsEffect(pe)
            pa = QPropertyAnimation(pe, b"opacity", self)
            pa.setDuration(380)
            pa.setStartValue(0.0)
            pa.setEndValue(1.0)
            pa.setEasingCurve(QEasingCurve.Type.OutCubic)
            pa.start()
            self._pane_fade = pa

    def _set_status(self, text: str, state: str) -> None:
        self.status_badge.setText(text)
        self.status_badge.setProperty("state", state)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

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
        from core.albums import format_album_check_report
        from core.library_check import LibraryReport

        if isinstance(result, LibraryReport):
            text = format_library_report(result)
            if hasattr(self, "verify_out"):
                self.verify_out.setPlainText(text)
            self.append_log("Listo: auditoría de carpeta")
        elif isinstance(result, dict) and result.get("kind") == "album_verify":
            text = format_album_check_report(result)
            if hasattr(self, "albums_preview"):
                self.albums_preview.setPlainText(text)
            self.append_log("Listo: verificación de álbumes")
        elif (
            isinstance(result, list)
            and result
            and isinstance(result[0], dict)
            and "state" in result[0]
        ):
            text = format_album_check_report(result)
            if hasattr(self, "albums_preview"):
                self.albums_preview.setPlainText(text)
            self.append_log("Listo: verificación de álbumes")
        else:
            self.append_log(f"Listo: {result!r}")
        self.refresh_device()

    # --- Device tab --------------------------------------------------------
    def _build_device_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        v.addWidget(_section_title("Dispositivo"))
        v.addWidget(
            _hint(
                "Conecta el Nano, monta el volumen y confirma libhashab + SysInfoExtended "
                "antes de sincronizar."
            )
        )

        box = QGroupBox("ESTADO")
        box_l = QVBoxLayout(box)
        self.device_info = QLabel("Buscando iPod…")
        self.device_info.setWordWrap(True)
        self.device_info.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.device_info.setStyleSheet(
            "font-family: 'IBM Plex Mono'; font-size: 12px; color: #c8c8c8;"
        )
        box_l.addWidget(self.device_info)
        v.addWidget(box)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_refresh = QPushButton("Actualizar")
        btn_refresh.clicked.connect(self.refresh_device)
        btn_repair = QPushButton("Reparar estructura + DB vacía")
        btn_repair.setObjectName("dangerBtn")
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
                "No montado.\n"
                "Conecta el iPod y ábrelo en el gestor de archivos "
                f"(busca en {self.cfg.get('mount_base')} / "
                f"{', '.join(self.cfg.get('mount_names', []))})."
            )
            self._set_status("Sin iPod", "off")
            return

        critical_ok = (
            st.hashab_ok
            and st.sysinfo_extended_ok
            and st.f_folders >= 50
            and st.itunescdb_ok
        )
        if critical_ok:
            self._set_status(
                f"Conectado · {st.free_gb:.1f} GB libres", "ok"
            )
        else:
            self._set_status("Conectado · revisar avisos", "warn")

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
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        v.addWidget(_section_title("Descargar"))
        v.addWidget(
            _hint(
                "Lista «Artista - Título» o un link de Spotify (playlist/álbum). "
                "Metadatos del embed de Spotify + audio yt-dlp (sin Premium). "
                "Playlists → ~/Música/Playlist/<nombre>/ · Álbumes → ~/Música/Albunes/…"
            )
        )

        form = QFormLayout()
        form.setSpacing(10)
        self.dl_outdir = QLineEdit(
            str(Path(self.cfg["library_dir"]) / "Playlist" / "Nueva")
        )
        form.addRow("Carpeta destino", _path_row(self.dl_outdir, self._browse_dl_out))
        self.dl_bitrate = QLineEdit(self.cfg.get("bitrate", "256k"))
        form.addRow("Bitrate AAC", self.dl_bitrate)
        self.dl_spotify = QLineEdit("")
        self.dl_spotify.setPlaceholderText(
            "https://open.spotify.com/playlist/…  o  /album/…"
        )
        form.addRow("Link Spotify", self.dl_spotify)
        v.addLayout(form)

        self.dl_list = QPlainTextEdit()
        self.dl_list.setPlaceholderText(
            "Bad Bunny - Yonaguni\n"
            "Mora & JHAYCO - 512\n"
            "Rauw Alejandro - Diluvio"
        )
        self.dl_list.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        v.addWidget(self.dl_list, stretch=1)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_file = QPushButton("Cargar lista")
        btn_file.clicked.connect(self._load_list_file)
        btn_sp = QPushButton("Descargar Spotify")
        btn_sp.setObjectName("primaryBtn")
        btn_sp.setToolTip(
            "Link Spotify → embed (metadatos) + yt-dlp (AAC iPod-safe), sin Premium. "
            "Playlist→Playlist/ · Álbum→Albunes/"
        )
        btn_sp.clicked.connect(self._download_spotify)
        btn_dl = QPushButton("Descargar lista")
        btn_dl.clicked.connect(self._download)
        btn_cancel = QPushButton("Cancelar")
        btn_cancel.setObjectName("dangerBtn")
        btn_cancel.clicked.connect(self._cancel_worker)
        row.addWidget(btn_file)
        row.addWidget(btn_sp)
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
        # Si pegaron un link de Spotify en la lista o en el campo, enrutar ahí.
        spotify_url = (self.dl_spotify.text() or "").strip()
        if not spotify_url:
            for line in self.dl_list.toPlainText().splitlines():
                from core.spotify import looks_like_spotify_url

                if looks_like_spotify_url(line):
                    spotify_url = line.strip()
                    break
        if spotify_url:
            self.dl_spotify.setText(spotify_url)
            self._download_spotify()
            return
        queries = parse_song_list(self.dl_list.toPlainText())
        if not queries:
            QMessageBox.information(
                self,
                "Lista vacía",
                "Pega canciones (Artista - Título) o un link de Spotify.",
            )
            return
        out = Path(self.dl_outdir.text()).expanduser()
        self.append_log(f"--- Descargar {len(queries)} → {out} ---")
        self._start_worker(run_download(queries, out, self.dl_bitrate.text().strip()))

    def _download_spotify(self) -> None:
        url = (self.dl_spotify.text() or "").strip()
        if not url:
            for line in self.dl_list.toPlainText().splitlines():
                from core.spotify import looks_like_spotify_url

                if looks_like_spotify_url(line):
                    url = line.strip()
                    break
        if not url:
            QMessageBox.information(
                self,
                "Spotify",
                "Pega un link de playlist o álbum de Spotify "
                "(open.spotify.com/playlist/… o /album/…).",
            )
            return
        from core.spotify import looks_like_spotify_url

        if not looks_like_spotify_url(url):
            QMessageBox.warning(self, "Spotify", f"URL no reconocida:\n{url}")
            return
        bitrate = (
            self.dl_bitrate.text().strip()
            if hasattr(self, "dl_bitrate")
            else self.cfg.get("bitrate", "256k")
        )
        self.append_log(f"--- Spotify (embed+yt-dlp) → descarga: {url} ---")
        self._start_worker(run_spotify_download(url, bitrate, backend="spotdown"))

    def _cancel_worker(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self.append_log("Cancelación solicitada…")

    # --- Albums tab --------------------------------------------------------
    def _build_albums_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        v.addWidget(_section_title("Álbumes"))
        v.addWidget(
            _hint(
                "Lista «Artista - Álbum» o link Spotify de álbum/playlist. "
                "Álbumes → ~/Música/Albunes/ · Playlists → ~/Música/Playlist/. "
                "«Verificar» revisa faltantes/duplicados; "
                "«Completar faltantes» retoma sin rehacer lo ya bajado."
            )
        )

        form = QFormLayout()
        form.setSpacing(10)
        default_list = str(
            Path(self.cfg["library_dir"]) / "Albunes" / "Albunes variados.txt"
        )
        self.albums_list = QLineEdit(default_list)
        form.addRow(
            "Lista .txt",
            _path_row(self.albums_list, self._browse_albums_list),
        )
        self.albums_outdir = QLineEdit(
            str(Path(self.cfg["library_dir"]) / "Albunes")
        )
        form.addRow(
            "Carpeta base",
            _path_row(self.albums_outdir, self._browse_albums_out),
        )
        self.albums_bitrate = QLineEdit(self.cfg.get("bitrate", "256k"))
        form.addRow("Bitrate AAC", self.albums_bitrate)
        self.albums_spotify = QLineEdit("")
        self.albums_spotify.setPlaceholderText(
            "https://open.spotify.com/album/…  o  /playlist/…"
        )
        form.addRow("Link Spotify", self.albums_spotify)
        v.addLayout(form)

        self.albums_preview = QPlainTextEdit()
        self.albums_preview.setReadOnly(True)
        self.albums_preview.setPlaceholderText(
            "Carga la lista o pulsa Comprobar para ver el estado…"
        )
        self.albums_preview.setMaximumHeight(220)
        v.addWidget(self.albums_preview)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_load = QPushButton("Cargar lista")
        btn_load.clicked.connect(self._load_albums_preview)
        btn_check = QPushButton("Verificar")
        btn_check.setToolTip(
            "Completitud Deezer, duplicados en lista, pistas repetidas, "
            "tags/portadas, archivos pequeños y carpetas huérfanas"
        )
        btn_check.clicked.connect(self._check_albums)
        btn_resume = QPushButton("Completar faltantes")
        btn_resume.setObjectName("primaryBtn")
        btn_resume.setToolTip(
            "Solo descarga pistas que faltan; omite álbumes ya completos"
        )
        btn_resume.clicked.connect(self._resume_albums)
        btn_sp = QPushButton("Spotify link")
        btn_sp.setToolTip(
            "Descargar álbum/playlist desde link Spotify (embed + yt-dlp, sin Premium)"
        )
        btn_sp.clicked.connect(self._download_albums_spotify)
        btn_go = QPushButton("Descargar todos")
        btn_go.clicked.connect(self._download_albums)
        btn_cancel = QPushButton("Cancelar")
        btn_cancel.setObjectName("dangerBtn")
        btn_cancel.clicked.connect(self._cancel_worker)
        row.addWidget(btn_load)
        row.addWidget(btn_check)
        row.addWidget(btn_resume)
        row.addWidget(btn_sp)
        row.addWidget(btn_go)
        row.addWidget(btn_cancel)
        row.addStretch()
        v.addLayout(row)
        v.addStretch()
        QTimer.singleShot(120, self._load_albums_preview)
        return w

    def _browse_albums_list(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Lista de álbumes",
            self.albums_list.text(),
            "Listas (*.txt);;Todos (*)",
        )
        if path:
            self.albums_list.setText(path)
            self._load_albums_preview()

    def _browse_albums_out(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Carpeta base de álbumes", self.albums_outdir.text()
        )
        if path:
            self.albums_outdir.setText(path)

    def _load_albums_preview(self) -> None:
        from core.albums import load_album_list_file

        path = Path(self.albums_list.text()).expanduser()
        if not path.is_file():
            self.albums_preview.setPlainText(f"No existe: {path}")
            return
        try:
            entries = load_album_list_file(path)
        except OSError as exc:
            self.albums_preview.setPlainText(f"Error: {exc}")
            return
        lines = [f"{i:02d}. {a} — {alb}" for i, (a, alb) in enumerate(entries, 1)]
        self.albums_preview.setPlainText(
            f"{len(entries)} álbumes en {path.name}\n\n" + "\n".join(lines)
        )

    def _download_albums(self) -> None:
        list_path = Path(self.albums_list.text()).expanduser()
        if not list_path.is_file():
            QMessageBox.warning(self, "Lista", f"No existe: {list_path}")
            return
        base = Path(self.albums_outdir.text()).expanduser()
        bitrate = self.albums_bitrate.text().strip() or "256k"
        self.append_log(f"--- Descargar álbumes desde {list_path} → {base} ---")
        self._start_worker(
            run_download_albums(list_path, base, bitrate, only_incomplete=False)
        )

    def _download_albums_spotify(self) -> None:
        url = (self.albums_spotify.text() or "").strip()
        if not url:
            QMessageBox.information(
                self,
                "Spotify",
                "Pega un link de álbum o playlist de Spotify.",
            )
            return
        # Reutiliza el mismo flujo; enruta playlist→Playlist/ y album→Albunes/
        if hasattr(self, "dl_spotify"):
            self.dl_spotify.setText(url)
        bitrate = self.albums_bitrate.text().strip() or "256k"
        self.append_log(f"--- Spotify link (Álbumes) → descarga: {url} ---")
        self._start_worker(run_spotify_download(url, bitrate, backend="spotdown"))

    def _resume_albums(self) -> None:
        list_path = Path(self.albums_list.text()).expanduser()
        if not list_path.is_file():
            QMessageBox.warning(self, "Lista", f"No existe: {list_path}")
            return
        base = Path(self.albums_outdir.text()).expanduser()
        bitrate = self.albums_bitrate.text().strip() or "256k"
        self.append_log(
            f"--- Completar álbumes incompletos desde {list_path} → {base} ---"
        )
        self._start_worker(
            run_download_albums(list_path, base, bitrate, only_incomplete=True)
        )

    def _check_albums(self) -> None:
        list_path = Path(self.albums_list.text()).expanduser()
        if not list_path.is_file():
            QMessageBox.warning(self, "Lista", f"No existe: {list_path}")
            return
        base = Path(self.albums_outdir.text()).expanduser()
        self.append_log(f"--- Verificar álbumes {list_path} en {base} ---")
        self._start_worker(run_check_albums(list_path, base))

    # --- Prepare tab -------------------------------------------------------
    def _build_prepare_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        v.addWidget(_section_title("Preparar"))
        v.addWidget(
            _hint(
                "TuneMyMusic / canciones.txt = título y artista. "
                "Deezer = álbum, género y portada 240×240. "
                "Si no hay Deezer, se usa la miniatura embebida recortada. "
                "Si oyes pitidos/zumbidos en el Nano: «Re-codificar AAC iPod»."
            )
        )

        form = QFormLayout()
        form.setSpacing(10)
        default = str(Path(self.cfg["library_dir"]) / "Playlist")
        self.prep_dir = QLineEdit(default)
        form.addRow(
            "Carpeta M4A",
            _path_row(self.prep_dir, lambda: self._browse_into(self.prep_dir)),
        )
        self.prep_force = QCheckBox("Forzar re-descarga de portadas")
        form.addRow("", self.prep_force)
        v.addLayout(form)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn = QPushButton("Preparar metadatos y portadas")
        btn.setObjectName("primaryBtn")
        btn.clicked.connect(self._prepare)
        btn_audit = QPushButton("Verificar carpeta")
        btn_audit.clicked.connect(self._audit_library)
        btn_dedupe = QPushButton("Quitar duplicados")
        btn_dedupe.clicked.connect(self._dedupe_library)
        btn_reenc = QPushButton("Re-codificar AAC iPod")
        btn_reenc.setToolTip(
            "AAC-LC 44.1 kHz stereo sin PNS — quita pitidos del decoder del Nano"
        )
        btn_reenc.clicked.connect(self._reencode_ipod)
        row.addWidget(btn)
        row.addWidget(btn_audit)
        row.addWidget(btn_dedupe)
        row.addWidget(btn_reenc)
        row.addStretch()
        v.addLayout(row)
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
            self.sync_playlist.setText(Path(path).name)

    def _prepare(self) -> None:
        folder = Path(self.prep_dir.text()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {folder}")
            return
        self.append_log(f"--- Preparar {folder} ---")
        self._start_worker(run_prepare(folder, self.prep_force.isChecked()))

    def _audit_library(self) -> None:
        folder = Path(self.prep_dir.text()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {folder}")
            return
        self.append_log(f"--- Verificar carpeta {folder} ---")
        self._start_worker(run_audit_library(folder))

    def _dedupe_library(self) -> None:
        folder = Path(self.prep_dir.text()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {folder}")
            return
        ans = QMessageBox.question(
            self,
            "Quitar duplicados",
            f"Se borrarán copias extra del mismo título+artista en:\n{folder}\n\n"
            "Se conserva la mejor (portada Deezer 240×240 si existe). ¿Continuar?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.append_log(f"--- Quitar duplicados {folder} ---")
        self._start_worker(run_dedupe_library(folder))

    def _reencode_ipod(self) -> None:
        folder = Path(self.prep_dir.text()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {folder}")
            return
        bitrate = self.cfg.get("bitrate", "256k")
        ans = QMessageBox.question(
            self,
            "Re-codificar AAC iPod",
            f"Se re-codificarán todos los .m4a de:\n{folder}\n\n"
            f"AAC-LC {bitrate}, 44.1 kHz, stereo, sin PNS.\n"
            "Los tags/portadas se pierden en el audio stream; vuelve a "
            "«Preparar» después. ¿Continuar?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.append_log(f"--- Re-encode iPod-safe {folder} ---")
        self._start_worker(run_reencode_ipod(folder, bitrate=bitrate))

    # --- Sync tab ----------------------------------------------------------
    def _build_sync_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        v.addWidget(_section_title("Sincronizar"))
        v.addWidget(
            _hint(
                "Copia a F00–F49, firma iTunesCDB (hashAB) y escribe sqlite + ArtworkDB. "
                "Varias playlists seguidas: regenera portadas y evita duplicados. "
                "«Reemplazar base» borra la biblioteca del iPod."
            )
        )

        form = QFormLayout()
        form.setSpacing(10)
        default = str(Path(self.cfg["library_dir"]) / "Playlist")
        self.sync_dir = QLineEdit(default)
        form.addRow("Carpeta fuente", _path_row(self.sync_dir, self._browse_sync_dir))

        self.sync_playlist = QLineEdit("")
        self.sync_playlist.setPlaceholderText("(vacío = nombre de la carpeta fuente)")
        form.addRow("Nombre playlist", self.sync_playlist)
        self.sync_replace = QCheckBox("Reemplazar base de datos (empezar de cero)")
        form.addRow("", self.sync_replace)
        self.sync_collabs = QCheckBox(
            "Colaboraciones bajo cada artista (crea duplicados en Canciones)"
        )
        self.sync_collabs.setChecked(False)
        form.addRow("", self.sync_collabs)
        v.addLayout(form)

        btn = QPushButton("Sincronizar al iPod")
        btn.setObjectName("primaryBtn")
        btn.setMinimumHeight(36)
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
            run_sync(
                source,
                self.sync_playlist.text().strip(),
                self.sync_replace.isChecked(),
                collabs="artists" if self.sync_collabs.isChecked() else "none",
            )
        )

    # --- Verify / eject ----------------------------------------------------
    def _build_verify_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(12)

        v.addWidget(_section_title("Verificar y expulsar"))
        v.addWidget(
            _hint(
                "iPod: CDB, sqlite, F00–F49, espacio. "
                "Carpeta local: portadas 240×240, duplicados y tags."
            )
        )

        form = QFormLayout()
        form.setSpacing(10)
        self.min_files = QSpinBox()
        self.min_files.setRange(0, 100000)
        self.min_files.setValue(1)
        form.addRow("Mínimo archivos en iPod", self.min_files)
        self.verify_lib_dir = QLineEdit(
            str(Path(self.cfg["library_dir"]) / "Playlist" / "Be")
        )
        form.addRow(
            "Carpeta local",
            _path_row(
                self.verify_lib_dir, lambda: self._browse_into(self.verify_lib_dir)
            ),
        )
        v.addLayout(form)

        self.verify_out = QPlainTextEdit()
        self.verify_out.setObjectName("verifyOut")
        self.verify_out.setReadOnly(True)
        v.addWidget(self.verify_out, stretch=1)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_v = QPushButton("Verificar iPod")
        btn_v.setObjectName("primaryBtn")
        btn_v.clicked.connect(self._verify)
        btn_lib = QPushButton("Verificar carpeta local")
        btn_lib.clicked.connect(self._verify_library)
        btn_e = QPushButton("Expulsar de forma segura")
        btn_e.setObjectName("dangerBtn")
        btn_e.clicked.connect(self._eject)
        row.addWidget(btn_v)
        row.addWidget(btn_lib)
        row.addWidget(btn_e)
        row.addStretch()
        v.addLayout(row)
        return w

    def _verify(self) -> None:
        report = verify_sync(min_files=self.min_files.value(), cfg=self.cfg)
        text = format_report(report)
        self.verify_out.setPlainText(text)
        self.append_log("--- Verificar iPod ---\n" + text)
        self.refresh_device()

    def _verify_library(self) -> None:
        folder = Path(self.verify_lib_dir.text()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Carpeta", f"No existe: {folder}")
            return
        self.append_log(f"--- Verificar carpeta {folder} ---")
        self._start_worker(run_audit_library(folder))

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
