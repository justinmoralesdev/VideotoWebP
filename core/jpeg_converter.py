"""MP4 -> numbered JPEG frames, encoded by FFmpeg's MJPEG encoder."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from core.converter_base import BaseConverter, ConversionResult, FrameTimeTracker
from core.ffmpeg_manager import ConversionCancelled, FFmpegError
from core.filters import build_video_filter, jpeg_yuv_filter
from core.options import jpeg_qscale
from utils.file_utils import escape_ffmpeg_pattern, replace_path, sanitize_filename_part


class JpegSequenceConverter(BaseConverter):
    encoder_name = "FFmpeg MJPEG"

    def sequence_digits(self) -> int:
        return max(4, len(str(self.expected_frames + 10)))

    def convert(self, output_dir: Path, overwrite: bool = False) -> ConversionResult:
        """Write the frames into ``output_dir`` (created; must not exist unless ``overwrite``)."""
        output_dir = Path(output_dir)
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        prefix = sanitize_filename_part(self.options.jpeg.filename_prefix) or "frame_"
        digits = self.sequence_digits()

        # Frames are written to a hidden sibling folder first, so a cancelled or
        # failed run never leaves a half-filled output folder behind.
        work_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", suffix=".partial", dir=output_dir.parent))
        try:
            pattern = escape_ffmpeg_pattern(work_dir) + "/" + f"{prefix}%0{digits}d.jpg"
            video_filter = build_video_filter(
                self.fps,
                jpeg_yuv_filter(self.video, self.width, self.height),
                self.ffmpeg.showinfo_has_checksum_option,
            )
            args = [
                *self.input_args(),
                "-vf", video_filter,
                *self.timing_args(),
                "-c:v", "mjpeg",
                "-q:v", str(jpeg_qscale(self.options.jpeg.quality)),
                "-f", "image2",
                "-start_number", "1",
                pattern,
            ]
            tracker = FrameTimeTracker()
            self.report("Extracting frames", 0, 0.0, force=True)
            process = self.run_ffmpeg(args, tracker, "Extracting frames")
            if process.cancelled or self.cancel_token.cancelled:
                raise ConversionCancelled()
            if process.process.returncode != 0:
                raise FFmpegError(process.error_message())

            files = sorted(work_dir.glob(f"{prefix}*.jpg"))
            if not files:
                raise FFmpegError("No frames were produced. The selected time range may be empty.")
            self.report("Finalizing", len(files), self.options.clip_duration, force=True)
            replace_path(work_dir, output_dir, overwrite=overwrite)
        except BaseException:
            shutil.rmtree(work_dir, ignore_errors=True)
            raise

        final_files = [output_dir / f.name for f in files]
        times = tracker.times()
        return ConversionResult(
            output_path=output_dir,
            frame_count=len(final_files),
            total_bytes=sum(f.stat().st_size for f in final_files),
            elapsed=self.elapsed(),
            width=self.width,
            height=self.height,
            fps=self.fps,
            encoder=self.encoder_name,
            frame_times=times[: len(final_files)],
            files=final_files,
        )
