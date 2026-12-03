"""WebP(RIFF) 읽기·다시 쓰기.

WebP 는 `RIFF <크기> WEBP` 뒤에 네 글자 칸들이 이어지고, EXIF/XMP 는 `EXIF`·`XMP `
칸으로 들어간다. `VP8X` 칸의 깃발 바이트가 'EXIF/XMP 가 있다'를 표시하므로, 칸만
지우고 깃발을 그대로 두면 읽는 쪽이 없는 칸을 찾다 깨진다. 그래서 지우기는
칸 삭제 + 깃발 끄기 + RIFF 크기 다시 쓰기를 함께 한다.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

VP8X_EXIF = 0x08
VP8X_XMP = 0x04
METADATA_CHUNKS = {"EXIF", "XMP ", "ICCP"}


class WebpError(ValueError):
    pass


@dataclass
class Chunk:
    fourcc: str
    data: bytes
    offset: int = 0

    def size(self) -> int:
        return len(self.data) + 8 + (len(self.data) % 2)


@dataclass
class WebpFile:
    chunks: list[Chunk] = field(default_factory=list)
    width: int = 0
    height: int = 0

    def of(self, fourcc: str) -> list[Chunk]:
        return [c for c in self.chunks if c.fourcc == fourcc]

    def inventory(self) -> list[tuple[str, int]]:
        tally: dict[str, int] = {}
        for c in self.chunks:
            tally[c.fourcc] = tally.get(c.fourcc, 0) + c.size()
        return sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))

    def flags(self) -> int:
        vp8x = self.of("VP8X")
        if not vp8x or len(vp8x[0].data) < 1:
            return 0
        return vp8x[0].data[0]


def parse(data: bytes) -> WebpFile:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise WebpError("RIFF/WEBP 헤더가 아닙니다")
    riff_size = int.from_bytes(data[4:8], "little")
    end = min(len(data), 8 + riff_size) if riff_size else len(data)
    pos = 12
    out = WebpFile()
    while pos + 8 <= end:
        fourcc = data[pos:pos + 4].decode("latin-1")
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        body_off = pos + 8
        body = data[body_off:body_off + size]
        if len(body) < size:
            raise WebpError(f"{fourcc} 칸이 잘렸습니다")
        out.chunks.append(Chunk(fourcc, body, pos))
        if fourcc == "VP8X" and len(body) >= 10:
            out.width = int.from_bytes(body[4:7], "little") + 1
            out.height = int.from_bytes(body[7:10], "little") + 1
        elif fourcc == "VP8 " and len(body) >= 10 and body[3:6] == b"\x9d\x01\x2a":
            out.width = int.from_bytes(body[6:8], "little") & 0x3FFF
            out.height = int.from_bytes(body[8:10], "little") & 0x3FFF
        elif fourcc == "VP8L" and len(body) >= 5 and body[0] == 0x2F:
            bits = int.from_bytes(body[1:5], "little")
            out.width = (bits & 0x3FFF) + 1
            out.height = ((bits >> 14) & 0x3FFF) + 1
        pos = body_off + size + (size % 2)
    if not out.chunks:
        raise WebpError("칸이 없습니다")
    return out


def build(webp: WebpFile, keep_icc: bool = True) -> bytes:
    body = bytearray(b"WEBP")
    for chunk in webp.chunks:
        if chunk.fourcc in ("EXIF", "XMP "):
            continue
        if chunk.fourcc == "ICCP" and not keep_icc:
            continue
        data = chunk.data
        if chunk.fourcc == "VP8X" and data:
            data = bytes([data[0] & ~(VP8X_EXIF | VP8X_XMP)]) + data[1:]
        body += chunk.fourcc.encode("latin-1") + struct.pack("<I", len(data)) + data
        if len(data) % 2:
            body += b"\x00"
    return b"RIFF" + struct.pack("<I", len(body)) + bytes(body)
