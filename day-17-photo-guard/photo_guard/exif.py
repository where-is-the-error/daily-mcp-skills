"""EXIF(TIFF) 읽기 — 있는 그대로, 모르는 것은 '모른다'고 남긴다.

JPEG APP1 의 `Exif\\0\\0` 뒤, PNG `eXIf` 칸, TIFF 헤더가 모두 같은 TIFF/IFD 구조다.
여기서는 **읽기만** 한다: IFD0(촬영 기기·소프트웨어), Exif IFD(촬영 시각·일련번호·소유자),
GPS IFD(위경도·고도·방향), Interop IFD, IFD1(내장 썸네일).

값 타입 12가지를 표준 크기대로 읽고, 범위를 벗어난 오프셋은 예외로 알린다.
알 수 없는 태그도 번호 그대로 보관한다 — 지우기는 태그를 이해해서가 아니라
'EXIF 칸 전체'를 다루므로, 모르는 태그가 남아 있을 수 있다는 사실 자체를 보고한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

TYPE_BYTES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
TYPE_NAMES = {
    1: "BYTE", 2: "ASCII", 3: "SHORT", 4: "LONG", 5: "RATIONAL", 6: "SBYTE",
    7: "UNDEFINED", 8: "SSHORT", 9: "SLONG", 10: "SRATIONAL", 11: "FLOAT", 12: "DOUBLE",
}

TAG_NAMES = {
    0x0100: "ImageWidth", 0x0101: "ImageLength", 0x010E: "ImageDescription",
    0x010F: "Make", 0x0110: "Model", 0x0112: "Orientation", 0x011A: "XResolution",
    0x011B: "YResolution", 0x0128: "ResolutionUnit", 0x0131: "Software",
    0x0132: "DateTime", 0x013B: "Artist", 0x013C: "HostComputer",
    0x0213: "YCbCrPositioning", 0x8298: "Copyright",
    0x8769: "ExifIFDPointer", 0x8825: "GPSInfoIFDPointer", 0xA005: "InteropIFDPointer",
    0x829A: "ExposureTime", 0x829D: "FNumber", 0x8827: "ISOSpeedRatings",
    0x9000: "ExifVersion", 0x9003: "DateTimeOriginal", 0x9004: "DateTimeDigitized",
    0x9010: "OffsetTime", 0x9011: "OffsetTimeOriginal", 0x9012: "OffsetTimeDigitized",
    0x9101: "ComponentsConfiguration", 0x9201: "ShutterSpeedValue",
    0x9202: "ApertureValue", 0x9204: "ExposureBiasValue", 0x9207: "MeteringMode",
    0x9209: "Flash", 0x920A: "FocalLength", 0x927C: "MakerNote",
    0x9286: "UserComment", 0x9290: "SubSecTime", 0x9291: "SubSecTimeOriginal",
    0x9292: "SubSecTimeDigitized", 0xA000: "FlashpixVersion", 0xA001: "ColorSpace",
    0xA002: "PixelXDimension", 0xA003: "PixelYDimension", 0xA20E: "FocalPlaneXResolution",
    0xA210: "FocalPlaneResolutionUnit", 0xA402: "ExposureMode", 0xA403: "WhiteBalance",
    0xA405: "FocalLengthIn35mmFilm", 0xA406: "SceneCaptureType", 0xA420: "ImageUniqueID",
    0xA430: "CameraOwnerName", 0xA431: "BodySerialNumber", 0xA432: "LensSpecification",
    0xA433: "LensMake", 0xA434: "LensModel", 0xA435: "LensSerialNumber",
    0xA460: "CompositeImage", 0xA500: "Gamma",
    0x0201: "JPEGInterchangeFormat", 0x0202: "JPEGInterchangeFormatLength",
    0x011C: "PlanarConfiguration", 0x0117: "StripByteCounts", 0x0111: "StripOffsets",
    0xC4A5: "PrintImageMatching",
}

GPS_NAMES = {
    0x0000: "GPSVersionID", 0x0001: "GPSLatitudeRef", 0x0002: "GPSLatitude",
    0x0003: "GPSLongitudeRef", 0x0004: "GPSLongitude", 0x0005: "GPSAltitudeRef",
    0x0006: "GPSAltitude", 0x0007: "GPSTimeStamp", 0x0008: "GPSSatellites",
    0x0009: "GPSStatus", 0x000A: "GPSMeasureMode", 0x000B: "GPSDOP",
    0x000C: "GPSSpeedRef", 0x000D: "GPSSpeed", 0x000E: "GPSTrackRef", 0x000F: "GPSTrack",
    0x0010: "GPSImgDirectionRef", 0x0011: "GPSImgDirection", 0x0012: "GPSMapDatum",
    0x0013: "GPSDestLatitudeRef", 0x0014: "GPSDestLatitude", 0x0015: "GPSDestLongitudeRef",
    0x0016: "GPSDestLongitude", 0x0017: "GPSDestBearingRef", 0x0018: "GPSDestBearing",
    0x0019: "GPSDestDistanceRef", 0x001A: "GPSDestDistance", 0x001B: "GPSProcessingMethod",
    0x001C: "GPSAreaInformation", 0x001D: "GPSDateStamp", 0x001E: "GPSDifferential",
    0x001F: "GPSHPositioningError",
}

# 검사에서 뜻이 있는 태그 — 이름으로 바로 꺼내기 위한 역인덱스
BY_NAME = {v: k for k, v in {**TAG_NAMES, **GPS_NAMES}.items()}

INTERESTING = {
    "Make", "Model", "Orientation", "Software", "DateTime", "Artist", "Copyright",
    "HostComputer", "ImageDescription", "DateTimeOriginal", "DateTimeDigitized",
    "OffsetTime", "OffsetTimeOriginal", "UserComment", "SubSecTimeOriginal",
    "CameraOwnerName", "BodySerialNumber", "LensModel", "LensSerialNumber",
    "ImageUniqueID", "MakerNote", "GPSLatitude", "GPSLongitude", "GPSAltitude",
    "GPSImgDirection", "GPSDateStamp", "GPSTimeStamp", "GPSProcessingMethod",
}


class ExifError(ValueError):
    """EXIF 로 읽을 수 없을 때."""


@dataclass
class Tag:
    tag: int
    type: int
    count: int
    value: object
    raw: bytes = b""

    @property
    def name(self) -> str:
        return TAG_NAMES.get(self.tag) or GPS_NAMES.get(self.tag) or f"Tag({self.tag:#06x})"

    def text(self) -> str:
        if isinstance(self.value, bytes):
            return self.value.decode("utf-8", "replace")
        return str(self.value)


@dataclass
class Ifd:
    entries: dict[int, Tag] = field(default_factory=dict)
    next_offset: int = 0

    def get(self, name: str) -> Tag | None:
        tag = BY_NAME.get(name)
        return self.entries.get(tag) if tag is not None else None

    def value(self, name: str):
        t = self.get(name)
        return None if t is None else t.value

    def as_dict(self) -> dict[str, object]:
        return {t.name: t.value for t in self.entries.values()}


@dataclass
class ExifData:
    byte_order: str = "II"
    ifd0: Ifd = field(default_factory=Ifd)
    exif: Ifd = field(default_factory=Ifd)
    gps: Ifd = field(default_factory=Ifd)
    interop: Ifd = field(default_factory=Ifd)
    thumbnail: bytes | None = None
    thumbnail_offset: int = 0
    thumbnail_length: int = 0
    thumbnail_mime: str = ""

    def all_tags(self) -> list[tuple[str, str, Tag]]:
        rows: list[tuple[str, str, Tag]] = []
        for ifd, group in ((self.ifd0, "IFD0"), (self.exif, "Exif"), (self.gps, "GPS")):
            for tag in ifd.entries.values():
                rows.append((group, tag.name, tag))
        return rows

    def count(self) -> int:
        return len(self.ifd0.entries) + len(self.exif.entries) + len(self.gps.entries) + len(self.interop.entries)

    def get(self, name: str) -> Tag | None:
        for ifd in (self.ifd0, self.exif, self.gps, self.interop):
            t = ifd.get(name)
            if t is not None:
                return t
        return None

    def str(self, name: str) -> str:
        t = self.get(name)
        if t is None:
            return ""
        v = t.value
        if isinstance(v, bytes):
            return v.rstrip(b"\x00").decode("utf-8", "replace").strip("\x00 ").strip()
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        return str(v).strip("\x00 ")

    def int(self, name: str, default: int = 0) -> int:
        v = self.get(name)
        if v is None:
            return default
        try:
            if isinstance(v.value, bytes):
                return v.value[0] if v.value else default
            return int(v.value[0] if isinstance(v.value, list) else v.value)
        except (TypeError, ValueError, IndexError):
            return default

    def has_gps(self) -> bool:
        return bool(self.gps.entries) or self.get("GPSLatitude") is not None


class _Reader:
    def __init__(self, data: bytes):
        if len(data) < 8:
            raise ExifError("TIFF 헤더가 8바이트보다 짧습니다")
        self.data = data
        if data[:2] == b"II":
            self.endian = "little"
            self.bo = "II"
        elif data[:2] == b"MM":
            self.endian = "big"
            self.bo = "MM"
        else:
            raise ExifError("바이트 순서(II/MM)를 알 수 없습니다")
        magic = self.u16(2)
        if magic != 42:
            raise ExifError(f"TIFF 매직(42)이 아닙니다: {magic}")
        self.ifd0_offset = self.u32(4)
        if self.ifd0_offset >= len(data):
            raise ExifError("IFD0 오프셋이 파일 범위를 벗어납니다")

    def u16(self, off: int) -> int:
        if off + 2 > len(self.data):
            raise ExifError(f"오프셋 {off} 에서 SHORT 를 읽을 수 없습니다")
        return int.from_bytes(self.data[off:off + 2], self.endian)

    def u32(self, off: int) -> int:
        if off + 4 > len(self.data):
            raise ExifError(f"오프셋 {off} 에서 LONG 을 읽을 수 없습니다")
        return int.from_bytes(self.data[off:off + 4], self.endian)

    def slice(self, off: int, size: int) -> bytes:
        if off < 0 or off + size > len(self.data):
            raise ExifError(f"오프셋 {off}+{size} 가 EXIF 범위({len(self.data)})를 벗어납니다")
        return self.data[off:off + size]

    def read_ifd(self, offset: int, depth: int = 0) -> Ifd:
        if depth > 4:
            raise ExifError("IFD 중첩이 너무 깊습니다")
        count = self.u16(offset)
        if count > 1024:
            raise ExifError(f"IFD 항목 수가 비상식적입니다: {count}")
        ifd = Ifd()
        base = offset + 2
        if base + count * 12 > len(self.data):
            raise ExifError("IFD 항목이 파일 범위를 벗어납니다")
        for i in range(count):
            entry = base + i * 12
            tag = self.u16(entry)
            typ = self.u16(entry + 2)
            n = self.u32(entry + 4)
            if typ not in TYPE_BYTES:
                # 알 수 없는 타입은 건너뛰되 원시 4바이트를 남긴다
                ifd.entries[tag] = Tag(tag, typ, n, self.data[entry + 8:entry + 12],
                                       self.data[entry + 8:entry + 12])
                continue
            size = TYPE_BYTES[typ] * n
            if size > 4:
                off = self.u32(entry + 8)
                raw = self.slice(off, size)
            else:
                raw = self.slice(entry + 8, size)
            ifd.entries[tag] = Tag(tag, typ, n, self.decode(typ, n, raw), raw)
        next_off = self.u32(base + count * 12)
        ifd.next_offset = next_off if next_off < len(self.data) else 0
        return ifd

    def decode(self, typ: int, n: int, raw: bytes):
        if typ == 2:  # ASCII
            return raw.rstrip(b"\x00")
        if typ == 7:  # UNDEFINED
            return raw
        if typ == 1:
            return list(raw)
        if typ == 6:
            return [int.from_bytes(raw[i:i + 1], "big", signed=True) for i in range(len(raw))]
        if typ == 3:
            return [int.from_bytes(raw[i:i + 2], self.endian) for i in range(0, len(raw), 2)]
        if typ == 8:
            return [int.from_bytes(raw[i:i + 2], self.endian, signed=True) for i in range(0, len(raw), 2)]
        if typ == 4:
            return [int.from_bytes(raw[i:i + 4], self.endian) for i in range(0, len(raw), 4)]
        if typ == 9:
            return [int.from_bytes(raw[i:i + 4], self.endian, signed=True) for i in range(0, len(raw), 4)]
        if typ in (5, 10):
            out = []
            signed = typ == 10
            for i in range(0, len(raw), 8):
                num = int.from_bytes(raw[i:i + 4], self.endian, signed=signed)
                den = int.from_bytes(raw[i + 4:i + 8], self.endian, signed=signed)
                out.append((num, den))
            return out
        if typ == 11:
            import struct
            return list(struct.unpack(("<" if self.endian == "little" else ">") + f"{n}f", raw))
        if typ == 12:
            import struct
            return list(struct.unpack(("<" if self.endian == "little" else ">") + f"{n}d", raw))
        return raw


def parse(data: bytes) -> ExifData:
    """TIFF 헤더로 시작하는 바이트를 읽는다 (Exif\\0\\0 접두사는 떼고 넘긴다)."""
    r = _Reader(data)
    out = ExifData(byte_order=r.bo)
    out.ifd0 = r.read_ifd(r.ifd0_offset)
    exif_ptr = out.ifd0.get("ExifIFDPointer")
    if exif_ptr is not None:
        try:
            out.exif = r.read_ifd(int(exif_ptr.value[0]))
        except (ExifError, TypeError, IndexError):
            out.exif = Ifd()
    gps_ptr = out.ifd0.get("GPSInfoIFDPointer")
    if gps_ptr is not None:
        try:
            out.gps = r.read_ifd(int(gps_ptr.value[0]))
        except (ExifError, TypeError, IndexError):
            out.gps = Ifd()
    interop_ptr = out.exif.get("InteropIFDPointer")
    if interop_ptr is not None:
        try:
            out.interop = r.read_ifd(int(interop_ptr.value[0]))
        except (ExifError, TypeError, IndexError):
            out.interop = Ifd()
    # IFD1 — 썸네일. IFD0 의 next offset 이 가리킨다.
    if out.ifd0.next_offset:
        try:
            ifd1 = r.read_ifd(out.ifd0.next_offset)
            off = ifd1.get("JPEGInterchangeFormat")
            length = ifd1.get("JPEGInterchangeFormatLength")
            if off is not None and length is not None:
                o = int(off.value[0])
                ln = int(length.value[0])
                if 0 < ln < 4_000_000 and o + ln <= len(data):
                    out.thumbnail = data[o:o + ln]
                    out.thumbnail_offset = o
                    out.thumbnail_length = ln
                    out.thumbnail_mime = "image/jpeg" if out.thumbnail[:2] == b"\xff\xd8" else "application/octet-stream"
        except (ExifError, TypeError, IndexError):
            pass
    return out


def parse_app1(payload: bytes) -> ExifData:
    """JPEG APP1 페이로드(`Exif\\0\\0` + TIFF) 를 읽는다."""
    if not payload.startswith(b"Exif\x00\x00"):
        raise ExifError("APP1 이 Exif 헤더로 시작하지 않습니다")
    return parse(payload[6:])


def parse_png_exif(chunk: bytes) -> ExifData:
    """PNG eXIf 칸은 접두사 없이 TIFF 헤더부터 시작한다."""
    return parse(chunk)


def rational(value, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        if isinstance(value, (list, tuple)) and value and isinstance(value[0], tuple):
            num, den = value[0]
            return float(Fraction(int(num), int(den))) if den else default
        if isinstance(value, tuple) and len(value) == 2:
            num, den = value
            return float(Fraction(int(num), int(den))) if den else default
        if isinstance(value, (list, tuple)):
            return float(value[0])
        if isinstance(value, tuple):
            num, den = value
            return float(Fraction(int(num), int(den))) if den else default
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return default


def _dms(values) -> float:
    vals = []
    for item in values or []:
        if isinstance(item, tuple):
            num, den = item
            vals.append(float(num) / den if den else 0.0)
        else:
            vals.append(float(item))
    while len(vals) < 3:
        vals.append(0.0)
    return vals[0] + vals[1] / 60.0 + vals[2] / 3600.0


@dataclass
class Location:
    latitude: float
    longitude: float
    altitude: float | None
    direction: float | None
    date_stamp: str
    time_stamp: str

    def dms(self) -> tuple[str, str]:
        return _fmt_dms(self.latitude, "N", "S"), _fmt_dms(self.longitude, "E", "W")


def _fmt_dms(value: float, pos: str, neg: str) -> str:
    hemi = pos if value >= 0 else neg
    v = abs(value)
    deg = int(v)
    minutes = (v - deg) * 60
    m = int(minutes)
    s = (minutes - m) * 60
    return f"{deg}°{m:02d}'{s:04.1f}\"{hemi}"


def location(exif: ExifData) -> Location | None:
    lat_t = exif.get("GPSLatitude")
    lon_t = exif.get("GPSLongitude")
    if lat_t is None or lon_t is None:
        return None
    try:
        lat = _dms(lat_t.value)
        lon = _dms(lon_t.value)
    except (TypeError, ZeroDivisionError):
        return None
    lat_ref = exif.str("GPSLatitudeRef") or "N"
    lon_ref = exif.str("GPSLongitudeRef") or "E"
    if lat_ref.upper().startswith("S"):
        lat = -lat
    if lon_ref.upper().startswith("W"):
        lon = -lon
    alt = None
    alt_t = exif.get("GPSAltitude")
    if alt_t is not None:
        alt = rational(alt_t.value)
        if exif.int("GPSAltitudeRef", 0) == 1:
            alt = -alt
    direction = None
    dir_t = exif.get("GPSImgDirection")
    if dir_t is not None:
        direction = rational(dir_t.value)
        if exif.str("GPSImgDirectionRef").upper().startswith("T"):
            pass
    stamp = exif.str("GPSDateStamp")
    time_stamp = ""
    ts = exif.get("GPSTimeStamp")
    if ts is not None and isinstance(ts.value, list):
        parts = [rational([p]) for p in ts.value]
        time_stamp = ":".join(f"{int(p):02d}" for p in parts[:3]) if parts else ""
    return Location(lat, lon, alt, direction, stamp, time_stamp)


def orientation_name(value: int) -> str:
    return {
        1: "정상", 2: "좌우 뒤집힘", 3: "180° 회전", 4: "상하 뒤집힘",
        5: "왼쪽으로 90°(뒤집힘)", 6: "오른쪽으로 90°", 7: "오른쪽으로 90°(뒤집힘)",
        8: "왼쪽으로 90°",
    }.get(value, f"알 수 없음({value})")


def user_comment(exif: ExifData) -> str:
    t = exif.get("UserComment")
    if t is None or not isinstance(t.value, bytes):
        return ""
    raw = t.value
    head, body = raw[:8], raw[8:]
    if head.startswith(b"UNICODE"):
        try:
            if body[:2] in (b"\xfe\xff", b"\xff\xfe"):
                return body.decode("utf-16", "replace").strip("\x00 ")
            return body.decode("utf-16-be", "replace").strip("\x00 ")
        except UnicodeDecodeError:
            return ""
    if head.startswith(b"ASCII") or head == b"\x00" * 8:
        return body.decode("utf-8", "replace").strip("\x00 ")
    return raw.decode("utf-8", "replace").strip("\x00 ")


def text_of(tag: Tag | None) -> str:
    if tag is None:
        return ""
    v = tag.value
    if isinstance(v, bytes):
        s = v
        for prefix in (b"UNICODE\x00", b"ASCII\x00\x00\x00"):
            if s.startswith(prefix):
                s = s[len(prefix):]
                break
        try:
            if s[:2] in (b"\xfe\xff", b"\xff\xfe"):
                return s.decode("utf-16", "replace").strip("\x00 ")
            return s.decode("utf-8", "replace").strip("\x00 ")
        except UnicodeDecodeError:
            return s.hex()
    if isinstance(v, list):
        if v and isinstance(v[0], tuple):
            return " ".join(f"{a}/{b}" for a, b in v)
        return ", ".join(str(x) for x in v)
    return str(v)
