"""JPEG 컨테이너 읽기·다시 쓰기 — 픽셀은 건드리지 않고 '칸'만 다룬다.

JPEG 는 SOI(FFD8) 뒤에 마커 칸(APPn·DQT·SOF·DHT…)이 이어지고, 첫 SOS(FFDA) 뒤로는
엔트로피 데이터가 EOI(FFD9)까지 간다. 이 도구는 **SOS 앞의 칸**만 잘라 보고,
SOS 뒤는 한 덩어리(tail)로 그대로 옮긴다. 그래서 지우기(lossless)는 다시 인코딩하지
않는다 — 디코드한 픽셀이 바이트 단위로 같은지 스스로 확인할 수 있다.

원본 코드를 가져오지 않았고, 아래 표는 JFIF/EXIF 표준의 마커 이름만 담는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SOI = 0xD8
EOI = 0xD9
SOS = 0xDA

STANDALONE = {0x01, *range(0xD0, 0xD8)}  # TEM, RSTn — 길이 필드가 없다

MARKER_NAMES = {
    0xC0: "SOF0", 0xC1: "SOF1", 0xC2: "SOF2", 0xC3: "SOF3",
    0xC5: "SOF5", 0xC6: "SOF6", 0xC7: "SOF7", 0xC9: "SOF9", 0xCA: "SOF10",
    0xCB: "SOF11", 0xCD: "SOF13", 0xCE: "SOF14", 0xCF: "SOF15",
    0xC4: "DHT", 0xCC: "DAC", 0xDB: "DQT", 0xDD: "DRI", 0xDC: "DNL",
    0xE0: "APP0", 0xE1: "APP1", 0xE2: "APP2", 0xE3: "APP3", 0xE4: "APP4",
    0xE5: "APP5", 0xE6: "APP6", 0xE7: "APP7", 0xE8: "APP8", 0xE9: "APP9",
    0xEA: "APP10", 0xEB: "APP11", 0xEC: "APP12", 0xED: "APP13", 0xEE: "APP14",
    0xEF: "APP15", 0xFE: "COM", 0xDA: "SOS", 0xD8: "SOI", 0xD9: "EOI",
}

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
XMP_EXT_HEADER = b"http://ns.adobe.com/xmp/extension/\x00"
EXIF_HEADER = b"Exif\x00\x00"
ICC_HEADER = b"ICC_PROFILE\x00"
PHOTOSHOP_HEADER = b"Photoshop 3.0\x00"
JFIF_HEADER = b"JFIF\x00"
ADOBE_HEADER = b"Adobe"
DUCKY_HEADER = b"Ducky"


class JpegError(ValueError):
    """JPEG 로 읽을 수 없을 때."""


@dataclass
class Segment:
    marker: int
    payload: bytes
    offset: int

    @property
    def name(self) -> str:
        return MARKER_NAMES.get(self.marker, f"FF{self.marker:02X}")

    @property
    def size(self) -> int:
        # 마커 2 + 길이 2 + 페이로드
        return len(self.payload) + 4

    def label(self) -> str:
        """사람이 읽는 칸 이름 — APP1 도 EXIF/XMP/확장 XMP 로 갈린다."""
        if self.marker == 0xE1:
            if self.payload.startswith(EXIF_HEADER):
                return "EXIF"
            if self.payload.startswith(XMP_HEADER):
                return "XMP"
            if self.payload.startswith(XMP_EXT_HEADER):
                return "XMP-EXT"
            return "APP1"
        if self.marker == 0xE0 and self.payload.startswith(JFIF_HEADER):
            return "JFIF"
        if self.marker == 0xE2 and self.payload.startswith(ICC_HEADER):
            return "ICC"
        if self.marker == 0xED and self.payload.startswith(PHOTOSHOP_HEADER):
            return "IPTC"
        if self.marker == 0xEE and self.payload.startswith(ADOBE_HEADER):
            return "Adobe"
        if self.marker == 0xEC and self.payload.startswith(DUCKY_HEADER):
            return "Ducky"
        return self.name

    def kind(self) -> str:
        """'metadata' / 'color' / 'image' — 지울지 말지를 이 셋으로 나눈다."""
        if self.marker == 0xE1 or self.marker in (0xED, 0xFE, 0xEC, 0xEF):
            return "metadata"
        if self.marker == 0xEE:  # Adobe APP14 — 색 변환 표시. 지우면 색이 뒤집힌다
            return "color"
        if self.marker == 0xE2 and self.payload.startswith(ICC_HEADER):
            return "color"
        return "image"


@dataclass
class JpegFile:
    segments: list[Segment]
    tail: bytes  # SOS 마커부터 EOI 까지 (엔트로피 데이터 포함)
    trailing: bytes = b""  # EOI 뒤에 붙은 덩어리 (AFCP·추가 메타데이터)
    width: int = 0
    height: int = 0
    components: int = 0
    progressive: bool = False
    extra: dict = field(default_factory=dict)

    def of(self, label: str) -> list[Segment]:
        return [s for s in self.segments if s.label() == label]

    def first(self, label: str) -> Segment | None:
        for s in self.segments:
            if s.label() == label:
                return s
        return None

    def inventory(self) -> list[tuple[str, int]]:
        """칸 이름별 개수·바이트 — 큰 것부터. 같은 이름은 합친다."""
        tally: dict[str, int] = {}
        for s in self.segments:
            tally[s.label()] = tally.get(s.label(), 0) + s.size
        return sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))


def parse(data: bytes) -> JpegFile:
    if len(data) < 4 or data[0] != 0xFF or data[1] != SOI:
        raise JpegError("SOI(FFD8)로 시작하지 않습니다 — JPEG 가 아닙니다")
    pos = 2
    segments: list[Segment] = []
    tail = b""
    width = height = components = 0
    progressive = False
    seen_sos = False
    while pos < len(data):
        if data[pos] != 0xFF:
            raise JpegError(f"마커가 와야 할 자리({pos})에 FF 가 아닌 {data[pos]:02X} 가 있습니다")
        # FF FF FF … 채움 바이트는 건너뛴다
        start = pos
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            raise JpegError("파일이 마커 도중에 끝났습니다")
        marker = data[pos]
        pos += 1
        if marker == EOI:
            break
        if marker in STANDALONE:
            segments.append(Segment(marker, b"", start))
            continue
        if pos + 2 > len(data):
            raise JpegError("길이 필드가 잘렸습니다")
        length = int.from_bytes(data[pos:pos + 2], "big")
        if length < 2 or pos + length > len(data):
            raise JpegError(f"{MARKER_NAMES.get(marker, hex(marker))} 길이({length})가 파일 범위를 벗어납니다")
        payload = data[pos + 2:pos + length]
        if marker == SOS:
            segments.append(Segment(marker, payload, start))
            tail = data[start:]
            seen_sos = True
            break
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            progressive = marker in (0xC2, 0xC6, 0xCA, 0xCE)
            if len(payload) >= 5:
                height = int.from_bytes(payload[1:3], "big")
                width = int.from_bytes(payload[3:5], "big")
                components = payload[5] if len(payload) > 5 else 0
        segments.append(Segment(marker, payload, start))
        pos += length
    if not seen_sos:
        raise JpegError("SOS(FFDA)가 없습니다 — 이미지 데이터를 찾지 못했습니다")
    eoi = tail.find(b"\xff\xd9")
    if eoi < 0:
        raise JpegError("EOI(FFD9)를 찾지 못했습니다 — 파일이 잘렸을 수 있습니다")
    trailing = tail[eoi + 2:]
    tail = tail[:eoi + 2]
    return JpegFile(segments=segments, tail=tail, trailing=trailing, width=width,
                    height=height, components=components, progressive=progressive)


def _emit(seg: Segment) -> bytes:
    if seg.marker in STANDALONE:
        return bytes([0xFF, seg.marker])
    return bytes([0xFF, seg.marker]) + (len(seg.payload) + 2).to_bytes(2, "big") + seg.payload


def build(jpeg: JpegFile, keep: set[str] | None = None) -> bytes:
    """고른 칸만 남겨 새 파일 바이트를 만든다. tail(픽셀)은 언제나 그대로."""
    out = bytearray(b"\xFF\xD8")
    for seg in jpeg.segments:
        if seg.marker == SOS:  # tail 이 이미 SOS 부터 들고 있다
            continue
        label = seg.label()
        if keep is not None and label not in keep and seg.kind() != "image":
            continue
        out += _emit(seg)
    out += jpeg.tail
    return bytes(out)


def scan_segments(seg: Segment) -> list[bytes]:
    return [seg.payload]
