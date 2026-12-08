"""Source player, output preview (WebP / JPEG gallery), comparison and summary."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QImageReader, QKeySequence, QMovie, QPixmap, QResizeEvent, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.converter_base import ConversionResult
from core.video_info import VideoInfo, extract_frame_png
from ui.theme import icon
from ui.widgets import StatTile, label
from utils.file_utils import format_bytes, format_duration
from workers.conversion_worker import Task


def _fit(pixmap_size: QSize, box: QSize) -> QSize:
    return pixmap_size.scaled(box, Qt.AspectRatioMode.KeepAspectRatio)


class ImageStage(QLabel):
    """Shows a pixmap scaled to fit while keeping its aspect ratio."""

    def __init__(self, placeholder: str = "") -> None:
        super().__init__()
        self.setObjectName("Stage")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(160, 120)
        self._pixmap: QPixmap | None = None
        self._placeholder = placeholder
        self.setText(placeholder)
        self.setStyleSheet("color:#5f636b;")

    def set_image(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap if pixmap and not pixmap.isNull() else None
        self._refresh()

    def set_message(self, text: str) -> None:
        self._pixmap = None
        self.setPixmap(QPixmap())
        self.setText(text)

    def _refresh(self) -> None:
        if self._pixmap is None:
            self.setPixmap(QPixmap())
            self.setText(self._placeholder)
            return
        box = self.contentsRect().size() - QSize(4, 4)
        target = _fit(self._pixmap.size(), box)
        # Never enlarge small images; show them at native size instead.
        if target.width() > self._pixmap.width():
            target = self._pixmap.size()
        scaled = self._pixmap.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(1.0)
        self.setPixmap(scaled)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._refresh()


# -- Source player -----------------------------------------------------------


class SourcePlayer(QWidget):
    start_requested = Signal(float)
    end_requested = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.stack = QStackedWidget()
        self.stack.setObjectName("Stage")
        self.video_widget = QVideoWidget()
        self.video_widget.setStyleSheet("background:#0a0a0c;")
        self.message = ImageStage("Load a video to preview it here.")
        self.stack.addWidget(self.message)
        self.stack.addWidget(self.video_widget)
        layout.addWidget(self.stack, 1)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.play_button = QPushButton()
        self.play_button.setIcon(icon("play"))
        self.play_button.setIconSize(QSize(18, 18))
        self.play_button.setFixedSize(36, 32)
        self.play_button.setToolTip("Play / pause (Space)")
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        controls.addWidget(self.play_button)
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setCursor(Qt.CursorShape.PointingHandCursor)
        controls.addWidget(self.position, 1)
        self.time_label = label("0:00.000 / 0:00.000", "Hint")
        self.time_label.setMinimumWidth(130)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        controls.addWidget(self.time_label)
        self.mark_start = QPushButton("Set start")
        self.mark_end = QPushButton("Set end")
        for button, tip in ((self.mark_start, "Use the current position as the start time"),
                            (self.mark_end, "Use the current position as the end time")):
            button.setObjectName("Ghost")
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            controls.addWidget(button)
        layout.addLayout(controls)

        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.6)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video_widget)
        self.player.durationChanged.connect(lambda ms: self.position.setRange(0, int(ms)))
        self.player.positionChanged.connect(self._on_position)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)
        self.position.sliderMoved.connect(self.player.setPosition)
        self.position.sliderPressed.connect(lambda: self.player.setPosition(self.position.value()))
        self.play_button.clicked.connect(self.toggle)
        self.mark_start.clicked.connect(lambda: self.start_requested.emit(self.player.position() / 1000))
        self.mark_end.clicked.connect(lambda: self.end_requested.emit(self.player.position() / 1000))
        self._set_controls_enabled(False)

    def _set_controls_enabled(self, enabled: bool) -> None:
        for widget in (self.play_button, self.position, self.mark_start, self.mark_end):
            widget.setEnabled(enabled)

    def load(self, video: VideoInfo, poster: QPixmap | None = None) -> None:
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(video.path)))
        self.stack.setCurrentWidget(self.video_widget)
        self._set_controls_enabled(True)

    def clear(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        self.message.set_message("Load a video to preview it here.")
        self.stack.setCurrentWidget(self.message)
        self.time_label.setText("0:00.000 / 0:00.000")
        self._set_controls_enabled(False)

    def toggle(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif not self.player.source().isEmpty():
            self.player.play()

    def pause(self) -> None:
        self.player.pause()

    def _on_position(self, ms: int) -> None:
        if not self.position.isSliderDown():
            self.position.setValue(ms)
        self.time_label.setText(f"{format_duration(ms / 1000)} / {format_duration(self.player.duration() / 1000)}")

    def _on_state(self, state: QMediaPlayer.PlaybackState) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_button.setIcon(icon("pause" if playing else "play"))

    def _on_error(self, _error, message: str) -> None:
        # Playback problems don't affect conversion, which uses FFmpeg directly.
        self.message.set_message(f"In-app playback isn't available for this file:\n{message}\n\nConversion still works.")
        self.stack.setCurrentWidget(self.message)
        self.play_button.setEnabled(False)


# -- Output: animated WebP ---------------------------------------------------


class WebPView(QWidget):
    CACHE_LIMIT_BYTES = 768 * 1024 * 1024

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.stage = QLabel()
        self.stage.setObjectName("Stage")
        self.stage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stage.setMinimumSize(160, 120)
        layout.addWidget(self.stage, 1)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.play_button = QPushButton()
        self.play_button.setIcon(icon("pause"))
        self.play_button.setIconSize(QSize(18, 18))
        self.play_button.setFixedSize(36, 32)
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_button = QPushButton("‹")
        self.next_button = QPushButton("›")
        for button, tip in ((self.prev_button, "Previous frame"), (self.next_button, "Next frame")):
            button.setFixedSize(32, 32)
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        controls.addWidget(self.play_button)
        controls.addWidget(self.prev_button)
        controls.addWidget(self.next_button)
        self.frame_label = label("", "Hint")
        controls.addWidget(self.frame_label)
        controls.addStretch()
        self.caption = label("", "Hint")
        controls.addWidget(self.caption)
        layout.addLayout(controls)
        self.movie: QMovie | None = None
        self._can_seek = False
        self._native = QSize()
        self.play_button.clicked.connect(self.toggle)
        self.prev_button.clicked.connect(lambda: self.step(-1))
        self.next_button.clicked.connect(lambda: self.step(1))

    def load(self, path: Path, width: int, height: int) -> None:
        self.unload()
        self._native = QSize(width, height)
        self.movie = QMovie(str(path))
        # QMovie can only jump to arbitrary frames when it caches them. Cache when the
        # decoded animation is reasonably small; otherwise step forward only.
        frames = max(1, QImageReader(str(path)).imageCount())
        self._can_seek = width * height * 4 * frames <= self.CACHE_LIMIT_BYTES
        self.movie.setCacheMode(QMovie.CacheMode.CacheAll if self._can_seek else QMovie.CacheMode.CacheNone)
        self.prev_button.setEnabled(self._can_seek)
        self.prev_button.setToolTip("Previous frame" if self._can_seek else "Too large to step backwards")
        self.movie.frameChanged.connect(self._on_frame)
        self.stage.setMovie(self.movie)
        self._apply_scale()
        self.movie.start()
        self.play_button.setIcon(icon("pause"))
        self.caption.setText(f"{path.name} · {width} × {height}")

    def unload(self) -> None:
        if self.movie:
            self.movie.stop()
            self.stage.setMovie(None)
            self.movie.deleteLater()
            self.movie = None
        self.stage.clear()

    def toggle(self) -> None:
        if not self.movie:
            return
        paused = self.movie.state() == QMovie.MovieState.Running
        self.movie.setPaused(paused)
        self.play_button.setIcon(icon("play" if paused else "pause"))

    def pause(self) -> None:
        if self.movie and self.movie.state() == QMovie.MovieState.Running:
            self.toggle()

    def step(self, delta: int) -> None:
        if not self.movie:
            return
        self.pause()
        if delta > 0 and not self._can_seek:
            self.movie.jumpToNextFrame()
            return
        count = max(1, self.movie.frameCount())
        self.movie.jumpToFrame((self.movie.currentFrameNumber() + delta) % count)

    def _on_frame(self, index: int) -> None:
        count = self.movie.frameCount() if self.movie else 0
        self.frame_label.setText(f"Frame {index + 1} / {count}" if count > 0 else f"Frame {index + 1}")

    def _apply_scale(self) -> None:
        if not self.movie:
            return
        box = self.stage.contentsRect().size() - QSize(4, 4)
        target = _fit(self._native, box)
        if target.width() > self._native.width():
            target = self._native
        self.movie.setScaledSize(target)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_scale()


# -- Output: JPEG gallery ----------------------------------------------------


def _load_thumbnail(path: Path, size: int) -> QImage:
    reader = QImageReader(str(path))
    native = reader.size()
    if native.isValid():
        reader.setScaledSize(_fit(native, QSize(size, size)))
    image = reader.read()
    return image


class FrameInspector(QDialog):
    """Full-size view of one JPEG with keyboard navigation."""

    def __init__(self, files: list[Path], index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Frame inspector")
        self.resize(1000, 720)
        self.files = files
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        self.stage = ImageStage()
        layout.addWidget(self.stage, 1)
        controls = QHBoxLayout()
        self.prev_button = QPushButton("‹ Previous")
        self.next_button = QPushButton("Next ›")
        self.info = label("", "Hint")
        controls.addWidget(self.prev_button)
        controls.addWidget(self.next_button)
        controls.addSpacing(10)
        controls.addWidget(self.info, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        controls.addWidget(close)
        layout.addLayout(controls)
        self.prev_button.clicked.connect(lambda: self.show_index(self.index - 1))
        self.next_button.clicked.connect(lambda: self.show_index(self.index + 1))
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, lambda: self.show_index(self.index - 1))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, lambda: self.show_index(self.index + 1))
        self.index = 0
        self.show_index(index)

    def show_index(self, index: int) -> None:
        if not self.files:
            return
        self.index = max(0, min(len(self.files) - 1, index))
        path = self.files[self.index]
        pixmap = QPixmap(str(path))
        self.stage.set_image(pixmap)
        size = path.stat().st_size if path.exists() else 0
        self.info.setText(
            f"{path.name} · {pixmap.width()} × {pixmap.height()} · {format_bytes(size)} · "
            f"frame {self.index + 1} of {len(self.files)}  (← → to navigate)"
        )
        self.prev_button.setEnabled(self.index > 0)
        self.next_button.setEnabled(self.index < len(self.files) - 1)


class JpegGallery(QWidget):
    THUMB = 160

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.list = QListWidget()
        self.list.setObjectName("Gallery")
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(self.THUMB, self.THUMB))
        self.list.setGridSize(QSize(self.THUMB + 22, self.THUMB + 34))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setSpacing(4)
        self.list.setWordWrap(False)
        self.list.itemActivated.connect(self._inspect)
        layout.addWidget(self.list, 1)
        self.caption = label("Double-click a frame to inspect it.", "Hint")
        layout.addWidget(self.caption)
        self.files: list[Path] = []
        self._generation = 0
        self._tasks: set[Task] = set()
        self._placeholder = QPixmap(self.THUMB, round(self.THUMB * 9 / 16))
        self._placeholder.fill(Qt.GlobalColor.black)
        # Thumbnails are decoded in small batches as the user scrolls.
        self._pending: list[int] = []
        self._pump = QTimer(self)
        self._pump.setInterval(0)
        self._pump.timeout.connect(self._request_more)

    def load(self, files: list[Path], width: int, height: int) -> None:
        self.clear()
        self.files = files
        thumb = _fit(QSize(width, height), QSize(self.THUMB, self.THUMB))
        self.list.setGridSize(QSize(self.THUMB + 20, thumb.height() + 34))
        self._placeholder = QPixmap(thumb)
        self._placeholder.fill(Qt.GlobalColor.black)
        for index, path in enumerate(files):
            item = QListWidgetItem(QPixmap(self._placeholder), path.name)
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setToolTip(str(path))
            self.list.addItem(item)
        self._pending = list(range(len(files)))
        self._pump.start()

    def clear(self) -> None:
        self._generation += 1
        self._pending.clear()
        self._pump.stop()
        self.list.clear()
        self.files = []

    def _request_more(self) -> None:
        # Keep at most a few decode tasks in flight to stay responsive.
        while self._pending and len(self._tasks) < 4:
            index = self._pending.pop(0)
            generation = self._generation
            path = self.files[index]
            task = Task((generation, index), lambda p=path: _load_thumbnail(p, self.THUMB))
            task.setAutoDelete(False)
            task.signals.finished.connect(self._on_thumbnail)
            task.signals.failed.connect(lambda tag, _msg, t=task: self._tasks.discard(t))
            task.signals.finished.connect(lambda *_a, t=task: self._tasks.discard(t))
            self._tasks.add(task)
            QThreadPool.globalInstance().start(task)
        if not self._pending:
            self._pump.stop()
        elif len(self._tasks) >= 4:
            self._pump.setInterval(15)

    def _on_thumbnail(self, tag: tuple[int, int], image: QImage) -> None:
        generation, index = tag
        if generation != self._generation or image.isNull():
            return
        item = self.list.item(index)
        if item:
            item.setIcon(QPixmap.fromImage(image))
        if self._pending and not self._pump.isActive():
            self._pump.start()

    def _inspect(self, item: QListWidgetItem) -> None:
        FrameInspector(self.files, int(item.data(Qt.ItemDataRole.UserRole)), self).exec()


# -- Comparison ----------------------------------------------------------------


class WebPFrameReader:
    """Random access to animated WebP frames, decoded with Pillow off the UI thread.

    Pillow decodes forward from the nearest position, and only one decoded
    frame is held at a time, so memory stays flat for long animations.
    """

    def __init__(self, path: Path) -> None:
        from PIL import Image

        self._image = Image.open(path)
        self._lock = threading.Lock()

    def frame(self, index: int) -> QImage:
        with self._lock:
            self._image.seek(index)
            rgba = self._image.convert("RGBA")
        data = rgba.tobytes("raw", "RGBA")
        return QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()

    def close(self) -> None:
        with self._lock:
            self._image.close()



class CompareView(QWidget):
    """Source frame next to the converted frame at the same moment."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        stages = QGridLayout()
        stages.setHorizontalSpacing(10)
        stages.addWidget(label("ORIGINAL", "SectionTitle"), 0, 0)
        stages.addWidget(label("CONVERTED", "SectionTitle"), 0, 1)
        self.original = ImageStage("—")
        self.converted = ImageStage("—")
        stages.addWidget(self.original, 1, 0)
        stages.addWidget(self.converted, 1, 1)
        stages.setRowStretch(1, 1)
        layout.addLayout(stages, 1)
        controls = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        controls.addWidget(self.slider, 1)
        self.caption = label("", "Hint")
        self.caption.setMinimumWidth(220)
        self.caption.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        controls.addWidget(self.caption)
        layout.addLayout(controls)
        layout.addWidget(label(
            "Both sides are shown at the output resolution, so differences come from encoding only.", "Hint"
        ))

        self._video: VideoInfo | None = None
        self._result: ConversionResult | None = None
        self._start_time = 0.0
        self._webp: WebPFrameReader | None = None
        self._request_id = 0
        self._tasks: set[Task] = set()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._update_frames)
        self.slider.valueChanged.connect(lambda _v: self._debounce.start())

    def load(self, video: VideoInfo, result: ConversionResult, start_time: float) -> None:
        self.clear()
        self._video, self._result, self._start_time = video, result, start_time
        if result.output_path.suffix.lower() == ".webp":
            self._webp = WebPFrameReader(result.output_path)
        self.slider.setRange(0, max(0, result.frame_count - 1))
        self.slider.setValue(0)
        self._update_frames()

    def clear(self) -> None:
        self._request_id += 1
        self._video = self._result = None
        if self._webp:
            self._webp.close()
            self._webp = None
        self.original.set_message("—")
        self.converted.set_message("—")
        self.caption.setText("")

    def _frame_time(self, index: int) -> float:
        times = self._result.frame_times if self._result else []
        if index < len(times):
            return times[index]
        return index / self._result.fps if self._result and self._result.fps else 0.0

    def _update_frames(self) -> None:
        if not self._video or not self._result:
            return
        index = self.slider.value()
        clip_time = self._frame_time(index)
        self.caption.setText(
            f"Frame {index + 1} / {self._result.frame_count} · {format_duration(self._start_time + clip_time)}"
        )
        self._request_id += 1
        request_id = self._request_id
        # Converted side
        if self._webp:
            reader = self._webp
            self._start_task(("converted", request_id), lambda: reader.frame(index))
        elif index < len(self._result.files):
            self.converted.set_image(QPixmap(str(self._result.files[index])))
        # Original side, decoded by FFmpeg at the output resolution
        video, width = self._video, self._result.width
        # Output frames are stamped with the start of their time slot, and the kept
        # frame is the first source frame in that slot, which is exactly what an
        # accurate seek returns. The 1 ms margin absorbs millisecond rounding.
        timestamp = max(0.0, self._start_time + clip_time - 0.001)
        self._start_task(("original", request_id), lambda: extract_frame_png(video, timestamp, max_width=width))

    def _start_task(self, tag: tuple[str, int], fn) -> None:
        task = Task(tag, fn)
        task.setAutoDelete(False)
        task.signals.finished.connect(self._on_frame_ready)
        task.signals.failed.connect(self._on_frame_failed)
        task.signals.finished.connect(lambda *_a, t=task: self._tasks.discard(t))
        task.signals.failed.connect(lambda *_a, t=task: self._tasks.discard(t))
        self._tasks.add(task)
        QThreadPool.globalInstance().start(task)

    def _on_frame_ready(self, tag: tuple[str, int], data: bytes | QImage) -> None:
        side, request_id = tag
        if request_id != self._request_id:
            return
        if side == "converted":
            self.converted.set_image(QPixmap.fromImage(data))
            return
        pixmap = QPixmap()
        pixmap.loadFromData(data, "PNG")
        self.original.set_image(pixmap)

    def _on_frame_failed(self, tag: tuple[str, int], message: str) -> None:
        side, request_id = tag
        if request_id == self._request_id:
            stage = self.converted if side == "converted" else self.original
            stage.set_message(f"Could not decode this frame:\n{message}")


