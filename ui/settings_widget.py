"""Conversion mode and all per-conversion settings."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.options import (
    MAX_FPS,
    MAX_OUTPUT_DIMENSION,
    MIN_FPS,
    WIDTH_PRESETS,
    ConversionMode,
    ConversionOptions,
    JpegSettings,
    ResizeOption,
    WebPBackend,
    WebPSettings,
    effective_fps,
    estimate_frame_count,
)
from core.video_info import VideoInfo
from ui.widgets import Card, SegmentedControl, SliderField, TimeEdit, label
from utils.file_utils import format_duration, sanitize_filename_part
from utils.validators import ValidationError, validate_time_range

FPS_PRESETS = (5, 10, 15, 20, 24, 30)
LOOP_INFINITE, LOOP_ONCE, LOOP_CUSTOM = range(3)


def _fps_text(fps: float) -> str:
    return f"{fps:.3f}".rstrip("0").rstrip(".")


class FrameRateControl(QWidget):
    """Slider (1-30), presets and a custom value box kept in sync."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        readout = QHBoxLayout()
        readout.setSpacing(6)
        self.big_value = label("15", "BigValue")
        readout.addWidget(self.big_value, 0, Qt.AlignmentFlag.AlignBottom)
        readout.addWidget(label("FPS", "BigUnit"), 0, Qt.AlignmentFlag.AlignBottom)
        readout.addStretch()
        readout.addWidget(label("Custom", "FieldLabel"))
        self.spin = QSpinBox()
        self.spin.setRange(MIN_FPS, MAX_FPS)
        self.spin.setSuffix(" fps")
        self.spin.setFixedWidth(78)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.spin.setToolTip(f"Enter any whole value from {MIN_FPS} to {MAX_FPS}")
        readout.addWidget(self.spin)
        layout.addLayout(readout)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(MIN_FPS, MAX_FPS)
        self.slider.setPageStep(5)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.slider)

        presets = QHBoxLayout()
        presets.setSpacing(6)
        self._preset_group = QButtonGroup(self)
        self._preset_group.setExclusive(False)
        for fps in FPS_PRESETS:
            chip = QPushButton(str(fps))
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(f"{fps} frames per second")
            self._preset_group.addButton(chip, fps)
            presets.addWidget(chip)
        layout.addLayout(presets)

        self.note = label("", "Hint", wrap=True)
        layout.addWidget(self.note)

        self.slider.valueChanged.connect(self.set_value)
        self.spin.valueChanged.connect(self.set_value)
        self._preset_group.idClicked.connect(self.set_value)
        self.set_value(15)

    def value(self) -> int:
        return self.slider.value()

    def set_value(self, fps: int) -> None:
        fps = max(MIN_FPS, min(MAX_FPS, int(fps)))
        for widget in (self.slider, self.spin):
            widget.blockSignals(True)
            widget.setValue(fps)
            widget.blockSignals(False)
        for button in self._preset_group.buttons():
            button.setChecked(self._preset_group.id(button) == fps)
        self.big_value.setText(str(fps))
        self.changed.emit()

    def update_note(self, video: VideoInfo | None) -> None:
        if video is None:
            self.note.setText(f"Frames are sampled from the video at this rate (maximum {MAX_FPS} FPS).")
            self.note.setObjectName("Hint")
        elif video.is_variable_frame_rate:
            self.note.setText(
                f"Variable frame rate source (avg {_fps_text(video.fps or 0)} fps). Frames are picked by "
                "timestamp and never duplicated."
            )
            self.note.setObjectName("Hint")
        elif video.fps and self.value() > video.fps + 1e-3:
            self.note.setText(
                f"Source is {_fps_text(video.fps)} fps, so the output uses {_fps_text(video.fps)} fps. "
                "Frames are never duplicated to reach a higher rate."
            )
            self.note.setObjectName("Warning")
        else:
            self.note.setText(f"Source is {_fps_text(video.fps or 0)} fps.")
            self.note.setObjectName("Hint")
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)


