"""Main window: wires the widgets to probing, estimation and conversion workers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QDragEnterEvent, QDropEvent, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.converter_base import CancelToken, ConversionProgress, ConversionResult
from core.ffmpeg_manager import FFmpegError, FFmpegInfo, detect_ffmpeg, set_custom_directory
from core.options import ConversionMode, ConversionOptions, effective_fps, estimate_frame_count
from core.video_info import VideoInfo, extract_frame_png, probe_video
from core.webp_converter import WebPEncoderUnavailable, resolve_backend
from ui.preview_widget import PreviewWidget, SummaryBar
from ui.progress_widget import ProgressWidget
from ui.settings_dialog import AppPreferences, SettingsDialog
from ui.settings_widget import SettingsWidget
from ui.theme import icon
from ui.upload_widget import UploadWidget, first_local_file
from ui.widgets import Card, label
from utils.file_utils import (
    default_jpeg_dir,
    default_webp_path,
    format_bytes,
    format_duration,
    format_elapsed,
    is_writable_dir,
    next_available_path,
    open_in_file_manager,
)
from utils.validators import ValidationError, validate_video_path
from workers.conversion_worker import ConversionThread, ConversionWorker, Task, estimate_output_size


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("FrameConvert")
        self.setWindowIcon(icon("logo"))
        self.setAcceptDrops(True)
        self.resize(1320, 860)
        self.setMinimumSize(980, 640)

        self.qsettings = QSettings("FrameConvert", "FrameConvert")
        self.prefs = AppPreferences.load(self.qsettings)
        set_custom_directory(self.prefs.ffmpeg_dir or None)

        self.ffmpeg: FFmpegInfo | None = None
        self.video: VideoInfo | None = None
        self.result: ConversionResult | None = None
        self.result_start_time = 0.0
        self.conversion: ConversionThread | None = None
        self._request_id = 0  # Invalidates results of stale background tasks
        self._tasks: set[Task] = set()
        self._estimate_token: CancelToken | None = None
        self._estimate_key: tuple | None = None
        self._estimate_cache: dict[tuple, tuple[int, int]] = {}
        self._closing = False

        self._build_ui()
        self.settings_widget.restore_state(self.qsettings)
        self.settings_widget.set_app_preferences(self.prefs.jpeg_prefix, self.prefs.webp_backend)
        self.settings_widget.set_output_dir(self.prefs.default_output_dir(None))
        self._restore_geometry()

        self._estimate_timer = QTimer(self)
        self._estimate_timer.setSingleShot(True)
        self._estimate_timer.setInterval(700)
        self._estimate_timer.timeout.connect(self._start_estimate)

        QShortcut(QKeySequence(Qt.Key.Key_Space), self, self.preview.source.toggle)
        QShortcut(QKeySequence.StandardKey.Open, self, self.upload.browse)
        QTimer.singleShot(0, self.check_dependencies)

    # -- layout -----------------------------------------------------------

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_header())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)

        # Left: upload + settings, scrollable
        side = QFrame()
        side.setObjectName("SidePanel")
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("SideScrollContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(18, 18, 14, 18)
        content_layout.setSpacing(14)
        self.upload = UploadWidget()
        self.settings_widget = SettingsWidget()
        content_layout.addWidget(self.upload)
        content_layout.addWidget(self.settings_widget, 1)
        scroll.setWidget(content)
        side_layout.addWidget(scroll)
        side.setMinimumWidth(380)
        splitter.addWidget(side)

        # Right: preview, summary, actions
        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(20, 14, 20, 18)
        main_layout.setSpacing(12)
        self.dependency_banner = Card()
        self.dependency_banner.setStyleSheet("#Card { border-color: #6b3a39; background: #221616; }")
        banner_row = QHBoxLayout()
        self.dependency_text = label("", "Error", wrap=True)
        self.dependency_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        banner_row.addWidget(self.dependency_text, 1)
        retry = QPushButton("Check again")
        retry.clicked.connect(self.check_dependencies)
        open_settings = QPushButton("Settings…")
        open_settings.clicked.connect(self.open_settings)
        banner_row.addWidget(retry)
        banner_row.addWidget(open_settings)
        self.dependency_banner.body.addLayout(banner_row)
        self.dependency_banner.hide()
        main_layout.addWidget(self.dependency_banner)

        self.preview = PreviewWidget()
        main_layout.addWidget(self.preview, 1)
        self.summary = SummaryBar()
        main_layout.addWidget(self.summary)

        self.result_banner = Card()
        self.result_banner.setStyleSheet("#Card { border-color: #2c4a3b; background: #142019; }")
        self.result_text = label("", "ValueLabel", wrap=True)
        self.result_path = label("", "Hint", wrap=True)
        for widget in (self.result_text, self.result_path):
            widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.result_banner.body.addWidget(widget)
        result_row = QHBoxLayout()
        self.open_folder_button = QPushButton("Open folder")
        self.open_folder_button.setIcon(icon("folder"))
        self.open_output_button = QPushButton("Open output")
        self.another_button = QPushButton("Convert another video")
        for button in (self.open_folder_button, self.open_output_button, self.another_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            result_row.addWidget(button)
        result_row.addStretch()
        self.result_banner.body.addLayout(result_row)
        self.result_banner.hide()
        main_layout.addWidget(self.result_banner)

        self.bottom = QStackedWidget()
        action_bar = QWidget()
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(0, 0, 0, 0)
        self.action_hint = label("Add a video to get started.", "Hint", wrap=True)
        action_layout.addWidget(self.action_hint, 1)
        self.convert_button = QPushButton("Convert")
        self.convert_button.setObjectName("Primary")
        self.convert_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.convert_button.setMinimumWidth(170)
        self.convert_button.setShortcut(QKeySequence("Ctrl+Return"))
        action_layout.addWidget(self.convert_button)
        self.progress = ProgressWidget()
        self.bottom.addWidget(action_bar)
        self.bottom.addWidget(self.progress)
        main_layout.addWidget(self.bottom)
        splitter.addWidget(main)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([430, 890])
        self.splitter = splitter
        root_layout.addWidget(splitter, 1)
        self.setCentralWidget(root)

        # Signals
        self.upload.file_chosen.connect(self.load_video)
        self.upload.remove_requested.connect(self.remove_video)
        self.settings_widget.changed.connect(self._on_settings_changed)
        self.preview.source.start_requested.connect(self.settings_widget.set_start)
        self.preview.source.end_requested.connect(self.settings_widget.set_end)
        self.convert_button.clicked.connect(self.start_conversion)
        self.progress.cancel_requested.connect(self.cancel_conversion)
        self.open_folder_button.clicked.connect(self._open_output_folder)
        self.open_output_button.clicked.connect(self._open_output)
        self.another_button.clicked.connect(self._convert_another)
        self._update_summary()

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(20, 12, 16, 12)
        layout.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(icon("logo").pixmap(QSize(34, 34)))
        layout.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(label("FrameConvert", "AppName"))
        titles.addWidget(label("Convert videos into optimized web-ready images.", "AppTagline"))
        layout.addLayout(titles)
        layout.addStretch()
        settings_button = QPushButton("  Settings")
        settings_button.setObjectName("Ghost")
        settings_button.setIcon(icon("settings"))
        settings_button.setIconSize(QSize(18, 18))
        settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_button.clicked.connect(self.open_settings)
        layout.addWidget(settings_button)
        return header

    # -- dependencies -------------------------------------------------------

    def check_dependencies(self) -> None:
        try:
            self.ffmpeg = detect_ffmpeg()
        except FFmpegError as exc:
            self.ffmpeg = None
            self.dependency_text.setText(
                f"{exc}\n\nmacOS: brew install ffmpeg   ·   Windows: winget install Gyan.FFmpeg\n"
                "Then click “Check again” (restart FrameConvert if it is still not found)."
            )
            self.dependency_banner.show()
        else:
            self.dependency_banner.hide()
        self._update_summary()

    def _webp_encoder_problem(self) -> str | None:
        if not self.ffmpeg:
            return None
        try:
            resolve_backend(self.prefs.webp_backend, self.ffmpeg.has_libwebp_anim)
        except WebPEncoderUnavailable as exc:
            return str(exc)
        return None

    # -- loading ------------------------------------------------------------

    def load_video(self, path: Path) -> None:
        if self.is_converting():
            return
        if not self.ffmpeg:
            self.check_dependencies()
            if not self.ffmpeg:
                QMessageBox.warning(self, "FFmpeg required", "FFmpeg must be installed before videos can be opened.")
                return
        try:
            path = validate_video_path(path)
        except ValidationError as exc:
            QMessageBox.warning(self, "Can't use this file", str(exc))
            return
        self._request_id += 1
        request_id = self._request_id
        self.upload.show_loading(path)
        self.upload.setEnabled(False)
        self._run_task(request_id, lambda: probe_video(path), self._on_probed, self._on_probe_failed)

    def _on_probed(self, request_id: int, video: VideoInfo) -> None:
        if request_id != self._request_id:
            return
        self.upload.setEnabled(True)
        self.video = video
        self.result = None
        self.result_banner.hide()
        self._estimate_cache.clear()
        self.upload.show_video(video)
        if self.prefs.use_source_folder and not self.settings_widget.output_dir_customized:
            self.settings_widget.set_output_dir(video.path.parent)
        self.settings_widget.set_video(video)
        self.preview.load_video(video)
        # Decoding one frame also confirms FFmpeg can actually read the stream.
        self._run_task(
            request_id,
            lambda: extract_frame_png(video, min(1.0, video.duration / 3), max_width=480),
            self._on_thumbnail,
            self._on_thumbnail_failed,
        )

    def _on_probe_failed(self, request_id: int, message: str) -> None:
        if request_id != self._request_id:
            return
        self.upload.setEnabled(True)
        self.remove_video()
        QMessageBox.warning(self, "Can't read this video", message)

    def _on_thumbnail(self, request_id: int, png: bytes) -> None:
        if request_id != self._request_id:
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(png, "PNG"):
            self.upload.set_thumbnail(pixmap)

    def _on_thumbnail_failed(self, request_id: int, message: str) -> None:
        if request_id != self._request_id:
            return
        name = self.video.path.name if self.video else "This file"
        self.remove_video()
        QMessageBox.warning(
            self,
            "Can't decode this video",
            f"{name} could be opened, but no frames could be decoded. "
            f"The file may be corrupted or use an unsupported codec.\n\n{message}",
        )

    def remove_video(self) -> None:
        if self.is_converting():
            return
        self._request_id += 1
        self._cancel_estimate()
        self.video = None
        self.result = None
        self.upload.clear()
        self.settings_widget.set_video(None)
        self.preview.clear()
        self.result_banner.hide()
        self._update_summary()

    # -- summary and estimates ---------------------------------------------

    def _on_settings_changed(self) -> None:
        if self.result and not self.is_converting():
            # Settings changed after a conversion: the numbers shown are plans again.
            self.summary.show_time(False)
        self._update_summary()
        if self.video and not self.is_converting():
            self._estimate_timer.start()
        self.settings_widget.save_state(self.qsettings)

    def _current_options(self) -> ConversionOptions | None:
        if not self.video:
            return None
        try:
            return self.settings_widget.options()
        except ValidationError:
            return None

    def _destination(self, options: ConversionOptions) -> Path | None:
        folder = self.settings_widget.output_dir()
        if not folder or not self.video:
            return None
        if options.mode is ConversionMode.WEBP:
            return default_webp_path(self.video.path, folder)
        return default_jpeg_dir(self.video.path, folder)

    def _update_summary(self) -> None:
        mode = self.settings_widget.mode()
        self.convert_button.setText("Convert to WebP" if mode is ConversionMode.WEBP else "Extract JPEG frames")
        self.summary.set("Output", "Animated WebP" if mode is ConversionMode.WEBP else "JPEG sequence")
        video = self.video
        options = self._current_options()
        if not video or not options:
            for key in ("Frame rate", "Frames", "Dimensions", "Duration", "Size"):
                self.summary.set(key, "—")
            self.summary.set("Size", "—", "Est. size")
            self.summary.show_time(False)
            self.settings_widget.set_destination_text("")
            self.action_hint.setText(
                "Add a video to get started." if not video else "Fix the time range to continue."
            )
            self.convert_button.setEnabled(False)
            return

        fps = effective_fps(options.fps, video.fps_ceiling)
        frames = estimate_frame_count(options.clip_duration, fps, video.fps)
        width, height = options.resize.resolve(video.width, video.height)
        fps_text = f"{fps:.3f}".rstrip("0").rstrip(".")
        self.summary.set("Frame rate", f"{fps_text} fps")
        self.summary.set("Frames", f"~{frames}", "Frames (est.)")
        self.summary.set("Dimensions", f"{width} × {height}")
        self.summary.set("Duration", format_duration(options.clip_duration), "Clip")
        key = self._estimate_cache_key(options)
        cached = self._estimate_cache.get(key)
        self.summary.set("Size", f"≈ {format_bytes(cached[0])}" if cached else "Estimating…", "Est. size",
                         "Measured by encoding a short sample of the clip at these settings.")
        self.summary.show_time(False)

        destination = self._destination(options)
        if destination:
            kind = "file" if options.mode is ConversionMode.WEBP else "new folder"
            exists = "  (already exists: you'll be asked before replacing it)" if destination.exists() else ""
            self.settings_widget.set_destination_text(f"Saves to {kind}: {destination}{exists}")
        else:
            self.settings_widget.set_destination_text("Choose a folder to save to.")

        problem = self._webp_encoder_problem() if options.mode is ConversionMode.WEBP else None
        ready = bool(self.ffmpeg and destination and not problem and not self.is_converting())
        self.convert_button.setEnabled(ready)
        if problem:
            self.action_hint.setText(problem)
        elif not self.ffmpeg:
            self.action_hint.setText("FFmpeg is required. See the message above.")
        else:
            self.action_hint.setText(f"{frames} frames at {fps_text} fps · {width} × {height}")

    def _estimate_cache_key(self, options: ConversionOptions) -> tuple:
        return (str(self.video.path) if self.video else "", options, self.ffmpeg.ffmpeg if self.ffmpeg else None)

    def _cancel_estimate(self) -> None:
        self._estimate_timer.stop()
        if self._estimate_token:
            self._estimate_token.cancel()
            self._estimate_token = None

    def _start_estimate(self) -> None:
        options = self._current_options()
        if not options or not self.video or not self.ffmpeg or self.is_converting():
            return
        if options.mode is ConversionMode.WEBP and self._webp_encoder_problem():
            self.summary.set("Size", "—", "Est. size")
            return
        key = self._estimate_cache_key(options)
        if key in self._estimate_cache:
            return
        self._cancel_estimate()
        token = CancelToken()
        self._estimate_token = token
        self._estimate_key = key
        ffmpeg, video = self.ffmpeg, self.video
        self._run_task(
            key,
            lambda: estimate_output_size(ffmpeg, video, options, token),
            self._on_estimate,
            self._on_estimate_failed,
        )

    def _on_estimate(self, key: tuple, value: tuple[int, int]) -> None:
        self._estimate_cache[key] = value
        options = self._current_options()
        if options and key == self._estimate_cache_key(options) and not self.is_converting():
            self.summary.set("Size", f"≈ {format_bytes(value[0])}", "Est. size")

    def _on_estimate_failed(self, key: tuple, _message: str) -> None:
        options = self._current_options()
        if options and key == self._estimate_cache_key(options) and not self.is_converting():
            self.summary.set("Size", "Unavailable", "Est. size")

    # -- conversion ---------------------------------------------------------

    def is_converting(self) -> bool:
        return self.conversion is not None

    def start_conversion(self) -> None:
        if self.is_converting() or not self.video:
            return
        if not self.ffmpeg:
            self.check_dependencies()
            return
        try:
            options = self.settings_widget.options()
        except ValidationError as exc:
            QMessageBox.warning(self, "Check the settings", str(exc))
            return
        folder = self.settings_widget.output_dir()
        if not folder:
            QMessageBox.warning(self, "Choose a folder", "Choose where the converted files should be saved.")
            return
        if not is_writable_dir(folder):
            QMessageBox.warning(self, "Folder not writable", f"FrameConvert can't save files in:\n{folder}")
            return
        destination = self._destination(options)
        assert destination is not None
        overwrite = False
        if destination.exists():
            choice = self._ask_overwrite(destination)
            if choice is None:
                return
            if choice == "keep":
                destination = next_available_path(destination)
            else:
                overwrite = True

        self._cancel_estimate()
        self.preview.source.pause()
        self.preview.clear_output()
        self.result = None
        self.result_banner.hide()
        worker = ConversionWorker(self.ffmpeg, self.video, options, destination, overwrite)
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_conversion_succeeded)
        worker.failed.connect(self._on_conversion_failed)
        worker.cancelled.connect(self._on_conversion_cancelled)
        self.conversion = ConversionThread(worker)
        # React only once the thread has really exited, so the QThread is never
        # released while it is still running.
        self.conversion.thread.finished.connect(self._on_conversion_done)
        self.result_start_time = options.start_time
        fps = effective_fps(options.fps, self.video.fps_ceiling)
        self.progress.start(estimate_frame_count(options.clip_duration, fps, self.video.fps))
        self.bottom.setCurrentWidget(self.progress)
        self._set_busy(True)
        self.conversion.start()

    def _ask_overwrite(self, destination: Path) -> str | None:
        kind = "file" if destination.suffix else "folder"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Already exists")
        box.setText(f"A {kind} named “{destination.name}” already exists.")
        box.setInformativeText(
            f"Location: {destination.parent}\n\nReplace it (the existing {kind} is moved to the Trash "
            "once the new conversion finishes), or keep both by saving under a new name?"
        )
        replace = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton("Keep both", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        clicked = box.clickedButton()
        if clicked is replace:
            return "replace"
        if clicked is keep:
            return "keep"
        return None

    def cancel_conversion(self) -> None:
        if self.conversion:
            self.conversion.worker.cancel()

    def _set_busy(self, busy: bool) -> None:
        self.upload.setEnabled(not busy)
        self.settings_widget.setEnabled(not busy)
        self.convert_button.setEnabled(not busy)

    def _on_progress(self, progress: ConversionProgress) -> None:
        self.progress.update_progress(progress)

    def _on_conversion_succeeded(self, result: ConversionResult) -> None:
        self.result = result
        assert self.video is not None
        self.preview.show_result(self.video, result, self.result_start_time)
        is_webp = result.output_path.suffix.lower() == ".webp"
        what = "Animated WebP saved" if is_webp else f"{result.frame_count} JPEG frames saved"
        self.result_text.setText(f"✓  {what}: {result.output_path.name}")
        self.result_path.setText(f"in {result.output_path.parent}")
        self.open_output_button.setText("Open WebP" if is_webp else "Inspect frames")
        self.result_banner.show()
        if self.prefs.open_folder_after:
            self._open_output_folder()

    def _on_conversion_failed(self, message: str) -> None:
        QMessageBox.critical(self, "Conversion failed", message)

    def _on_conversion_cancelled(self) -> None:
        self.action_hint.setText("Conversion cancelled. No files were left behind.")

    def _on_conversion_done(self) -> None:
        self.conversion = None
        self.bottom.setCurrentIndex(0)
        self._set_busy(False)
        if self._closing:
            self.close()
            return
        hint = self.action_hint.text()
        self._update_summary()
        if self.result:
            self._show_result_summary(self.result)
        elif hint.startswith("Conversion cancelled"):
            self.action_hint.setText(hint)

    def _show_result_summary(self, result: ConversionResult) -> None:
        """Replace the planned numbers with what was actually produced."""
        is_webp = result.output_path.suffix.lower() == ".webp"
        fps_text = f"{result.fps:.3f}".rstrip("0").rstrip(".")
        self.summary.set("Frame rate", f"{fps_text} fps")
        self.summary.set("Frames", str(result.frame_count), "Frames")
        self.summary.set("Dimensions", f"{result.width} × {result.height}")
        self.summary.set("Size", format_bytes(result.total_bytes), "File size" if is_webp else "Total size", "")
        self.summary.set("Time", format_elapsed(result.elapsed), "Conversion time", f"Encoder: {result.encoder}")
        self.summary.show_time(True)
        self.action_hint.setText(f"Done in {format_elapsed(result.elapsed)} using {result.encoder}.")

    # -- result actions ------------------------------------------------------

    def _open_output_folder(self) -> None:
        if self.result:
            open_in_file_manager(self.result.output_path)

    def _open_output(self) -> None:
        if not self.result:
            return
        if self.result.output_path.suffix.lower() == ".webp":
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result.output_path)))
        else:
            self.preview.tabs.setCurrentIndex(self.preview.OUTPUT_TAB)
            if self.result.files:
                from ui.preview_widget import FrameInspector

                FrameInspector(self.result.files, 0, self).exec()

    def _convert_another(self) -> None:
        self.remove_video()
        self.upload.browse()

    # -- settings dialog ------------------------------------------------------

    def open_settings(self) -> None:
        if self.is_converting():
            QMessageBox.information(self, "Settings", "Settings can be changed after the current conversion.")
            return
        dialog = SettingsDialog(self.prefs, self)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            return
        old_default = self.prefs.default_output_dir(self.video.path if self.video else None)
        self.prefs = dialog.preferences()
        self.prefs.save(self.qsettings)
        set_custom_directory(self.prefs.ffmpeg_dir or None)
        self._estimate_cache.clear()
        new_default = self.prefs.default_output_dir(self.video.path if self.video else None)
        if not self.settings_widget.output_dir_customized or new_default != old_default:
            self.settings_widget.output_dir_customized = False
            self.settings_widget.set_output_dir(new_default)
        self.settings_widget.set_app_preferences(self.prefs.jpeg_prefix, self.prefs.webp_backend)
        self.check_dependencies()

    # -- helpers ----------------------------------------------------------------

    def _run_task(self, tag, fn, on_success, on_failure) -> None:
        task = Task(tag, fn)
        task.setAutoDelete(False)
        task.signals.finished.connect(on_success)
        task.signals.failed.connect(on_failure)
        task.signals.finished.connect(lambda *_a, t=task: self._tasks.discard(t))
        task.signals.failed.connect(lambda *_a, t=task: self._tasks.discard(t))
        self._tasks.add(task)
        QThreadPool.globalInstance().start(task)

    def _restore_geometry(self) -> None:
        geometry = self.qsettings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)

    # -- window events -------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self.is_converting() and first_local_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        path = first_local_file(event)
        if path:
            event.acceptProposedAction()
            self.load_video(path)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.is_converting():
            if not self._closing:
                answer = QMessageBox.question(
                    self,
                    "Conversion in progress",
                    "A conversion is still running. Stop it and quit? Partial output will be removed.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                self._closing = True
                self.progress.status.setText("Stopping…")
                self.conversion.worker.cancel()
            # The window closes from _on_conversion_done once cleanup has finished.
            event.ignore()
            return
        self._cancel_estimate()
        self.preview.source.clear()
        self.qsettings.setValue("window/geometry", self.saveGeometry())
        self.settings_widget.save_state(self.qsettings)
        QThreadPool.globalInstance().waitForDone(3000)
        super().closeEvent(event)
