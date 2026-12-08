"""Background workers that keep FFmpeg work off the UI thread."""

from __future__ import annotations

import shutil
import tempfile
import traceback
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThread, Signal, Slot

from core.converter_base import CancelToken, ConversionProgress, ConversionResult
from core.ffmpeg_manager import ConversionCancelled, FFmpegError, FFmpegInfo
from core.jpeg_converter import JpegSequenceConverter
from core.options import ConversionMode, ConversionOptions
from core.video_info import VideoInfo, VideoInfoError
from core.webp_converter import WebPConverter


def _friendly_error(exc: BaseException) -> str:
    if isinstance(exc, (FFmpegError, VideoInfoError, FileExistsError)):
        return str(exc)
    if isinstance(exc, PermissionError):
        return f"Permission denied: {exc.filename or exc}"
    if isinstance(exc, OSError):
        return f"File system error: {exc.strerror or exc}"
    return f"Unexpected error: {exc}"


class ConversionWorker(QObject):
    """Runs one conversion on a dedicated QThread."""

    progress = Signal(object)  # ConversionProgress
    succeeded = Signal(object)  # ConversionResult
    failed = Signal(str)
    cancelled = Signal()
    done = Signal()  # Always emitted last

    def __init__(
        self,
        ffmpeg: FFmpegInfo,
        video: VideoInfo,
        options: ConversionOptions,
        output_path: Path,
        overwrite: bool,
    ) -> None:
        super().__init__()
        self._ffmpeg = ffmpeg
        self._video = video
        self._options = options
        self._output_path = output_path
        self._overwrite = overwrite
        self._token = CancelToken()

    def cancel(self) -> None:
        """Thread-safe: may be called directly from the UI thread."""
        self._token.cancel()

    @Slot()
    def run(self) -> None:
        try:
            converter_cls = WebPConverter if self._options.mode is ConversionMode.WEBP else JpegSequenceConverter
            converter = converter_cls(
                self._ffmpeg, self._video, self._options, self._token, self.progress.emit
            )
            result: ConversionResult = converter.convert(self._output_path, overwrite=self._overwrite)
            if self._token.cancelled:
                self.cancelled.emit()
            else:
                self.succeeded.emit(result)
        except ConversionCancelled:
            self.cancelled.emit()
        except BaseException as exc:  # noqa: BLE001 - every failure must reach the UI
            if self._token.cancelled:
                self.cancelled.emit()
            else:
                traceback.print_exc()
                self.failed.emit(_friendly_error(exc))
        finally:
            self.done.emit()


class ConversionThread:
    """Owns a QThread + ConversionWorker pair and their lifetime."""

    def __init__(self, worker: ConversionWorker) -> None:
        self.worker = worker
        self.thread = QThread()
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.done.connect(self.thread.quit)

    def start(self) -> None:
        self.thread.start()

    def is_running(self) -> bool:
        return self.thread.isRunning()

    def cancel_and_wait(self, timeout_ms: int = 8000) -> bool:
        self.worker.cancel()
        return self.thread.wait(timeout_ms)


class _TaskSignals(QObject):
    finished = Signal(object, object)  # (tag, result)
    failed = Signal(object, str)  # (tag, message)


class Task(QRunnable):
    """Run ``fn`` on the global thread pool and report back with a tag.

    The tag lets receivers discard results of stale requests (for example a
    preview frame for a video that has since been replaced).
    """

    def __init__(self, tag: Any, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.tag = tag
        self.fn = fn
        self.signals = _TaskSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.fn()
        except BaseException as exc:  # noqa: BLE001
            self.signals.failed.emit(self.tag, _friendly_error(exc))
        else:
            self.signals.finished.emit(self.tag, result)


def estimate_output_size(
    ffmpeg: FFmpegInfo,
    video: VideoInfo,
    options: ConversionOptions,
    token: CancelToken,
    sample_frames: int = 12,
) -> tuple[int, int]:
    """Encode a short sample from the middle of the range and extrapolate.

    Returns (estimated total bytes, expected frame count).
    """
    sample_seconds = min(1.5, sample_frames / max(options.fps, 1))
    if options.mode is ConversionMode.WEBP and options.webp.compression_level > 4:
        # Effort 5-6 is many times slower than 4 but only shrinks files by a few
        # percent, so the sample uses 4 and applies a small correction below.
        options = replace(options, webp=replace(options.webp, compression_level=4))
        correction = 0.97
    else:
        correction = 1.0
    middle = options.start_time + options.clip_duration / 2
    half = min(sample_seconds, options.clip_duration) / 2
    sample = options.with_range(max(options.start_time, middle - half), min(options.end_time, middle + half))
    work_dir = Path(tempfile.mkdtemp(prefix="frameconvert-estimate-"))
    try:
        if options.mode is ConversionMode.WEBP:
            converter = WebPConverter(ffmpeg, video, sample, token)
            result = converter.convert(work_dir / "sample.webp")
        else:
            converter = JpegSequenceConverter(ffmpeg, video, sample, token)
            result = converter.convert(work_dir / "frames")
        full = WebPConverter if options.mode is ConversionMode.WEBP else JpegSequenceConverter
        expected = full(ffmpeg, video, options).expected_frames
        if result.frame_count == 0:
            return 0, expected
        return round(result.total_bytes / result.frame_count * expected * correction), expected
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
