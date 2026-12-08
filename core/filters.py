"""FFmpeg filter-graph building blocks shared by both converters.

Frame selection
---------------
The timeline is split into buckets of ``1 / fps`` seconds and the first
decoded frame inside each bucket is kept. Unlike FFmpeg's ``fps`` filter
this never duplicates a frame: if a variable-frame-rate clip has a gap, the
bucket is simply empty and the previous frame stays on screen for longer.
Kept frames are re-timed to the start of their bucket so the animation
plays on an even grid.

Color
-----
Frames are converted with the source's real YCbCr matrix and range. Lossy
WebP always stores BT.601 limited-range YUV and JPEG stores BT.601
full-range YUV, so the scale filter converts to exactly those, otherwise
HD footage (BT.709) would come out with shifted reds and greens.
"""

from __future__ import annotations

from core.video_info import VideoInfo

SCALE_FLAGS = "lanczos+accurate_rnd+full_chroma_int"
_BUCKET_EPSILON = 1e-4  # Absorbs float error when frame times sit exactly on a bucket edge.


def _rate(fps: float) -> str:
    return f"{fps:.10g}"


def frame_selection_filters(fps: float) -> list[str]:
    rate = _rate(fps)
    bucket = f"floor(max(%s,0)*{rate}+{_BUCKET_EPSILON})"
    select = (
        "select='isnan(prev_selected_t)+gt("
        + bucket % "t"
        + ","
        + bucket % "prev_selected_t"
        + ")'"
    )
    # Re-time in the source time base first; rounding to milliseconds before
    # computing the bucket would push frames on a bucket edge into the previous one.
    return [
        select,
        f"setpts='round({bucket % 'T'}/{rate}/TB)'",
        "settb=1/1000",
    ]


def _scale(video: VideoInfo, width: int, height: int, out_matrix: str | None, out_range: str | None) -> str:
    parts = [
        f"scale={width}:{height}",
        f"flags={SCALE_FLAGS}",
        f"in_color_matrix={video.source_matrix}",
        f"in_range={video.source_range}",
    ]
    if out_matrix:
        parts.append(f"out_color_matrix={out_matrix}")
    if out_range:
        parts.append(f"out_range={out_range}")
    return ":".join(parts)


def rgb_conversion_filter(video: VideoInfo, width: int, height: int, pix_fmt: str = "rgb24") -> str:
    """Scale and convert to packed RGB using the source's color matrix and range."""
    return ",".join([_scale(video, width, height, None, None), "setsar=1", f"format={pix_fmt}"])


def webp_yuv_filter(video: VideoInfo, width: int, height: int) -> str:
    """Scale and convert to the BT.601 limited-range 4:2:0 YUV that lossy WebP stores."""
    return ",".join([_scale(video, width, height, "bt601", "tv"), "setsar=1", "format=yuv420p"])


def jpeg_yuv_filter(video: VideoInfo, width: int, height: int) -> str:
    """Scale and convert to the BT.601 full-range YUV that JPEG/JFIF expects."""
    return ",".join([_scale(video, width, height, "bt601", "pc"), "setsar=1", "format=yuvj420p"])


def showinfo_filter(has_checksum_option: bool) -> str:
    """Per-frame log lines used for progress and exact frame timestamps."""
    return "showinfo=checksum=0" if has_checksum_option else "showinfo"


def build_video_filter(fps: float, conversion: str, has_checksum_option: bool) -> str:
    return ",".join([*frame_selection_filters(fps), conversion, showinfo_filter(has_checksum_option)])
