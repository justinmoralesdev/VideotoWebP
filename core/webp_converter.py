"""MP4 -> animated WebP.

Two encoding paths share the same frame selection, scaling and color
handling:

* **FFmpeg** (preferred): FFmpeg's own ``libwebp_anim`` encoder does
  everything in one process.
* **Pillow**: some FFmpeg builds (including current Homebrew builds) ship
  without libwebp. FFmpeg then only decodes, selects and scales frames and
  streams them as raw RGB through a pipe into Pillow's bundled libwebp
  animation encoder, one frame at a time.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from core.converter_base import BaseConverter, ConversionResult, FrameTimeTracker
from core.ffmpeg_manager import ConversionCancelled, FFmpegError, FFmpegProcess
from core.filters import build_video_filter, rgb_conversion_filter, webp_yuv_filter
from core.options import WebPBackend
from utils.file_utils import replace_path
from utils.webp_info import read_webp_info


class WebPEncoderUnavailable(FFmpegError):
    pass


def resolve_backend(requested: WebPBackend, ffmpeg_has_libwebp: bool) -> WebPBackend:
    if requested is WebPBackend.FFMPEG and not ffmpeg_has_libwebp:
        raise WebPEncoderUnavailable(
            "This FFmpeg build has no libwebp encoder. Choose “Automatic” in Settings "
            "or install an FFmpeg build with libwebp (see README)."
        )
    if requested is WebPBackend.AUTO:
        return WebPBackend.FFMPEG if ffmpeg_has_libwebp else WebPBackend.PILLOW
    return requested


class _PillowAnimEncoder:
    """Incremental wrapper around Pillow's libwebp animation encoder.

    Pillow's public ``save(append_images=...)`` needs every frame in memory
    at once; feeding the encoder directly keeps only one raw frame alive.
    """

    def __init__(self, width: int, height: int, loop_count: int, quality: int, method: int) -> None:
        try:
            from PIL import _webp
        except ImportError as exc:  # pragma: no cover - depends on the Pillow build
            raise WebPEncoderUnavailable("Pillow was built without WebP support.") from exc
        self._quality = float(quality)
        self._method = int(method)
        try:
            # kmin/kmax of 0 keeps libwebp's own key-frame defaults (same as FFmpeg).
            self._encoder = _webp.WebPAnimEncoder(
                (width, height), 0, loop_count, False, 0, 0, False, False
            )
        except TypeError as exc:
            raise WebPEncoderUnavailable(
                "This Pillow version is not supported. Run: pip install -U 'Pillow>=13'"
            ) from exc

    def add(self, image, timestamp_ms: int) -> None:
        self._encoder.add(image.getim(), timestamp_ms, False, self._quality, 100.0, self._method)

    def finish(self, end_timestamp_ms: int) -> bytes:
        self._encoder.add(None, end_timestamp_ms, False, self._quality, 100.0, 0)
        data = self._encoder.assemble("", b"", b"")
        if not data:
            raise FFmpegError("The WebP encoder returned no data.")
        return data


class WebPConverter(BaseConverter):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.backend = resolve_backend(self.options.webp_backend, self.ffmpeg.has_libwebp_anim)
        self.encoder_name = (
            "FFmpeg libwebp_anim" if self.backend is WebPBackend.FFMPEG else "FFmpeg + Pillow libwebp"
        )

    def convert(self, output_path: Path, overwrite: bool = False) -> ConversionResult:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        # Encode to a hidden temporary file next to the target, then move it into
        # place, so the destination only ever holds a complete file.
        fd, temp_name = tempfile.mkstemp(prefix=f".{output_path.stem}.", suffix=".partial.webp", dir=output_path.parent)
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            if self.backend is WebPBackend.FFMPEG:
                frame_times = self._encode_with_ffmpeg(temp_path)
            else:
                frame_times = self._encode_with_pillow(temp_path)
            self.cancel_token.raise_if_cancelled()
            info = read_webp_info(temp_path)
            if info.frame_count == 0:
                raise FFmpegError("The encoder produced an empty animation.")
            size = temp_path.stat().st_size
            replace_path(temp_path, output_path, overwrite=overwrite)
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise

        # libwebp merges consecutive identical frames into one longer frame, so
        # the file is the source of truth for frame count and timing.
        if len(frame_times) != info.frame_count:
            frame_times, elapsed_ms = [], 0
            for duration in info.durations_ms:
                frame_times.append(elapsed_ms / 1000)
                elapsed_ms += duration
        return ConversionResult(
            output_path=output_path,
            frame_count=info.frame_count,
            total_bytes=size,
            elapsed=self.elapsed(),
            width=info.width or self.width,
            height=info.height or self.height,
            fps=self.fps,
            encoder=self.encoder_name,
            frame_times=frame_times,
            files=[output_path],
        )

    # -- FFmpeg libwebp_anim ---------------------------------------------

    def _encode_with_ffmpeg(self, temp_path: Path) -> list[float]:
        settings = self.options.webp
        video_filter = build_video_filter(
            self.fps,
            webp_yuv_filter(self.video, self.width, self.height),
            self.ffmpeg.showinfo_has_checksum_option,
        )
        args = [
            *self.input_args(),
            "-vf", video_filter,
            *self.timing_args(),
            "-c:v", "libwebp_anim",
            "-lossless", "0",
            "-quality", str(settings.quality),
            "-compression_level", str(settings.compression_level),
            "-loop", str(settings.loop_count),
            "-f", "webp",
            str(temp_path),
        ]
        tracker = FrameTimeTracker()
        self.report("Encoding WebP", 0, 0.0, force=True)
        process = self.run_ffmpeg(args, tracker, "Encoding WebP")
        if process.cancelled or self.cancel_token.cancelled:
            raise ConversionCancelled()
        if process.process.returncode != 0:
            raise FFmpegError(process.error_message())
        self.report("Finalizing", tracker.count, self.options.clip_duration, force=True)
        return tracker.times()

    # -- FFmpeg decode + Pillow encode -----------------------------------

    def _encode_with_pillow(self, temp_path: Path) -> list[float]:
        from PIL import Image

        settings = self.options.webp
        encoder = _PillowAnimEncoder(
            self.width, self.height, settings.loop_count, settings.quality, settings.compression_level
        )
        video_filter = build_video_filter(
            self.fps,
            rgb_conversion_filter(self.video, self.width, self.height, "rgb24"),
            self.ffmpeg.showinfo_has_checksum_option,
        )
        args = [
            *self.input_args(),
            "-vf", video_filter,
            *self.timing_args(),
            "-f", "rawvideo",
            "-pix_fmt", "rgb24",
            "pipe:1",
        ]
        frame_bytes = self.width * self.height * 3
        tracker = FrameTimeTracker()
        process = FFmpegProcess(args, stdout_pipe=True, stderr_callback=tracker.feed)
        self.cancel_token.attach(process)
        frame_times: list[float] = []
        last_ms = -1
        try:
            self.report("Encoding WebP", 0, 0.0, force=True)
            while True:
                self.cancel_token.raise_if_cancelled()
                data = process.stdout.read(frame_bytes)
                if not data:
                    break
                if len(data) < frame_bytes:
                    break  # Truncated final frame: FFmpeg failed; reported below.
                index = len(frame_times)
                seconds = tracker.wait_for(index, timeout=5.0)
                if seconds is None:
                    seconds = index / self.fps
                timestamp_ms = max(round(seconds * 1000), last_ms + 1)
                image = Image.frombuffer("RGB", (self.width, self.height), data, "raw", "RGB", 0, 1)
                encoder.add(image, timestamp_ms)
                frame_times.append(timestamp_ms / 1000)
                last_ms = timestamp_ms
                self.report("Encoding WebP", len(frame_times), seconds)
            return_code = process.wait()
            self.cancel_token.raise_if_cancelled()
            if return_code != 0:
                raise FFmpegError(process.error_message())
            if not frame_times:
                raise FFmpegError("No frames were decoded. The selected time range may be empty.")
            self.report("Finalizing", len(frame_times), self.options.clip_duration, force=True)
            data = encoder.finish(last_ms + max(1, round(1000 / self.fps)))
            temp_path.write_bytes(data)
            return frame_times
        finally:
            self.cancel_token.attach(None)
            process.terminate()
            process.wait()  # Reaps the process and closes its pipes.
