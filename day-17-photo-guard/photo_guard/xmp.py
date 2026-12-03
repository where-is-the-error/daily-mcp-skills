"""XMP 읽기 — EXIF 를 지워도 여기에 한 번 더 적혀 있는 것들.

XMP 는 JPEG APP1(`http://ns.adobe.com/xap/1.0/`) 안의 RDF/XML 이다. 같은 사실
(위경도·기기·저작자·편집 이력)을 EXIF 와 **따로** 적어 두기 때문에, EXIF 칸만 지우면
XMP 에 그대로 남는다. 확장 XMP(`xmpNote:HasExtendedXMP`)는 APP1 여러 칸에 나뉘어
들어가며, 큰 패킷이 여기로 밀린다.

XML 이 깨진 파일도 흔해서(제어문자·잘린 패킷) 파싱 실패를 예외로 올리지 않고
`parsed=False` 로 남긴 뒤, 정규식으로라도 GPS 좌표 모양을 찾는다. 못 읽은 것은
'없다'가 아니라 '못 읽었다'로 보고하는 것이 이 도구의 규칙이다.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
XMP_EXT_HEADER = b"http://ns.adobe.com/xmp/extension/\x00"

GPS_LAT_RE = re.compile(rb'GPSLatitude\s*=\s*"([^"]{3,40})"')
GPS_LON_RE = re.compile(rb'GPSLongitude\s*=\s*"([^"]{3,40})"')
GPS_LAT_EL_RE = re.compile(rb"<exif:GPSLatitude>([^<]{3,40})</exif:GPSLatitude>")
GPS_LON_EL_RE = re.compile(rb"<exif:GPSLongitude>([^<]{3,40})</exif:GPSLongitude>")

# 이 도구가 뜻을 아는 XMP 필드 (로컬 이름 기준). 모르는 필드도 fields 에는 담는다.
KNOWN = {
    "GPSLatitude", "GPSLongitude", "GPSAltitude", "GPSAltitudeRef", "GPSImgDirection",
    "GPSDateTime", "GPSDateStamp", "GPSTimeStamp", "GPSLatitudeRef", "GPSLongitudeRef",
    "DateTimeOriginal", "CreateDate", "ModifyDate", "MetadataDate",
    "Make", "Model", "Lens", "LensModel", "SerialNumber", "BodySerialNumber",
    "CreatorTool", "Creator", "Author", "OwnerName", "Copyright", "Rights",
    "City", "Country", "CountryCode", "State", "Location", "SubLocation",
    "History", "DerivedFrom", "DocumentID", "InstanceID", "OriginalDocumentID",
    "Label", "Rating", "Subject", "Title", "Description", "Headline",
    "HasExtendedXMP", "Software", "Nickname", "Marked", "WebStatement",
}


@dataclass
class XmpData:
    raw: bytes = b""
    fields: dict[str, str] = field(default_factory=dict)
    lists: dict[str, list[str]] = field(default_factory=dict)
    parsed: bool = True
    error: str = ""
    extended_guid: str = ""
    extended_raw: bytes = b""

    def get(self, name: str) -> str:
        return self.fields.get(name, "")

    def has(self, name: str) -> bool:
        return bool(self.fields.get(name)) or bool(self.lists.get(name))

    def gps(self) -> tuple[float, float] | None:
        lat = _coord(self.get("GPSLatitude"), "N", "S")
        lon = _coord(self.get("GPSLongitude"), "E", "W")
        if lat is None or lon is None:
            return None
        ref_lat = self.get("GPSLatitudeRef")
        ref_lon = self.get("GPSLongitudeRef")
        if ref_lat and ref_lat.upper().startswith("S"):
            lat = -abs(lat)
        if ref_lon and ref_lon.upper().startswith("W"):
            lon = -abs(lon)
        return lat, lon

    def find_gps_in_raw(self) -> tuple[float, float] | None:
        """XML 이 깨졌을 때를 위한 마지막 수단 — 속성/원소 모양을 정규식으로."""
        lat_m = GPS_LAT_RE.search(self.raw) or GPS_LAT_EL_RE.search(self.raw)
        lon_m = GPS_LON_RE.search(self.raw) or GPS_LON_EL_RE.search(self.raw)
        if not lat_m or not lon_m:
            return None
        lat = _coord(lat_m.group(1).decode("utf-8", "replace"), "N", "S")
        lon = _coord(lon_m.group(1).decode("utf-8", "replace"), "E", "W")
        if lat is None or lon is None:
            return None
        return lat, lon

    def history_events(self) -> list[str]:
        return list(self.lists.get("History", []))

    def summary(self) -> dict[str, str]:
        return {k: v for k, v in self.fields.items() if k in KNOWN and v}


def _coord(text: str, pos: str, neg: str) -> float | None:
    if not text:
        return None
    s = text.strip().replace("°", ",").replace("'", ",").replace('"', ",")
    s = s.replace(";", ",")
    sign = 1.0
    if s and s[-1].upper() == neg:
        sign = -1.0
        s = s[:-1]
    elif s and s[-1].upper() == pos:
        s = s[:-1]
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if not parts:
        return None
    try:
        deg = float(parts[0])
        minutes = float(parts[1]) if len(parts) > 1 else 0.0
        seconds = float(parts[2]) if len(parts) > 2 else 0.0
    except ValueError:
        return None
    if abs(deg) > 180:
        return None
    value = deg + minutes / 60.0 + seconds / 3600.0
    if deg < 0:
        sign = -1.0
    return sign * abs(value)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.split(":")[-1]


def parse(packet: bytes) -> XmpData:
    """JPEG APP1 XMP 페이로드(머리표 포함 가능)를 읽는다."""
    raw = packet
    if raw.startswith(XMP_HEADER):
        raw = raw[len(XMP_HEADER):]
    data = XmpData(raw=raw)
    if not raw.strip():
        data.parsed = False
        data.error = "XMP 패킷이 비어 있습니다"
        return data
    try:
        root = ET.fromstring(raw.decode("utf-8", "replace").lstrip("\ufeff").strip("\x00"))
    except ET.ParseError as exc:
        data.parsed = False
        data.error = str(exc)
        data.fields = _fields_by_regex(raw)
        return data
    for el in root.iter():
        name = _local(el.tag)
        text = (el.text or "").strip()
        for attr, val in el.attrib.items():
            aname = _local(attr)
            if val and aname not in data.fields:
                data.fields[aname] = val.strip()
            if aname == "HasExtendedXMP" and val:
                data.extended_guid = val.strip()
        if text:
            if name in ("li", "rdf:li"):
                continue
            if name not in data.fields:
                data.fields[name] = text
        if name in ("History", "DerivedFrom", "Subject"):
            items = [t.strip() for t in el.itertext() if t.strip() and t.strip() != name]
            if items:
                data.lists[name] = items
    if data.fields.get("HasExtendedXMP"):
        data.extended_guid = data.fields["HasExtendedXMP"]
    return data


def _fields_by_regex(raw: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(rb'([A-Za-z0-9_]+:[A-Za-z0-9_]+)\s*=\s*"([^"]{1,200})"', raw):
        key = m.group(1).decode("ascii", "replace").split(":")[-1]
        out.setdefault(key, m.group(2).decode("utf-8", "replace"))
    return out


def parse_extended(payloads: list[bytes]) -> XmpData | None:
    """확장 XMP 칸들을 GUID·전체길이·오프셋대로 이어 붙여 읽는다."""
    chunks: list[tuple[int, int, bytes]] = []
    guid = b""
    total = 0
    for payload in payloads:
        if not payload.startswith(XMP_EXT_HEADER):
            continue
        body = payload[len(XMP_EXT_HEADER):]
        if len(body) < 40:
            continue
        guid = body[:32]
        total = int.from_bytes(body[32:36], "big")
        offset = int.from_bytes(body[36:40], "big")
        chunks.append((offset, total, body[40:]))
    if not chunks:
        return None
    chunks.sort(key=lambda c: c[0])
    blob = b"".join(c[2] for c in chunks)
    if total and len(blob) > total:
        blob = blob[:total]
    data = parse(blob)
    data.extended_raw = blob
    if guid:
        data.extended_guid = guid.decode("ascii", "replace")
    return data


def extended_payloads(segments_payloads: list[bytes]) -> list[bytes]:
    return [p for p in segments_payloads if p.startswith(XMP_EXT_HEADER)]