# -- Container -----------------------------------------------------------------


class PreviewWidget(QWidget):
    SOURCE_TAB, OUTPUT_TAB, COMPARE_TAB = range(3)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.source = SourcePlayer()
        self.output_stack = QStackedWidget()
        self.output_empty = ImageStage("Your converted WebP or JPEG frames will appear here.")
        self.webp_view = WebPView()
        self.gallery = JpegGallery()
        for widget in (self.output_empty, self.webp_view, self.gallery):
            self.output_stack.addWidget(widget)
        self.compare = CompareView()
        self.tabs.addTab(self.source, "Original video")
        self.tabs.addTab(self.output_stack, "Output")
        self.tabs.addTab(self.compare, "Compare")
        self.tabs.setTabEnabled(self.OUTPUT_TAB, False)
        self.tabs.setTabEnabled(self.COMPARE_TAB, False)
        self.tabs.currentChanged.connect(self._on_tab)
        layout.addWidget(self.tabs)

    def _on_tab(self, index: int) -> None:
        if index != self.SOURCE_TAB:
            self.source.pause()
        if index != self.OUTPUT_TAB:
            self.webp_view.pause()

    def load_video(self, video: VideoInfo) -> None:
        self.clear_output()
        self.source.load(video)
        self.tabs.setCurrentIndex(self.SOURCE_TAB)

    def clear(self) -> None:
        self.clear_output()
        self.source.clear()

    def clear_output(self) -> None:
        self.webp_view.unload()
        self.gallery.clear()
        self.compare.clear()
        self.output_stack.setCurrentWidget(self.output_empty)
        self.tabs.setTabEnabled(self.OUTPUT_TAB, False)
        self.tabs.setTabEnabled(self.COMPARE_TAB, False)
        if self.tabs.currentIndex() != self.SOURCE_TAB:
            self.tabs.setCurrentIndex(self.SOURCE_TAB)

    def show_result(self, video: VideoInfo, result: ConversionResult, start_time: float) -> None:
        self.source.pause()
        if result.output_path.suffix.lower() == ".webp":
            self.webp_view.load(result.output_path, result.width, result.height)
            self.output_stack.setCurrentWidget(self.webp_view)
        else:
            self.gallery.load(result.files, result.width, result.height)
            self.output_stack.setCurrentWidget(self.gallery)
        self.compare.load(video, result, start_time)
        self.tabs.setTabEnabled(self.OUTPUT_TAB, True)
        self.tabs.setTabEnabled(self.COMPARE_TAB, True)
        self.tabs.setCurrentIndex(self.OUTPUT_TAB)


