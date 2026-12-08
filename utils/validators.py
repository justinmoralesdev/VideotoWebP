"""Input validation for files, times and numeric settings."""

from __future__ import annotations

import re
from pathlib import Path

SUPPORTED_EXTENSIONS = {".mp4", ".m4v", ".mov"}
_TIME_RE = re.compile(r"^\s*(?:(\d+):)?(?:(\d+):)?(\d+(?:[.,]\d*)?)\s*$")


class ValidationError(ValueError):
    pass


def validate_video_path(path: str | Path) -> Path:
    """Basic checks before FFprobe looks at the file."""
    candidate = Path(path).expanduser()
    if not candidate.exists():
        raise ValidationError(f"File not found:\n{candidate}")
    if not candidate.is_file():
        raise ValidationError("Please choose a video file, not a folder.")
    if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValidationError(
            f"“{candidate.name}” is not an MP4 video. Supported types: "
            + ", ".join(sorted(SUPPORTED_EXTENSIONS))
        )
    try:
        size = candidate.stat().st_size
        with candidate.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        raise ValidationError(f"The file can't be read: {exc.strerror or exc}") from exc
    if size == 0:
        raise ValidationError("The file is empty.")
    return candidate.resolve()


def parse_time(text: str) -> float:
    """Parse ``SS``, ``SS.mmm``, ``MM:SS(.mmm)`` or ``HH:MM:SS(.mmm)`` into seconds."""
    match = _TIME_RE.match(text or "")
    if not match:
        raise ValidationError(f"“{text}” is not a valid time. Use mm:ss.mmm or seconds.")
    first, second, secs = match.groups()
    seconds = float(secs.replace(",", "."))
    if second is not None:  # HH:MM:SS
        hours, minutes = int(first), int(second)
    elif first is not None:  # MM:SS
        hours, minutes = 0, int(first)
    else:
        hours, minutes = 0, 0
    if (first is not None or second is not None) and seconds >= 60:
        raise ValidationError("Seconds must be below 60 when minutes are given.")
    return hours * 3600 + minutes * 60 + seconds


def validate_time_range(start: float, end: float, duration: float) -> tuple[float, float]:
    if start < 0:
        raise ValidationError("Start time can't be negative.")
    if start >= duration:
        raise ValidationError("Start time is beyond the end of the video.")
    end = min(end, duration)
    if end - start < 0.01:
        raise ValidationError("End time must be after the start time.")
    return start, end


def clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))
