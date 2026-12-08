"""Minimal RIFF parser for animated WebP files (no pixel decoding)."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class WebPInfo:
    width: int = 0
    height: int = 0
    animated: bool = False
    loop_count: int = 0
    durations_ms: list[int] = field(default_factory=list)

    @property
    def frame_count(self) -> int:
        return len(self.durations_ms) if self.animated else 1

    @property
    def total_duration_ms(self) -> int:
        return sum(self.durations_ms)


def read_webp_info(path: Path) -> WebPInfo:
    """Read canvas size, loop count and per-frame durations from ``path``."""
    info = WebPInfo()
    with Path(path).open("rb") as handle:
        header = handle.read(12)
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            raise ValueError("Not a WebP file")
        while True:
            chunk_header = handle.read(8)
            if len(chunk_header) < 8:
                break
            fourcc, size = chunk_header[:4], struct.unpack("<I", chunk_header[4:])[0]
            padded = size + (size & 1)
            if fourcc == b"VP8X":
                data = handle.read(size)
                info.animated = bool(data[0] & 0x02)
                info.width = 1 + int.from_bytes(data[4:7], "little")
                info.height = 1 + int.from_bytes(data[7:10], "little")
                handle.seek(padded - size, 1)
            elif fourcc == b"ANIM":
                data = handle.read(size)
                info.loop_count = struct.unpack("<H", data[4:6])[0]
                handle.seek(padded - size, 1)
            elif fourcc == b"ANMF":
                data = handle.read(16)
                info.durations_ms.append(int.from_bytes(data[12:15], "little"))
                handle.seek(padded - 16, 1)
            else:
                handle.seek(padded, 1)
    return info