class SizeControl(QWidget):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._video: VideoInfo | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.combo = QComboBox()
        self.combo.addItem("Original", None)
        for width in WIDTH_PRESETS:
            self.combo.addItem(f"{width} px wide", width)
        self.combo.addItem("Custom width", -1)
        self.combo.setCurrentIndex(2)  # 720 px is a good web default
        row.addWidget(self.combo, 1)
        self.custom = QSpinBox()
        self.custom.setRange(16, MAX_OUTPUT_DIMENSION)
        self.custom.setValue(640)
        self.custom.setSuffix(" px")
        self.custom.setFixedWidth(96)
        self.custom.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.custom.hide()
        row.addWidget(self.custom)
        layout.addLayout(row)
        self.readout = label("", "Hint", wrap=True)
        layout.addWidget(self.readout)
        self.combo.currentIndexChanged.connect(self._on_change)
        self.custom.valueChanged.connect(self._on_change)

    def _on_change(self) -> None:
        self.custom.setVisible(self.combo.currentData() == -1)
        self.update_readout()
        self.changed.emit()

    def set_video(self, video: VideoInfo | None) -> None:
        self._video = video
        self.combo.setItemText(0, f"Original ({video.width} px)" if video else "Original")
        self.update_readout()

    def resize_option(self) -> ResizeOption:
        data = self.combo.currentData()
        if data == -1:
            return ResizeOption(self.custom.value(), allow_upscale=True)
        return ResizeOption(data)

    def update_readout(self) -> None:
        if not self._video:
            self.readout.setText("Aspect ratio is always preserved.")
            return
        option = self.resize_option()
        width, height = option.resolve(self._video.width, self._video.height)
        text = f"Output size: {width} × {height} px · aspect ratio preserved"
        if option.width and not option.allow_upscale and option.width > self._video.width:
            text += f"\nThe source is only {self._video.width} px wide, so it is not upscaled."
        elif option.allow_upscale and width > self._video.width:
            text += "\nUpscaling adds file size without adding detail."
        self.readout.setText(text)


