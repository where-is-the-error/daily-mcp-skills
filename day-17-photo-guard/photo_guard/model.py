"""사진 한 장의 사실 — 형식·칸·EXIF·XMP·IPTC 를 한 자리에 모은다.

여기서는 판정하지 않는다. '무엇이 들어 있는지'만 모으고, 판정은 rules.py 가,
지우기는 strip.py 가 맡는다. 그래서 이 파일은 원본 바이트를 읽기만 하고 절대 쓰지 않는다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import exif as exifmod
from . import iptc as iptcmod
from . import jpeg as jpegmod
from . import png as pngmod
from . import webp as webpmod
from . import xmp as xmpmod


class PhotoError(ValueError):
    """사진으로 읽을 수 없을 때 — 이유를 그대로 보고한다."""


HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"avif", b"avis"}


@dataclass
class FieldRow:
    source: str
    name: str
    value: str
    group: str = ""

    def short(self, width: int = 42) -> str:
        v = " ".join(self.value.split())
        return v if len(v) <= width else v[: width - 1] + "…"


@dataclass
class Photo:
    path: str
    data: bytes
    fmt: str  # JPEG / PNG / WEBP / HEIC / UNKNOWN
    size: int = 0
    width: int = 0
    height: int = 0
    mtime: float = 0.0
    jpeg: jpegmod.JpegFile | None = None
    png: pngmod.PngFile | None = None
    webp: webpmod.WebpFile | None = None
    exif: exifmod.ExifData | None = None
    exif_error: str = ""
    xmp: xmpmod.XmpData | None = None
    xmp_ext: xmpmod.XmpData | None = None
    iptc: iptcmod.IptcData | None = None
    icc: bool = False
    adobe: bool = False
    jfif: bool = False
    png_text: list[tuple[str, str]] = field(default_factory=list)
    png_exif_error: str = ""
    notes: list[str] = field(default_factory=list)

    # ── 기본 ────────────────────────────────────────────────────────────
    def filename(self) -> str:
        return Path(self.path).name

    def megapixels(self) -> float:
        return round(self.width * self.height / 1_000_000, 1) if self.width and self.height else 0.0

    def inventory(self) -> list[tuple[str, int]]:
        if self.jpeg:
            return self.jpeg.inventory()
        if self.png:
            return self.png.inventory()
        if self.webp:
            return self.webp.inventory()
        return []

    # ── 위치·시간 ───────────────────────────────────────────────────────
    def exif_location(self) -> exifmod.Location | None:
        return exifmod.location(self.exif) if self.exif else None

    def xmp_location(self) -> tuple[float, float] | None:
        for packet in (self.xmp, self.xmp_ext):
            if packet is None:
                continue
            loc = packet.gps()
            if loc:
                return loc
            if not packet.parsed:
                found = packet.find_gps_in_raw()
                if found:
                    return found
        return None

    def location(self) -> tuple[float, float, str] | None:
        exif_loc = self.exif_location()
        if exif_loc is not None:
            return exif_loc.latitude, exif_loc.longitude, "EXIF"
        if self.xmp is not None and (self.xmp.gps() or
                                     (not self.xmp.parsed and self.xmp.find_gps_in_raw())):
            found = self.xmp.gps() or self.xmp.find_gps_in_raw()
            return found[0], found[1], "XMP"
        if self.xmp_ext is not None and (self.xmp_ext.gps() or self.xmp_ext.find_gps_in_raw()):
            found = self.xmp_ext.gps() or self.xmp_ext.find_gps_in_raw()
            return found[0], found[1], "XMP-EXT"
        return None

    def gps_sources(self) -> list[str]:
        out = []
        if self.exif_location() is not None:
            out.append("EXIF")
        if self.xmp is not None and (self.xmp.gps() or (not self.xmp.parsed and self.xmp.find_gps_in_raw())):
            out.append("XMP")
        if self.xmp_ext is not None and (self.xmp_ext.gps() or self.xmp_ext.find_gps_in_raw()):
            out.append("XMP-EXT")
        return out

    def taken_at(self) -> str:
        if not self.exif:
            return ""
        return self.exif.str("DateTimeOriginal") or self.exif.str("DateTimeDigitized") or ""

    def offset_time(self) -> str:
        if not self.exif:
            return ""
        return (self.exif.str("OffsetTimeOriginal") or self.exif.str("OffsetTime")
                or self.exif.str("OffsetTimeDigitized"))

    def orientation(self) -> int:
        if self.exif:
            return self.exif.int("Orientation", 1) or 1
        return 1

    # ── 사람·기기 ───────────────────────────────────────────────────────
    def maker(self) -> str:
        if not self.exif:
            return ""
        make = self.exif.str("Make").strip()
        model = self.exif.str("Model").strip()
        if make and model.lower().startswith(make.lower()):
            return model
        return " ".join(x for x in (make, model) if x).strip()

    def software(self) -> str:
        if not self.exif:
            return ""
        return self.exif.str("Software")

    def serials(self) -> dict[str, str]:
        if not self.exif:
            return {}
        out = {}
        for name in ("BodySerialNumber", "LensSerialNumber", "ImageUniqueID"):
            value = self.exif.str(name)
            if value:
                out[name] = value
        return out

    def people(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if self.exif:
            for name in ("Artist", "Copyright", "CameraOwnerName"):
                value = self.exif.str(name)
                if value:
                    out[f"EXIF:{name}"] = value
            comment = exifmod.user_comment(self.exif)
            if comment:
                out["EXIF:UserComment"] = comment
        if self.xmp:
            for name in ("Creator", "Author", "OwnerName", "Copyright", "Rights"):
                value = self.xmp.get(name)
                if value:
                    out[f"XMP:{name}"] = value
        if self.iptc:
            for name, value in self.iptc.sensitive().items():
                out[f"IPTC:{name}"] = value
        return out

    def thumbnail(self) -> bytes | None:
        return self.exif.thumbnail if self.exif else None

    # ── 필드 목록 ───────────────────────────────────────────────────────
    def fields(self, limit: int = 400) -> list[FieldRow]:
        rows: list[FieldRow] = []
        if self.exif:
            for group_name, ifd in (("IFD0", self.exif.ifd0), ("Exif", self.exif.exif), ("GPS", self.exif.gps)):
                for tag in ifd.entries.values():
                    value = exifmod.text_of(tag)
                    if len(value) > 120:
                        value = value[:117] + "…"
                    rows.append(FieldRow("EXIF", tag.name, value, group_name))
        for packet, label in ((self.xmp, "XMP"), (self.xmp_ext, "XMP-EXT")):
            if packet is None:
                continue
            for key, value in packet.summary().items():
                rows.append(FieldRow(label, key, value))
            if packet.history_events():
                rows.append(FieldRow(label, "History", " → ".join(packet.history_events()[:5])))
        if self.iptc:
            for key, value in self.iptc.records.items():
                rows.append(FieldRow("IPTC", key, value))
            for keyword in self.iptc.keywords:
                rows.append(FieldRow("IPTC", "Keywords", keyword))
        for key, value in self.png_text:
            rows.append(FieldRow("PNG", key, value))
        return rows[:limit]

    def field_count(self) -> int:
        return len(self.fields(limit=10_000))

    def summary_line(self) -> str:
        bits = [f"{self.fmt} · {self.size:,}B"]
        if self.width:
            bits.append(f"{self.width}×{self.height}")
        bits.append(f"필드 {self.field_count()}개")
        loc = self.location()
        if loc:
            lat, lon, source = loc
            bits.append(f"위치 {lat:.5f},{lon:.5f}({source})")
        if self.taken_at():
            bits.append(f"촬영 {self.taken_at()}")
        return " · ".join(bits)


def sniff(data: bytes) -> str:
    if data[:2] == b"\xff\xd8":
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    if data[4:8] == b"ftyp" and data[8:12] in HEIC_BRANDS:
        return "HEIC"
    if len(data) >= 8 and data[:2] in (b"II", b"MM"):
        order = "little" if data[:2] == b"II" else "big"
        if int.from_bytes(data[2:4], order) == 42:
            return "TIFF"
    return "UNKNOWN"


def load(path: str | os.PathLike) -> Photo:
    p = Path(path)
    if not p.exists():
        raise PhotoError(f"파일이 없습니다: {p}")
    if not p.is_file():
        raise PhotoError(f"파일이 아닙니다: {p}")
    data = p.read_bytes()
    if not data:
        raise PhotoError(f"빈 파일입니다: {p}")
    fmt = sniff(data)
    photo = Photo(path=str(p), data=data, fmt=fmt, size=len(data), mtime=p.stat().st_mtime)
    if fmt == "HEIC":
        photo.notes.append("HEIC/AVIF — 이 도구는 이 형식을 읽지 못합니다(판정 보류). "
                           "사진 앱에서 JPEG 로 내보낸 뒤 검사하세요.")
        return photo
    if fmt == "TIFF":
        photo.notes.append("TIFF — 읽을 수 있지만 지우기는 지원하지 않습니다(판정 보류).")
        try:
            photo.exif = exifmod.parse(data)
            photo.exif_error = ""
        except exifmod.ExifError as exc:
            photo.exif_error = str(exc)
        return photo
    if fmt == "JPEG":
        try:
            photo.jpeg = jpegmod.parse(data)
        except jpegmod.JpegError as exc:
            raise PhotoError(f"JPEG 를 읽지 못했습니다: {exc}") from exc
        photo.width, photo.height = photo.jpeg.width, photo.jpeg.height
        app1 = [s for s in photo.jpeg.segments if s.marker == 0xE1]
        for seg in app1:
            if seg.payload.startswith(jpegmod.EXIF_HEADER):
                try:
                    photo.exif = exifmod.parse_app1(seg.payload)
                except exifmod.ExifError as exc:
                    photo.exif_error = str(exc)
            elif seg.payload.startswith(jpegmod.XMP_HEADER):
                packet = xmpmod.parse(seg.payload)
                if photo.xmp is None:
                    photo.xmp = packet
        ext_payloads = [s.payload for s in photo.jpeg.of("XMP-EXT")]
        if ext_payloads:
            photo.xmp_ext = xmpmod.parse_extended(ext_payloads)
        for seg in photo.jpeg.of("IPTC"):
            try:
                photo.iptc = iptcmod.parse_app13(seg.payload)
            except (IndexError, ValueError):
                photo.iptc = None
        photo.icc = bool(photo.jpeg.of("ICC"))
        photo.adobe = bool(photo.jpeg.of("Adobe"))
        photo.jfif = bool(photo.jpeg.of("JFIF"))
    elif fmt == "PNG":
        try:
            photo.png = pngmod.parse(data)
        except pngmod.PngError as exc:
            raise PhotoError(f"PNG 를 읽지 못했습니다: {exc}") from exc
        photo.width, photo.height = photo.png.width, photo.png.height
        photo.png_text = photo.png.text_items()
        exif_chunk = photo.png.exif_chunk()
        if exif_chunk:
            try:
                photo.exif = exifmod.parse_png_exif(exif_chunk)
            except exifmod.ExifError as exc:
                photo.png_exif_error = str(exc)
        photo.icc = bool(photo.png.of("iCCP"))
        for key, value in photo.png_text:
            if key == "XML:com.adobe.xmp":
                photo.xmp = xmpmod.parse(value.encode("utf-8", "replace"))
    elif fmt == "WEBP":
        try:
            photo.webp = webpmod.parse(data)
        except webpmod.WebpError as exc:
            raise PhotoError(f"WebP 를 읽지 못했습니다: {exc}") from exc
        photo.width, photo.height = photo.webp.width, photo.webp.height
        exif_chunk = photo.webp.of("EXIF")
        if exif_chunk:
            try:
                photo.exif = exifmod.parse(exif_chunk[0].data)
            except exifmod.ExifError as exc:
                photo.exif_error = str(exc)
        xmp_chunk = photo.webp.of("XMP ")
        if xmp_chunk:
            photo.xmp = xmpmod.parse(xmp_chunk[0].data)
        photo.icc = bool(photo.webp.of("ICCP"))
    else:
        raise PhotoError(f"지원하지 않는 형식입니다: {fmt}")
    return photo
