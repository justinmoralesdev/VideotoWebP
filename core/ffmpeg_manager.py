"""Locating FFmpeg/FFprobe and running them as cancellable subprocesses."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# GUI apps on macOS do not inherit the shell PATH, so common install
# locations are searched explicitly as well.
_EXTRA_SEARCH_DIRS: tuple[str, ...] = (
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/opt/local/bin",
    r"C:\ffmpeg\bin",
    r"C:\Program Files\ffmpeg\bin",
    r"C:\ProgramData\chocolatey\bin",
    os.path.expandvars(r"%USERPROFILE%\scoop\shims"),
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links"),
)

_custom_directory: Path | None = None


class FFmpegError(RuntimeError):
    """FFmpeg or FFprobe failed or could not be found."""


class ConversionCancelled(Exception):
    """Raised inside a conversion when the user cancels it."""


@dataclass(frozen=True)
class FFmpegInfo:
    ffmpeg: Path
    ffprobe: Path
    version: str
    has_libwebp_anim: bool
    has_mjpeg: bool
    showinfo_has_checksum_option: bool = False


def set_custom_directory(directory: str | Path | None) -> None:
    """Prefer binaries from ``directory`` (set from the Settings dialog)."""
    global _custom_directory
    _custom_directory = Path(directory) if directory else None
    detect_ffmpeg.cache_clear()


def _executable_name(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def find_executable(name: str) -> Path | None:
    exe = _executable_name(name)
    candidates: list[Path] = []
    if _custom_directory:
        candidates.append(_custom_directory / exe)
    env_dir = os.environ.get("FRAMECONVERT_FFMPEG_DIR")
    if env_dir:
        candidates.append(Path(env_dir) / exe)
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which(exe)
    if found:
        return Path(found)
    for directory in _EXTRA_SEARCH_DIRS:
        candidate = Path(directory) / exe
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _subprocess_flags() -> dict:
    """Keep FFmpeg from flashing a console window on Windows."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def run_quick(args: Sequence[str | Path], timeout: float = 30.0) -> subprocess.CompletedProcess:
    """Run a short-lived command and capture its output as bytes."""
    return subprocess.run(
        [str(a) for a in args],
        capture_output=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        **_subprocess_flags(),
    )


@lru_cache(maxsize=1)
def detect_ffmpeg() -> FFmpegInfo:
    """Find FFmpeg and FFprobe and report which encoders are available."""
    ffmpeg = find_executable("ffmpeg")
    ffprobe = find_executable("ffprobe")
    missing = [name for name, path in (("FFmpeg", ffmpeg), ("FFprobe", ffprobe)) if path is None]
    if missing:
        raise FFmpegError(
            f"{' and '.join(missing)} could not be found. Install FFmpeg (see README) "
            "or point FrameConvert to its folder in Settings."
        )
    assert ffmpeg is not None and ffprobe is not None
    try:
        version_out = run_quick([ffmpeg, "-hide_banner", "-version"], timeout=15).stdout.decode(
            "utf-8", "replace"
        )
        encoders_out = run_quick([ffmpeg, "-hide_banner", "-encoders"], timeout=15).stdout.decode(
            "utf-8", "replace"
        )
        showinfo_out = run_quick([ffmpeg, "-hide_banner", "-h", "filter=showinfo"], timeout=15).stdout
        run_quick([ffprobe, "-hide_banner", "-version"], timeout=15).check_returncode()
    except (OSError, subprocess.SubprocessError) as exc:
        raise FFmpegError(f"FFmpeg was found at {ffmpeg} but could not be run: {exc}") from exc

    match = re.search(r"ffmpeg version (\S+)", version_out)
    encoders = {line.split()[1] for line in encoders_out.splitlines() if len(line.split()) > 1}
    return FFmpegInfo(
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        version=match.group(1) if match else "unknown",
        has_libwebp_anim="libwebp_anim" in encoders,
        has_mjpeg="mjpeg" in encoders,
        showinfo_has_checksum_option=b"checksum" in showinfo_out,
    )


class FFmpegProcess:
    """A running FFmpeg command that can be cancelled from another thread.

    stderr is drained on a background thread so the pipe never fills up;
    the last lines are kept for error reporting and every line can be
    forwarded to ``stderr_callback``.
    """

    def __init__(
        self,
        args: Sequence[str | Path],
        *,
        stdout_pipe: bool = True,
        stderr_callback: Callable[[str], None] | None = None,
    ) -> None:
        self._stderr_callback = stderr_callback
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._cancelled = threading.Event()
        self.args = [str(a) for a in args]
        self.process = subprocess.Popen(
            self.args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if stdout_pipe else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            **_subprocess_flags(),
        )
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()

    def _drain_stderr(self) -> None:
        assert self.process.stderr is not None
        for raw in iter(self.process.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            self._stderr_tail.append(line)
            if self._stderr_callback:
                self._stderr_callback(line)

    @property
    def stdout(self):
        return self.process.stdout

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def cancel(self) -> None:
        self._cancelled.set()
        self.terminate()

    def terminate(self) -> None:
        if self.process.poll() is not None:
            return
        try:
            self.process.terminate()
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=3)
        except OSError:
            pass

    def wait(self) -> int:
        code = self.process.wait()
        self._stderr_thread.join(timeout=2)
        for stream in (self.process.stdout, self.process.stderr):
            if stream and not stream.closed:
                stream.close()
        return code

    def error_message(self) -> str:
        """Most relevant stderr lines, for display when FFmpeg fails."""
        lines = [line for line in self._stderr_tail if not line.startswith("[Parsed_showinfo")]
        errors = [
            line
            for line in lines
            if re.search(r"error|invalid|unable|cannot|could not|failed|not found", line, re.I)
        ]
        return "\n".join((errors or lines)[-6:]) or "FFmpeg exited unexpectedly."