class SummaryBar(QFrame):
    """Row of stat tiles: planned output before conversion, real numbers after."""

    MIN_TILE_WIDTH = 128

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        self._columns = 0
        self.tiles: dict[str, StatTile] = {}
        for key in ("Output", "Frame rate", "Frames", "Dimensions", "Duration", "Size", "Time"):
            self.tiles[key] = StatTile(key)
        # Tracked explicitly: isHidden() is also true for tiles not yet in the layout.
        self._hidden_keys = {"Time"}
        self._reflow(force=True)

    def _visible_tiles(self) -> list[StatTile]:
        return [tile for key, tile in self.tiles.items() if key not in self._hidden_keys]

    def _reflow(self, force: bool = False) -> None:
        """Wrap the tiles onto extra rows when the window is narrow."""
        tiles = self._visible_tiles()
        width = self.width() if self.width() > 0 else 900
        columns = max(2, min(len(tiles), (width + 8) // (self.MIN_TILE_WIDTH + 8)))
        if columns == self._columns and not force:
            return
        self._columns = columns
        for key, tile in self.tiles.items():
            self._grid.removeWidget(tile)
            tile.setVisible(key not in self._hidden_keys)
        for column in range(self._grid.columnCount()):
            self._grid.setColumnStretch(column, 0)
        for index, tile in enumerate(tiles):
            self._grid.addWidget(tile, index // columns, index % columns)
        for column in range(columns):
            self._grid.setColumnStretch(column, 1)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._reflow()

    def set(self, key: str, value: str, title: str | None = None, tooltip: str = "") -> None:
        tile = self.tiles[key]
        tile.set_value(value, tooltip)
        if title:
            tile.title.setText(title)

    def show_time(self, visible: bool) -> None:
        if ("Time" in self._hidden_keys) == visible:
            self._hidden_keys.symmetric_difference_update({"Time"})
            self._reflow(force=True)
