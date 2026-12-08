"""Shared plumbing for the WebP and JPEG converters."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from core.ffmpeg_manager import ConversionCancelled, FFmpegInfo, FFmpegProcess
from core.options import ConversionOptions, effective_fps, estimate_frame_count
from core.video_info import VideoInfo

_SHOWINFO_RE = re.compile(r"\bn:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:\s*(-?[\d.]+)")
_VERSION_RE = re.compile(r"^n?(\d+)\.(\d+)")


@dataclass
class ConversionProgress:
    status: str
    frames_done: int = 0
    frames_expected: int = 0
    media_time: float = 0.0  # Seconds of the clip processed so far
    clip_duration: float = 0.0
    elapsed: float = 0.0

    @property
    def fraction(self) -> float:
        by_time = self.media_time / self.clip_duration if self.clip_duration > 0 else 0.0
        by_frames = self.frames_done / self.frames_expected if self.frames_expected else 0.0
        return min(1.0, max(by_time, by_frames))

    @property
    def speed(self) -> float | None:
        """Processing speed relative to real-time playback (e.g. 3.2x)."""
        if self.elapsed < 0.25 or self.media_time <= 0:
            return None
        return self.media_time / self.elapsed


@dataclass
class ConversionResult:
    output_path: Path  # The .webp file or the JPEG folder
    frame_count: int
    total_bytes: int
    elapsed: float
    width: int
    height: int
    fps: float
    encoder: str
    frame_times: list[float] = field(default_factory=list)  # Seconds from clip start
    files: list[Path] = field(default_factory=list)


ProgressCallback = Callable[[ConversionProgress], None]


class CancelToken:
    """Thread-safe cancel flag that also stops the active FFmpeg process."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._process: FFmpegProcess | None = None

    def attach(self, process: FFmpegProcess | None) -> None:
        with self._lock:
            self._process = process
            if process and self._event.is_set():
                process.cancel()

    def cancel(self) -> None:
        with self._lock:
            self._event.set()
            if self._process:
                self._process.cancel()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise ConversionCancelled()


class FrameTimeTracker:
    """Collects per-frame timestamps from FFmpeg's ``showinfo`` log lines."""

    def __init__(self) -> None:
        self._times: list[float] = []
        self._condition = threading.Condition()

    def feed(self, line: str) -> None:
        if "showinfo" not in line:
            return
        match = _SHOWINFO_RE.search(line)
        if match:
            with self._condition:
                self._times.append(max(0.0, float(match.group(3))))
                self._condition.notify_all()

    @property
    def count(self) -> int:
        with self._condition:
            return len(self._times)

    @property
    def last_time(self) -> float:
        with self._condition:
            return self._times[-1] if self._times else 0.0

    def times(self) -> list[float]:
        with self._condition:
            return list(self._times)

    def wait_for(self, index: int, timeout: float) -> float | None:
        """Timestamp of frame ``index``, waiting up to ``timeout`` seconds for it."""
        with self._condition:
            self._condition.wait_for(lambda: len(self._times) > index, timeout=timeout)
            return self._times[index] if len(self._times) > index else None


class BaseConverter:
    """Builds the common part of the FFmpeg command and reports progress."""

    encoder_name = "FFmpeg"

    def __init__(
        self,
        ffmpeg: FFmpegInfo,
        video: VideoInfo,
        options: ConversionOptions,
        cancel_token: CancelToken | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> None:
        self.ffmpeg = ffmpeg
        self.video = video
        self.options = options
        self.cancel_token = cancel_token or CancelToken()
        self._progress_callback = progress_callback
        self.fps = effective_fps(options.fps, video.fps_ceiling)
        self.width, self.height = options.resize.resolve(video.width, video.height)
        self.expected_frames = estimate_frame_count(options.clip_duration, self.fps, video.fps)
        self._started = time.monotonic()
        self._last_report = 0.0

    # -- command helpers -------------------------------------------------

    def input_args(self) -> list[str]:
        args = [str(self.ffmpeg.ffmpeg), "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info", "-y"]
        if self.options.start_time > 0:
            args += ["-ss", f"{self.options.start_time:.6f}"]
        # When the range ends at the end of the video, read to the true end of the
        # stream: container durations of variable-frame-rate files can be short.
        if self.options.end_time < self.video.duration - 0.001:
            args += ["-t", f"{self.options.clip_duration:.6f}"]
        args += ["-i", str(self.video.path)]
        # Video only: audio, subtitles, data streams and metadata are dropped.
        args += ["-map", "0:v:0", "-an", "-sn", "-dn", "-map_metadata", "-1"]
        return args

    def timing_args(self) -> list[str]:
        """Keep the selected frames' timestamps as-is (no CFR padding)."""
        match = _VERSION_RE.match(self.ffmpeg.version)
        if match and int(match.group(1)) < 5:
            return ["-vsync", "passthrough"]
        return ["-fps_mode", "passthrough"]

    # -- progress ---------------------------------------------------------

    def report(self, status: str, frames_done: int, media_time: float, force: bool = False) -> None:
        now = time.monotonic()
        if not self._progress_callback or (not force and now - self._last_report < 0.1):
            return
        self._last_report = now
        self._progress_callback(
            ConversionProgress(
                status=status,
                frames_done=frames_done,
                frames_expected=max(self.expected_frames, frames_done),
                media_time=media_time,
                clip_duration=self.options.clip_duration,
                elapsed=now - self._started,
            )
        )

    def elapsed(self) -> float:
        return time.monotonic() - self._started

    def run_ffmpeg(self, args: list[str], tracker: FrameTimeTracker, status: str) -> FFmpegProcess:
        """Start FFmpeg with stdout discarded and report progress until it exits."""
        process = FFmpegProcess(args, stdout_pipe=False, stderr_callback=tracker.feed)
        self.cancel_token.attach(process)
        try:
            while process.process.poll() is None:
                if self.cancel_token.cancelled:
                    process.cancel()
                    break
                tracker.wait_for(tracker.count, timeout=0.1)
                self.report(status, tracker.count, tracker.last_time)
            process.wait()
        finally:
            self.cancel_token.attach(None)
        return process
