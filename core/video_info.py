"""Reading video metadata with FFprobe and grabbing single frames for previews."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from core.ffmpeg_manager import FFmpegError, detect_ffmpeg, run_quick

HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
_KNOWN_MATRICES = {
    "bt709": "bt709",
    "smpte170m": "bt601",
    "bt470bg": "bt601",
    "fcc": "fcc",
    "smpte240m": "smpte240m",
    "bt2020nc": "bt2020",
    "bt2020c": "bt2020",
}


class VideoInfoError(RuntimeError):
    """The file is not a readable video."""


def _parse_rate(value: str | None) -> float | None:
    if not value or value in ("0/0", "0"):
        return None
    try:
        rate = Fraction(value)
    except (ValueError, ZeroDivisionError):
        return None
    return float(rate) if rate > 0 else None


@dataclass(frozen=True)
class VideoInfo:
    path: Path
    file_size: int
    duration: float
    coded_width: int
    coded_height: int
    width: int  # Display width: rotation and pixel aspect ratio applied.
    height: int
    rotation: int
    codec: str
    pixel_format: str
    avg_fps: float | None
    max_fps: float | None  # r_frame_rate: the highest rate timestamps imply
    frame_count: int | None
    has_audio: bool
    color_space: str | None
    color_range: str | None
    color_transfer: str | None

    @property
    def is_variable_frame_rate(self) -> bool:
        if not self.avg_fps or not self.max_fps:
            return False
        return abs(self.avg_fps - self.max_fps) / self.max_fps > 0.02

    @property
    def fps(self) -> float | None:
        """Best single-number frame rate for display."""
        return self.avg_fps or self.max_fps

    @property
    def fps_ceiling(self) -> float | None:
        """Rate above which sampling would only repeat frames.

        Constant-rate clips use their own rate. Variable-rate clips get no
        ceiling: the frame selector never emits a frame twice, and capping at
        the average rate would throw away detail in fast-moving sections.
        """
        return None if self.is_variable_frame_rate else self.fps

    @property
    def is_hdr(self) -> bool:
        return (self.color_transfer or "") in HDR_TRANSFERS

    @property
    def source_matrix(self) -> str:
        """YCbCr matrix name understood by FFmpeg's scale filter."""
        matrix = _KNOWN_MATRICES.get(self.color_space or "")
        if matrix:
            return matrix
        # Untagged files: HD and larger material is almost always BT.709.
        return "bt709" if self.coded_width >= 1280 or self.coded_height >= 720 else "bt601"

    @property
    def source_range(self) -> str:
        if self.color_range == "pc" or self.pixel_format.startswith("yuvj"):
            return "pc"
        return "tv"


def probe_video(path: str | Path) -> VideoInfo:
    """Inspect ``path`` with FFprobe. Raises VideoInfoError for unusable files."""
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise VideoInfoError(f"File not found: {path}")
    info = detect_ffmpeg()
    try:
        result = run_quick(
            [
                info.ffprobe,
                "-v", "error",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                path,
            ],
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise VideoInfoError("FFprobe took too long to read this file.") from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        reason = detail[-1] if detail else "unknown error"
        raise VideoInfoError(f"This file could not be read as a video ({reason}).")
    try:
        data = json.loads(result.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as exc:
        raise VideoInfoError("FFprobe returned unreadable metadata.") from exc

    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if video is None:
        raise VideoInfoError("This file does not contain a video stream.")

    coded_w = int(video.get("width") or 0)
    coded_h = int(video.get("height") or 0)
    if coded_w <= 0 or coded_h <= 0:
        raise VideoInfoError("The video stream has no valid resolution; the file may be corrupted.")

    fmt = data.get("format", {})
    duration = _first_float(video.get("duration"), fmt.get("duration"))
    if not duration or duration <= 0:
        raise VideoInfoError("The video duration could not be determined; the file may be corrupted.")

    rotation = _rotation(video)
    sar = _sar(video)
    display_w = max(1, round(coded_w * sar))
    display_h = coded_h
    if rotation % 180 == 90:
        display_w, display_h = display_h, display_w

    frame_count = video.get("nb_frames")
    return VideoInfo(
        path=path,
        file_size=int(fmt.get("size") or path.stat().st_size),
        duration=duration,
        coded_width=coded_w,
        coded_height=coded_h,
        width=display_w,
        height=display_h,
        rotation=rotation,
        codec=str(video.get("codec_name") or "unknown"),
        pixel_format=str(video.get("pix_fmt") or "unknown"),
        avg_fps=_parse_rate(video.get("avg_frame_rate")),
        max_fps=_parse_rate(video.get("r_frame_rate")),
        frame_count=int(frame_count) if str(frame_count or "").isdigit() else None,
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
        color_space=video.get("color_space"),
        color_range=video.get("color_range"),
        color_transfer=video.get("color_transfer"),
    )


def _first_float(*values: object) -> float | None:
    for value in values:
        try:
            number = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if number > 0:
            return number
    return None


def _sar(stream: dict) -> Fraction:
    raw = str(stream.get("sample_aspect_ratio") or "1:1")
    try:
        num, den = (int(part) for part in raw.split(":"))
        if num > 0 and den > 0:
            return Fraction(num, den)
    except ValueError:
        pass
    return Fraction(1)


def _rotation(stream: dict) -> int:
    """Clockwise display rotation in degrees (0, 90, 180 or 270)."""
    for side in stream.get("side_data_list", []) or []:
        if "rotation" in side:
            try:
                return int(round(-float(side["rotation"]))) % 360
            except (TypeError, ValueError):
                pass
    rotate = (stream.get("tags") or {}).get("rotate")
    try:
        return int(rotate) % 360 if rotate is not None else 0
    except ValueError:
        return 0


def extract_frame_png(video: VideoInfo, timestamp: float, max_width: int | None = None) -> bytes:
    """Decode the frame shown at ``timestamp`` and return it as PNG bytes.

    Used for the source thumbnail and the before/after comparison. Colors are
    converted with the source's own matrix and range so the preview matches
    what the converters produce.
    """
    from core.filters import rgb_conversion_filter  # local import avoids a cycle

    ffmpeg_info = detect_ffmpeg()
    timestamp = min(max(0.0, timestamp), max(0.0, video.duration - 0.001))
    width, height = video.width, video.height
    if max_width and width > max_width:
        height = max(1, round(height * max_width / width))
        width = max_width
    result = run_quick(
        [
            ffmpeg_info.ffmpeg,
            "-hide_banner", "-v", "error", "-nostdin",
            "-ss", f"{timestamp:.6f}",
            "-i", video.path,
            "-map", "0:v:0",
            "-frames:v", "1",
            "-vf", rgb_conversion_filter(video, width, height, "rgb24"),
            "-f", "image2pipe", "-c:v", "png",
            "pipe:1",
        ],
        timeout=60,
    )
    if result.returncode != 0 or not result.stdout:
        # Seeking to the very end of some files yields no frame; retry slightly earlier.
        if timestamp > 0.5 and result.returncode == 0:
            return extract_frame_png(video, timestamp - 0.5, max_width)
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise FFmpegError(message[-1] if message else "Could not decode a frame from this video.")
    return result.stdout