class SettingsWidget(QWidget):
    """Left-panel controls. Emits ``changed`` whenever the output would change."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._video: VideoInfo | None = None
        self._jpeg_prefix = "frame_"
        self._webp_backend = WebPBackend.AUTO
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # Mode
        self.mode_switch = SegmentedControl(["Animated WebP", "JPEG Sequence"])
        layout.addWidget(self.mode_switch)

        # Frame rate
        fps_card = Card("Frame rate")
        self.fps = FrameRateControl()
        fps_card.body.addWidget(self.fps)
        layout.addWidget(fps_card)

        # Time range
        range_card = Card("Time range")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.addWidget(label("Start", "FieldLabel"), 0, 0)
        grid.addWidget(label("End", "FieldLabel"), 0, 1)
        self.start_edit = TimeEdit()
        self.end_edit = TimeEdit()
        grid.addWidget(self.start_edit, 1, 0)
        grid.addWidget(self.end_edit, 1, 1)
        range_card.body.addLayout(grid)
        range_row = QHBoxLayout()
        self.range_summary = label("", "Hint", wrap=True)
        range_row.addWidget(self.range_summary, 1)
        self.reset_range = QPushButton("Full video")
        self.reset_range.setObjectName("Ghost")
        self.reset_range.setCursor(Qt.CursorShape.PointingHandCursor)
        range_row.addWidget(self.reset_range)
        range_card.body.addLayout(range_row)
        self.range_error = label("", "Error", wrap=True)
        self.range_error.hide()
        range_card.body.addWidget(self.range_error)
        layout.addWidget(range_card)

        # Size
        size_card = Card("Output size")
        self.size = SizeControl()
        size_card.body.addWidget(self.size)
        layout.addWidget(size_card)

        # WebP
        self.webp_card = Card("WebP encoding")
        self.webp_quality = SliderField("Quality", 0, 100, 80, "Smaller file", "Better image")
        self.webp_compression = SliderField("Compression effort", 0, 6, 6, "Faster", "Smaller file")
        self.webp_card.body.addWidget(self.webp_quality)
        self.webp_card.body.addWidget(self.webp_compression)
        self.compression_hint = label("", "Hint", wrap=True)
        self.webp_card.body.addWidget(self.compression_hint)
        self.webp_compression.valueChanged.connect(self._update_compression_hint)
        self._update_compression_hint(self.webp_compression.value())
        loop_row = QHBoxLayout()
        loop_row.addWidget(label("Looping", "FieldLabel"))
        loop_row.addStretch()
        self.loop_combo = QComboBox()
        self.loop_combo.addItems(["Infinite", "Play once", "Custom count"])
        loop_row.addWidget(self.loop_combo)
        self.loop_count = QSpinBox()
        self.loop_count.setRange(2, 65535)
        self.loop_count.setValue(3)
        self.loop_count.setSuffix(" plays")
        self.loop_count.setFixedWidth(96)
        self.loop_count.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.loop_count.hide()
        loop_row.addWidget(self.loop_count)
        self.webp_card.body.addLayout(loop_row)
        self.webp_card.body.addWidget(label("Audio is removed automatically.", "Hint"))
        layout.addWidget(self.webp_card)

        # JPEG
        self.jpeg_card = Card("JPEG encoding")
        self.jpeg_quality = SliderField("Quality", 1, 100, 90, "Smaller files", "Better image")
        self.jpeg_card.body.addWidget(self.jpeg_quality)
        self.jpeg_names = label("", "Hint", wrap=True)
        self.jpeg_card.body.addWidget(self.jpeg_names)
        layout.addWidget(self.jpeg_card)

        # Output folder
        output_card = Card("Save to")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Choose a folder")
        self.output_dir_customized = False  # True once the user picks a folder this session
        self.output_edit.textEdited.connect(lambda _t: setattr(self, "output_dir_customized", True))
        row.addWidget(self.output_edit, 1)
        browse = QPushButton("Browse…")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self._browse_output)
        row.addWidget(browse)
        output_card.body.addLayout(row)
        self.destination = label("", "Hint", wrap=True)
        self.destination.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        output_card.body.addWidget(self.destination)
        layout.addWidget(output_card)
        layout.addStretch()

        # Coalesce bursts of changes (e.g. dragging a slider) into one signal.
        self._change_timer = QTimer(self)
        self._change_timer.setSingleShot(True)
        self._change_timer.setInterval(30)
        self._change_timer.timeout.connect(self._emit_changed)

        self.mode_switch.changed.connect(self._on_mode_changed)
        for signal in (
            self.fps.changed,
            self.size.changed,
            self.webp_quality.valueChanged,
            self.webp_compression.valueChanged,
            self.jpeg_quality.valueChanged,
            self.loop_count.valueChanged,
            self.start_edit.timeChanged,
            self.end_edit.timeChanged,
            self.output_edit.textChanged,
        ):
            signal.connect(self._schedule_change)
        self.loop_combo.currentIndexChanged.connect(self._on_loop_changed)
        self.reset_range.clicked.connect(self.reset_time_range)
        self._on_mode_changed(0)
        self.set_video(None)

    # -- public API -------------------------------------------------------

    def mode(self) -> ConversionMode:
        return ConversionMode.WEBP if self.mode_switch.index() == 0 else ConversionMode.JPEG

    def set_video(self, video: VideoInfo | None) -> None:
        self._video = video
        self.size.set_video(video)
        if video:
            self.start_edit.set_seconds(0.0)
            self.end_edit.set_seconds(video.duration)
        else:
            self.start_edit.clear()
            self.end_edit.clear()
        for widget in (self.start_edit, self.end_edit, self.reset_range):
            widget.setEnabled(video is not None)
        self._schedule_change()

    def set_start(self, seconds: float) -> None:
        self.start_edit.set_seconds(seconds)
        self._schedule_change()

    def set_end(self, seconds: float) -> None:
        self.end_edit.set_seconds(seconds)
        self._schedule_change()

    def reset_time_range(self) -> None:
        if self._video:
            self.start_edit.set_seconds(0.0)
            self.end_edit.set_seconds(self._video.duration)
            self._schedule_change()

    def output_dir(self) -> Path | None:
        text = self.output_edit.text().strip()
        return Path(text).expanduser() if text else None

    def set_output_dir(self, path: Path) -> None:
        self.output_edit.setText(str(path))

    def set_app_preferences(self, jpeg_prefix: str, webp_backend: WebPBackend) -> None:
        self._jpeg_prefix = sanitize_filename_part(jpeg_prefix) or "frame_"
        self._webp_backend = webp_backend
        self._schedule_change()

    def time_range(self) -> tuple[float, float]:
        if not self._video:
            raise ValidationError("Choose a video first.")
        return validate_time_range(self.start_edit.seconds(), self.end_edit.seconds(), self._video.duration)

    def options(self) -> ConversionOptions:
        """Current settings. Raises ValidationError if they can't be used."""
        start, end = self.time_range()
        loop_index = self.loop_combo.currentIndex()
        loop_count = {LOOP_INFINITE: 0, LOOP_ONCE: 1}.get(loop_index, self.loop_count.value())
        return ConversionOptions(
            mode=self.mode(),
            fps=self.fps.value(),
            start_time=start,
            end_time=end,
            resize=self.size.resize_option(),
            webp=WebPSettings(self.webp_quality.value(), self.webp_compression.value(), loop_count),
            jpeg=JpegSettings(self.jpeg_quality.value(), self._jpeg_prefix),
            webp_backend=self._webp_backend,
        )

    def set_destination_text(self, text: str) -> None:
        self.destination.setText(text)

    # -- persistence ------------------------------------------------------

    def save_state(self, settings: QSettings) -> None:
        settings.setValue("conversion/mode", self.mode_switch.index())
        settings.setValue("conversion/fps", self.fps.value())
        settings.setValue("conversion/size_index", self.size.combo.currentIndex())
        settings.setValue("conversion/custom_width", self.size.custom.value())
        settings.setValue("conversion/webp_quality", self.webp_quality.value())
        settings.setValue("conversion/webp_compression", self.webp_compression.value())
        settings.setValue("conversion/loop_mode", self.loop_combo.currentIndex())
        settings.setValue("conversion/loop_count", self.loop_count.value())
        settings.setValue("conversion/jpeg_quality", self.jpeg_quality.value())

    def restore_state(self, settings: QSettings) -> None:
        def get(key: str, default: int) -> int:
            try:
                return int(settings.value(f"conversion/{key}", default))
            except (TypeError, ValueError):
                return default

        self.mode_switch.set_index(get("mode", 0) if get("mode", 0) in (0, 1) else 0)
        self.fps.set_value(get("fps", 15))
        index = get("size_index", 2)
        self.size.combo.setCurrentIndex(index if 0 <= index < self.size.combo.count() else 2)
        self.size.custom.setValue(get("custom_width", 640))
        self.webp_quality.setValue(get("webp_quality", 80))
        self.webp_compression.setValue(get("webp_compression", 6))
        loop_mode = get("loop_mode", 0)
        self.loop_combo.setCurrentIndex(loop_mode if 0 <= loop_mode <= 2 else 0)
        self.loop_count.setValue(get("loop_count", 3))
        self.jpeg_quality.setValue(get("jpeg_quality", 90))

    # -- internals --------------------------------------------------------

    def _browse_output(self) -> None:
        start = str(self.output_dir() or Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Choose where converted files are saved", start)
        if folder:
            self.output_dir_customized = True
            self.output_edit.setText(folder)

    def _on_mode_changed(self, index: int) -> None:
        self.webp_card.setVisible(index == 0)
        self.jpeg_card.setVisible(index == 1)
        self._schedule_change()

    def _update_compression_hint(self, level: int) -> None:
        if level >= 5:
            text = ("Maximum effort: smallest files, but encoding can take many times longer "
                    "than level 4 for a few percent of savings.")
        elif level == 4:
            text = "Balanced: fast encoding with files only slightly larger than level 6."
        else:
            text = "Fastest encoding; files are noticeably larger."
        self.compression_hint.setText(text)

    def _on_loop_changed(self, index: int) -> None:
        self.loop_count.setVisible(index == LOOP_CUSTOM)
        self._schedule_change()

    def _schedule_change(self, *_args) -> None:
        self._change_timer.start()

    def _emit_changed(self) -> None:
        self._refresh_hints()
        self.changed.emit()

    def _refresh_hints(self) -> None:
        self.fps.update_note(self._video)
        video = self._video
        if not video:
            self.range_summary.setText("Load a video to choose a range.")
            self.range_error.hide()
            self.jpeg_names.setText(f"Files are numbered {self._jpeg_prefix}0001.jpg, {self._jpeg_prefix}0002.jpg, …")
            return
        try:
            start, end = self.time_range()
        except ValidationError as exc:
            self.range_error.setText(str(exc))
            self.range_error.show()
            self.range_summary.setText("")
            return
        self.range_error.hide()
        clip = end - start
        whole = " (full video)" if start == 0 and end >= video.duration - 1e-3 else ""
        self.range_summary.setText(f"Clip length {format_duration(clip)} of {format_duration(video.duration)}{whole}")
        fps = effective_fps(self.fps.value(), video.fps_ceiling)
        frames = estimate_frame_count(clip, fps, video.fps)
        digits = max(4, len(str(frames + 10)))
        last = f"{self._jpeg_prefix}{frames:0{digits}d}.jpg"
        first = f"{self._jpeg_prefix}{1:0{digits}d}.jpg"
        self.jpeg_names.setText(f"About {frames} files: {first} … {last}, in their own folder.")
