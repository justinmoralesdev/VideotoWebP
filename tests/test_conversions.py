"""End-to-end tests: generate real MP4 files with FFmpeg and convert them.

Run from the project root:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

from core.converter_base import CancelToken  # noqa: E402
from core.ffmpeg_manager import ConversionCancelled, detect_ffmpeg, run_quick  # noqa: E402
from core.jpeg_converter import JpegSequenceConverter  # noqa: E402
from core.options import (  # noqa: E402
    ConversionMode,
    ConversionOptions,
    JpegSettings,
    ResizeOption,
    WebPBackend,
    WebPSettings,
)
from core.video_info import VideoInfoError, extract_frame_png, probe_video  # noqa: E402
from core.webp_converter import WebPConverter  # noqa: E402
from utils.webp_info import read_webp_info  # noqa: E402


def _make_video(path: Path, *input_args: str, output_args: tuple[str, ...] = ()) -> Path:
    ffmpeg = detect_ffmpeg().ffmpeg
    args = [ffmpeg, "-hide_banner", "-v", "error", "-y", *input_args,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", *output_args, path]
    result = run_quick(args, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode())
    return path


class ConversionTests(unittest.TestCase):
    tmp: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="frameconvert test "))
        src = cls.tmp / "source 100% files"
        src.mkdir()
        cls.h264 = _make_video(
            src / "clip 1080p30.mp4",
            "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            output_args=("-colorspace", "bt709", "-c:a", "aac", "-shortest"),
        )
        cls.low_fps = _make_video(
            src / "low 12fps.mp4", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=12:duration=3"
        )
        cls.vfr = _make_video(
            src / "vfr.mp4",
            "-f", "lavfi", "-i", "testsrc2=size=854x480:rate=60:duration=4",
            output_args=("-vf", "select='lt(t,2)+eq(mod(n,12),0)'", "-fps_mode", "vfr"),
        )
        # Solid colour clip for checking that colours survive conversion.
        cls.color = _make_video(
            src / "color.mp4",
            "-f", "lavfi", "-i", "color=c=0xC83232:size=1280x720:rate=30:duration=1",
            output_args=(
                "-vf", "scale=out_color_matrix=bt709:out_range=tv",
                "-colorspace", "bt709", "-color_range", "tv",
            ),
        )
        cls.out = cls.tmp / "output folder"
        cls.out.mkdir()

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def options(self, mode: ConversionMode, video, **kwargs) -> ConversionOptions:
        params = dict(mode=mode, fps=10, start_time=0.0, end_time=video.duration)
        params.update(kwargs)
        return ConversionOptions(**params)

    def assertColorPreserved(self, image: Image.Image, video) -> None:
        """Compare the centre pixel with a direct RGB decode of the source and the nominal colour.

        8-bit limited-range YUV cannot hold 0xC83232 exactly, so the source
        decode itself is a few levels off; the output must match that decode.
        """
        with Image.open(io.BytesIO(extract_frame_png(video, 0.5))) as reference:
            ref = reference.convert("RGB").getpixel((640, 360))
        actual = image.convert("RGB").getpixel((640, 360))
        for got, want, nominal in zip(actual, ref, (0xC8, 0x32, 0x32)):
            self.assertLessEqual(abs(got - want), 3, (actual, ref))
            self.assertLessEqual(abs(got - nominal), 6, actual)

    # -- probing ----------------------------------------------------------

    def test_probe(self) -> None:
        info = probe_video(self.h264)
        self.assertEqual((info.width, info.height), (1920, 1080))
        self.assertAlmostEqual(info.fps or 0, 30, places=2)
        self.assertTrue(info.has_audio)
        self.assertFalse(probe_video(self.low_fps).has_audio)
        self.assertTrue(probe_video(self.vfr).is_variable_frame_rate)
        self.assertEqual(info.source_matrix, "bt709")

    def test_corrupt_files_are_rejected(self) -> None:
        fake = self.tmp / "fake.mp4"
        fake.write_text("not a video")
        with self.assertRaises(VideoInfoError):
            probe_video(fake)

    def test_preview_frame(self) -> None:
        png = extract_frame_png(probe_video(self.h264), 1.0, max_width=320)
        self.assertTrue(png.startswith(b"\x89PNG"))

    # -- JPEG -------------------------------------------------------------

    def test_jpeg_sequence(self) -> None:
        video = probe_video(self.h264)
        options = self.options(
            ConversionMode.JPEG, video, fps=10, start_time=1.0, end_time=3.0,
            resize=ResizeOption(720), jpeg=JpegSettings(quality=90),
        )
        target = self.out / "clip_frames"
        result = JpegSequenceConverter(detect_ffmpeg(), video, options).convert(target)
        self.assertEqual(result.frame_count, 20)
        names = sorted(p.name for p in target.iterdir())
        self.assertEqual(names[0], "frame_0001.jpg")
        self.assertEqual(names[-1], "frame_0020.jpg")
        with Image.open(target / "frame_0001.jpg") as image:
            self.assertEqual(image.size, (720, 405))
            self.assertEqual(image.format, "JPEG")
        # No temporary folders left behind.
        self.assertFalse([p for p in self.out.iterdir() if p.name.endswith(".partial")])

    def test_jpeg_never_exceeds_source_rate(self) -> None:
        video = probe_video(self.low_fps)
        options = self.options(ConversionMode.JPEG, video, fps=30)
        result = JpegSequenceConverter(detect_ffmpeg(), video, options).convert(self.out / "low_frames")
        self.assertEqual(result.frame_count, 36)  # 3 s x 12 fps, no duplicates

    def test_jpeg_colors(self) -> None:
        video = probe_video(self.color)
        options = self.options(ConversionMode.JPEG, video, fps=1, jpeg=JpegSettings(quality=95))
        result = JpegSequenceConverter(detect_ffmpeg(), video, options).convert(self.out / "color_frames")
        with Image.open(result.files[0]) as image:
            self.assertColorPreserved(image, video)

    # -- WebP -------------------------------------------------------------

    def _webp_backends(self) -> list[WebPBackend]:
        backends = [WebPBackend.PILLOW]
        if detect_ffmpeg().has_libwebp_anim:
            backends.append(WebPBackend.FFMPEG)
        return backends

    def test_webp_animation(self) -> None:
        video = probe_video(self.h264)
        for backend in self._webp_backends():
            with self.subTest(backend=backend):
                options = self.options(
                    ConversionMode.WEBP, video, fps=15, start_time=0.5, end_time=2.5,
                    resize=ResizeOption(480), webp=WebPSettings(80, 6, 0), webp_backend=backend,
                )
                target = self.out / f"clip_{backend.value}.webp"
                result = WebPConverter(detect_ffmpeg(), video, options).convert(target)
                info = read_webp_info(target)
                self.assertTrue(info.animated)
                self.assertEqual((info.width, info.height), (480, 270))
                self.assertEqual(info.loop_count, 0)
                self.assertEqual(info.frame_count, 30)
                self.assertEqual(result.frame_count, 30)
                self.assertTrue(all(60 <= d <= 75 for d in info.durations_ms[:-1]), info.durations_ms)
                with Image.open(target) as image:
                    self.assertEqual(image.n_frames, 30)

    def test_webp_loop_and_vfr(self) -> None:
        video = probe_video(self.vfr)
        for backend in self._webp_backends():
            with self.subTest(backend=backend):
                options = self.options(
                    ConversionMode.WEBP, video, fps=30, webp=WebPSettings(70, 4, 1), webp_backend=backend
                )
                target = self.out / f"vfr_{backend.value}.webp"
                result = WebPConverter(detect_ffmpeg(), video, options).convert(target)
                info = read_webp_info(target)
                self.assertEqual(info.loop_count, 1)
                # 2 s at 30 fps from the 60 fps part + 10 frames from the 5 fps part.
                self.assertEqual(result.frame_count, 70)
                # Total duration stays close to the real 4 s.
                self.assertAlmostEqual(info.total_duration_ms / 1000, 4.0, delta=0.25)

    def test_webp_colors(self) -> None:
        video = probe_video(self.color)
        for backend in self._webp_backends():
            with self.subTest(backend=backend):
                options = self.options(
                    ConversionMode.WEBP, video, fps=5, webp=WebPSettings(95, 4, 0), webp_backend=backend
                )
                target = self.out / f"color_{backend.value}.webp"
                WebPConverter(detect_ffmpeg(), video, options).convert(target)
                with Image.open(target) as image:
                    self.assertColorPreserved(image, video)

    def test_cancel_cleans_up(self) -> None:
        video = probe_video(self.h264)
        token = CancelToken()
        options = self.options(ConversionMode.WEBP, video, fps=30, webp_backend=WebPBackend.AUTO)
        converter = WebPConverter(
            detect_ffmpeg(), video, options, token,
            progress_callback=lambda p: token.cancel() if p.frames_done >= 3 else None,
        )
        target = self.out / "cancelled.webp"
        with self.assertRaises(ConversionCancelled):
            converter.convert(target)
        self.assertFalse(target.exists())
        self.assertFalse([p for p in self.out.iterdir() if ".partial" in p.name])

    def test_existing_output_is_not_overwritten(self) -> None:
        video = probe_video(self.low_fps)
        target = self.out / "exists.webp"
        target.write_bytes(b"keep me")
        options = self.options(ConversionMode.WEBP, video, fps=5)
        with self.assertRaises(FileExistsError):
            WebPConverter(detect_ffmpeg(), video, options).convert(target, overwrite=False)
        self.assertEqual(target.read_bytes(), b"keep me")


if __name__ == "__main__":
    unittest.main()
