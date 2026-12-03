"""PNG 칸 읽기·다시 쓰기.

PNG 는 길이·종류·데이터·CRC 네 칸이 반복된다. 메타데이터는 `tEXt`·`iTXt`·`zTXt`
(글), `eXIf`(EXIF), `tIME`(수정 시각) 에 들어가고, 색에 필요한 `iCCP`·`sRGB`·`gAMA`·
`cHRM` 은 남겨야 한다. 지우기는 IDAT 를 다시 만들지 않으므로 픽셀 바이트가 그대로다.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

SIGNATURE = b"\x89PNG\r\n\x1a\n"

METADATA_CHUNKS = {"tEXt", "iTXt", "zTXt", "eXIf", "tIME", "dSIG"}
COLOR_CHUNKS = {"iCCP", "sRGB", "gAMA", "cHRM", "sBIT", "bKGD"}

KEYWORDS_SENSITIVE = {
    "Author", "Artist", "Comment", "Description", "Copyright", "Disclaimer",
    "Software", "Source", "Creation Time", "Title", "XML:com.adobe.xmp",
}


class PngError(ValueError):
    pass


def _text(raw: bytes) -> str:
    """PNG 글 칸은 라틴-1 규격이지만, 한국어는 UTF-8 로 넣는 도구가 더 많다."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", "replace")


@dataclass
class Chunk:
    type: str
    data: bytes
    crc: int = 0
    offset: int = 0

    def size(self) -> int:
        return len(self.data) + 12


@dataclass
class PngFile:
    chunks: list[Chunk] = field(default_factory=list)
    width: int = 0
    height: int = 0
    bit_depth: int = 0
    color_type: int = 0

    def of(self, kind: str) -> list[Chunk]:
        return [c for c in self.chunks if c.type == kind]

    def inventory(self) -> list[tuple[str, int]]:
        tally: dict[str, int] = {}
        for c in self.chunks:
            tally[c.type] = tally.get(c.type, 0) + c.size()
        return sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))

    def text_items(self) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = []
        for c in self.chunks:
            if c.type == "tEXt":
                key, _, val = c.data.partition(b"\x00")
                rows.append((key.decode("latin-1", "replace"), _text(val)))
            elif c.type == "zTXt":
                key, _, rest = c.data.partition(b"\x00")
                if rest[:1] == b"\x00":
                    try:
                        val = _text(zlib.decompress(rest[1:]))
                    except zlib.error:
                        val = "<압축 해제 실패>"
                    rows.append((key.decode("latin-1", "replace"), val))
            elif c.type == "iTXt":
                key, _, rest = c.data.partition(b"\x00")
                if len(rest) >= 2:
                    flag = rest[0]
                    body = rest[2:]
                    # 언어 태그, 번역 키워드 두 개의 NUL 구분 문자열
                    parts = body.split(b"\x00", 2)
                    if len(parts) == 3:
                        payload = parts[2]
                        if flag:
                            try:
                                payload = zlib.decompress(payload)
                            except zlib.error:
                                pass
                        rows.append((key.decode("utf-8", "replace"),
                                     payload.decode("utf-8", "replace")))
        return rows

    def exif_chunk(self) -> bytes | None:
        for c in self.chunks:
            if c.type == "eXIf":
                return c.data
        return None


def parse(data: bytes) -> PngFile:
    if not data.startswith(SIGNATURE):
        raise PngError("PNG 서명이 아닙니다")
    pos = 8
    out = PngFile()
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8].decode("latin-1")
        body_off = pos + 8
        if body_off + length + 4 > len(data):
            raise PngError(f"{kind} 칸이 파일 범위를 벗어납니다")
        body = data[body_off:body_off + length]
        crc = int.from_bytes(data[body_off + length:body_off + length + 4], "big")
        chunk = Chunk(kind, body, crc, pos)
        out.chunks.append(chunk)
        if kind == "IHDR" and len(body) >= 13:
            out.width = int.from_bytes(body[0:4], "big")
            out.height = int.from_bytes(body[4:8], "big")
            out.bit_depth = body[8]
            out.color_type = body[9]
        pos = body_off + length + 4
        if kind == "IEND":
            break
    if not out.chunks or out.chunks[0].type != "IHDR":
        raise PngError("IHDR 로 시작하지 않습니다")
    return out


def _emit(kind: str, body: bytes) -> bytes:
    return (len(body).to_bytes(4, "big") + kind.encode("latin-1") + body
            + struct.pack(">I", zlib.crc32(kind.encode("latin-1") + body) & 0xFFFFFFFF))


def build(png: PngFile, keep: set[str] | None = None) -> bytes:
    out = bytearray(SIGNATURE)
    keep = keep or set()
    for chunk in png.chunks:
        if chunk.type in METADATA_CHUNKS and chunk.type not in keep:
            continue
        out += _emit(chunk.type, chunk.data)
    return bytes(out)


def is_png(data: bytes) -> bool:
    return data.startswith(SIGNATURE)
