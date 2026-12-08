"""Filesystem helpers: naming, collision handling, safe replacement, formatting."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*%\x00-\x1f]')


def sanitize_filename_part(text: str) -> str:
    """Strip characters that are invalid in filenames on Windows or macOS."""
    cleaned = _INVALID_CHARS.sub("", text).strip().rstrip(".")
    return cleaned[:80]


def escape_ffmpeg_pattern(path: Path) -> str:
    """Escape ``%`` so FFmpeg's image2 muxer treats it literally."""
    return str(path).replace("%", "%%")


def default_webp_path(video_path: Path, output_dir: Path) -> Path:
    return output_dir / f"{video_path.stem}.webp"


def default_jpeg_dir(video_path: Path, output_dir: Path) -> Path:
    return output_dir / f"{video_path.stem}_frames"


def next_available_path(path: Path) -> Path:
    """``name (2).webp``-style alternative that does not exist yet."""
    if not path.exists():
        return path
    stem, suffix = (path.stem, path.suffix) if path.suffix and not path.is_dir() else (path.name, "")
    for index in range(2, 10_000):
        candidate = path.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not find a free name next to {path}")


def move_to_trash(path: Path) -> bool:
    """Move ``path`` to the system trash. Returns False if that is unsupported."""
    try:
        from PySide6.QtCore import QFile

        return bool(QFile.moveToTrash(str(path)))
    except Exception:
        return False


def replace_path(source: Path, destination: Path, overwrite: bool) -> None:
    """Move ``source`` to ``destination``.

    An existing destination is only replaced when ``overwrite`` is True (the
    user confirmed it). It is moved to the trash rather than deleted, so a
    mistaken confirmation can be undone.
    """
    if destination.exists():
        if not overwrite:
            raise FileExistsError(f"{destination} already exists.")
        if not move_to_trash(destination):
            if destination.is_dir():
                shutil.rmtree(destination)
            else:
                destination.unlink()
    os.replace(source, destination)


def format_bytes(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def format_duration(seconds: float, precise: bool = True) -> str:
    """``1:02.350`` / ``1:02:03.500`` (precise) or ``1:02`` style."""
    seconds = max(0.0, seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    sec_text = f"{secs:06.3f}" if precise else f"{int(secs):02d}"
    if hours >= 1:
        return f"{int(hours)}:{int(minutes):02d}:{sec_text}"
    return f"{int(minutes)}:{sec_text}"


def format_elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m {secs:02d}s"


def default_output_dir() -> Path:
    pictures = Path.home() / "Pictures"
    base = pictures if pictures.is_dir() else Path.home()
    return base / "FrameConvert"


def is_writable_dir(path: Path) -> bool:
    """True if files can be created in ``path`` (creating it if needed)."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK)


def open_in_file_manager(path: Path) -> None:
    """Reveal a file or open a folder in Finder / Explorer."""
    import subprocess

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    if path.is_file():
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(path)])
            return
        path = path.parent
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
