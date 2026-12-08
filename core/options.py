"""Conversion settings shared by the UI, the workers and the converters."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path

MAX_FPS = 30
MIN_FPS = 1
WIDTH_PRESETS: tuple[int, ...] = (480, 720, 800, 1080)
MAX_OUTPUT_DIMENSION = 16383  # Hard limit of the WebP format; also sane for JPEG.


class ConversionMode(Enum):
    WEBP = "webp"
    JPEG = "jpeg"


class WebPBackend(Enum):
    """Which libwebp front-end encodes animated WebP files."""

    AUTO = "auto"
    FFMPEG = "ffmpeg"  # FFmpeg's libwebp_anim encoder
    PILLOW = "pillow"  # FFmpeg decodes, Pillow's bundled libwebp encodes


@dataclass(frozen=True)
class ResizeOption:
    """Requested output width. ``None`` keeps the source width."""

    width: int | None = None
    allow_upscale: bool = False  # Presets never upscale; custom widths may.

    def resolve(self, source_width: int, source_height: int) -> tuple[int, int]:
        """Return the (width, height) the output will have, preserving aspect ratio."""
        if self.width is None or (self.width >= source_width and not self.allow_upscale):
            width = source_width
        else:
            width = self.width
        width = max(1, min(width, MAX_OUTPUT_DIMENSION))
        height = max(1, round(width * source_height / source_width))
        if height > MAX_OUTPUT_DIMENSION:
            height = MAX_OUTPUT_DIMENSION
            width = max(1, round(height * source_width / source_height))
        return width, height


@dataclass(frozen=True)
class WebPSettings:
    quality: int = 80  # 0-100, lossy quality
    compression_level: int = 6  # 0-6, libwebp "method" (higher = slower, smaller)
    loop_count: int = 0  # 0 = infinite, N = play N times


@dataclass(frozen=True)
class JpegSettings:
    quality: int = 90  # 1-100
    filename_prefix: str = "frame_"


@dataclass(frozen=True)
class ConversionOptions:
    mode: ConversionMode
    fps: float
    start_time: float
    end_time: float
    resize: ResizeOption = field(default_factory=ResizeOption)
    webp: WebPSettings = field(default_factory=WebPSettings)
    jpeg: JpegSettings = field(default_factory=JpegSettings)
    webp_backend: WebPBackend = WebPBackend.AUTO

    @property
    def clip_duration(self) -> float:
        return max(0.0, self.end_time - self.start_time)

    def with_range(self, start_time: float, end_time: float) -> ConversionOptions:
        return replace(self, start_time=start_time, end_time=end_time)


def effective_fps(requested_fps: float, source_fps: float | None) -> float:
    """Clamp the requested rate to 1-30 FPS and never exceed the source rate.

    Sampling a 12 FPS clip at 24 FPS would only repeat frames, so the source
    rate becomes the ceiling when it is lower than the request.
    """
    fps = min(max(float(requested_fps), MIN_FPS), MAX_FPS)
    if source_fps and source_fps > 0:
        fps = min(fps, source_fps)
    return fps


def estimate_frame_count(clip_duration: float, fps: float, source_fps: float | None) -> int:
    """Expected number of output frames for a clip of ``clip_duration`` seconds."""
    if clip_duration <= 0 or fps <= 0:
        return 0
    frames = math.ceil(clip_duration * fps - 1e-6)
    if source_fps and source_fps > 0:
        frames = min(frames, math.ceil(clip_duration * source_fps - 1e-6))
    return max(1, frames)


def jpeg_qscale(quality: int) -> int:
    """Map a 1-100 JPEG quality to FFmpeg's MJPEG qscale (31 = worst, 2 = best)."""
    quality = min(max(int(quality), 1), 100)
    return round(31 - (quality - 1) * 29 / 99)
