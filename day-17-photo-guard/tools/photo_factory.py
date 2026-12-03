"""예제 사진을 만드는 도구 — EXIF/XMP/IPTC 를 직접 조립한다.

테스트와 `examples/` 생성이 같은 공장을 쓴다. 여기서 만드는 사진은 **가짜 정보**다
(이름 '홍길동', 좌표 37.5,126.8 …). 실제 사람·장소와 무관하고, 저장소에 개인 사진을
넣지 않기 위해서다.

TIFF 쓰기는 읽기(exif.py)와 짝을 이루는 최소 구현이다: ASCII·SHORT·LONG·RATIONAL·
UNDEFINED 만 다루고, 4바이트보다 큰 값은 데이터 영역에 둔다.
"""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

TYPE_BYTES = {2: 1, 3: 2, 4: 4, 5: 8, 7: 1}
TYPE_CODES = {"ascii": 2, "short": 3, "long": 4, "rational": 5, "undefined": 7}


def _payload(typ: str, value) -> tuple[int, int, bytes]:
    if typ == "ascii":
        raw = value.encode("utf-8") + b"\x00"
        return 2, len(raw), raw
    if typ == "short":
        vals = value if isinstance(value, (list, tuple)) else [value]
        return 3, len(vals), b"".join(struct.pack("<H", v) for v in vals)
    if typ == "long":
        vals = value if isinstance(value, (list, tuple)) else [value]
        return 4, len(vals), b"".join(struct.pack("<I", v) for v in vals)
    if typ == "rational":
        vals = value if isinstance(value, list) else [value]
        return 5, len(vals), b"".join(struct.pack("<II", n, d) for n, d in vals)
    if typ == "undefined":
        return 7, len(value), value
    raise ValueError(typ)


def _entries(spec: dict[int, tuple[str, object]]) -> list[tuple[int, int, int, bytes]]:
    out = []
    for tag, (typ, value) in spec.items():
        code, count, payload = _payload(typ, value)
        out.append((tag, code, count, payload))
    return out


def build_exif(ifd0: dict, exif: dict | None = None, gps: dict | None = None,
               thumbnail: bytes | None = None) -> bytes:
    """TIFF 헤더로 시작하는 EXIF 바이트 (Exif\\0\\0 접두사 없음)."""
    ifd0 = dict(ifd0)
    exif = dict(exif or {})
    gps = dict(gps or {})

    def ifd_size(n: int) -> int:
        return 2 + 12 * n + 4

    off0 = 8
    n0 = len(ifd0) + (1 if exif else 0) + (1 if gps else 0)
    off_exif = off0 + ifd_size(n0)
    off_gps = off_exif + (ifd_size(len(exif)) if exif else 0)
    off_data = off_gps + (ifd_size(len(gps)) if gps else 0)
    if exif:
        ifd0[0x8769] = ("long", off_exif)
    if gps:
        ifd0[0x8825] = ("long", off_gps)

    # 4바이트보다 큰 값은 데이터 영역에 차례대로 놓는다
    data = bytearray()
    offsets: dict[tuple[int, int], int] = {}
    specs = (ifd0, exif, gps)
    for idx, spec in enumerate(specs):
        for tag in sorted(spec):
            typ, value = spec[tag]
            _, _, payload = _payload(typ, value)
            if len(payload) > 4:
                offsets[(idx, tag)] = len(data)
                data.extend(payload)
                if len(data) % 2:
                    data.append(0)

    ifd1_off = off_data + len(data)
    thumb_off = ifd1_off + (ifd_size(3) if thumbnail else 0)

    out = bytearray(b"II*\x00" + struct.pack("<I", off0))

    def emit(spec: dict, idx: int, next_offset: int) -> None:
        ents = sorted(_entries(spec))
        out.extend(struct.pack("<H", len(ents)))
        for tag, code, count, payload in ents:
            if len(payload) <= 4:
                field = payload + b"\x00" * (4 - len(payload))
            else:
                field = struct.pack("<I", off_data + offsets[(idx, tag)])
            out.extend(struct.pack("<HHI", tag, code, count) + field)
        out.extend(struct.pack("<I", next_offset))

    emit(ifd0, 0, ifd1_off if thumbnail else 0)
    if exif:
        emit(exif, 1, 0)
    if gps:
        emit(gps, 2, 0)
    out.extend(data)

    if thumbnail:
        ifd1 = {
            0x0103: ("short", 6),
            0x0201: ("long", thumb_off),
            0x0202: ("long", len(thumbnail)),
        }
        ents = sorted(_entries(ifd1))
        out.extend(struct.pack("<H", len(ents)))
        for tag, code, count, payload in ents:
            out.extend(struct.pack("<HHI", tag, code, count)
                       + (payload + b"\x00" * (4 - len(payload))))
        out.extend(struct.pack("<I", 0))
        out.extend(thumbnail)
    return bytes(out)


def exif_app1(exif_bytes: bytes) -> bytes:
    return b"Exif\x00\x00" + exif_bytes


def xmp_packet(xml: str) -> bytes:
    return b"http://ns.adobe.com/xap/1.0/\x00" + xml.encode("utf-8")


def xpacket(body: str) -> str:
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description rdf:about="" xmlns:exif="http://ns.adobe.com/exif/1.0/" '
            'xmlns:tiff="http://ns.adobe.com/tiff/1.0/" '
            'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" '
            'xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" '
            'xmlns:xmpNote="http://ns.adobe.com/xmp/note/">'
            f'{body}</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>')


def iptc_app13(city="서울", sublocation="고척동", byline="홍길동",
               caption="집 앞에서 찍은 사진", keywords=("집", "가족")) -> bytes:
    def record(dataset: int, value: str) -> bytes:
        body = value.encode("utf-8")
        return b"\x1c\x02" + bytes([dataset]) + struct.pack(">H", len(body)) + body

    iim = b"\x1c\x01\x5a\x00\x03\x1b%G"  # UTF-8 표시
    iim += record(90, city) + record(92, sublocation) + record(80, byline)
    iim += record(120, caption)
    for kw in keywords:
        iim += record(25, kw)
    name = b"\x00\x00"
    resource = b"8BIM" + struct.pack(">H", 0x0404) + name + struct.pack(">I", len(iim)) + iim
    if len(iim) % 2:
        resource += b"\x00"
    return b"Photoshop 3.0\x00" + resource


def jpeg_with_segments(segments: list[tuple[int, bytes]], size=(900, 1200),
                       color=(120, 140, 160), text="PHOTO") -> bytes:
    """단색 배경 JPEG 에 APPn 칸을 SOI 바로 뒤에 끼워 넣는다."""
    buf = io.BytesIO()
    img = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([size[0] // 6, size[1] // 6, size[0] * 5 // 6, size[1] * 5 // 6],
                   fill=(30, 40, 60))
    draw.text((size[0] // 3, size[1] // 2), text, fill=(240, 240, 240))
    img.save(buf, "JPEG", quality=92)
    base = buf.getvalue()
    out = bytearray(base[:2])
    for marker, payload in segments:
        out += bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload
    out += base[2:]
    return bytes(out)


def thumbnail_jpeg(size=(180, 240), color=(200, 80, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", quality=80)
    return buf.getvalue()


def png_with_chunks(chunks: list[tuple[str, bytes]], size=(800, 600)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (90, 120, 150)).save(buf, "PNG")
    base = buf.getvalue()
    # IHDR 뒤에 끼워 넣는다
    ihdr_end = 8 + 12 + 13
    out = bytearray(base[:ihdr_end])
    for kind, body in chunks:
        out += struct.pack(">I", len(body)) + kind.encode("latin-1") + body
        out += struct.pack(">I", __import__("zlib").crc32(kind.encode("latin-1") + body) & 0xFFFFFFFF)
    out += base[ihdr_end:]
    return bytes(out)


def webp_with_chunks(chunks: list[tuple[str, bytes]], size=(800, 600)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (60, 90, 120)).save(buf, "WEBP", quality=90)
    base = bytearray(buf.getvalue())
    for fourcc, body in chunks:
        base += fourcc.encode("latin-1") + struct.pack("<I", len(body)) + body
        if len(body) % 2:
            base += b"\x00"
    struct.pack_into("<I", base, 4, len(base) - 8)
    return bytes(base)


def gps_ifd(lat=37.5, lon=126.8, alt=42.0) -> dict:
    def dms(v: float):
        deg = int(abs(v))
        minutes = int((abs(v) - deg) * 60)
        sec = (abs(v) - deg - minutes / 60) * 3600
        return [(deg, 1), (minutes, 1), (int(round(sec * 100)), 100)]

    return {
        0x0000: ("undefined", b"\x02\x03\x00\x00"),
        0x0001: ("ascii", "S" if lat < 0 else "N"),
        0x0002: ("rational", dms(lat)),
        0x0003: ("ascii", "W" if lon < 0 else "E"),
        0x0004: ("rational", dms(lon)),
        0x0005: ("undefined", b"\x00"),
        0x0006: ("rational", [(int(abs(alt) * 10), 10)]),
        0x0007: ("rational", [(6, 1), (2, 1), (3300, 100)]),
        0x0011: ("rational", [(271, 1)]),
        0x001B: ("undefined", b"ASCII\x00\x00\x00GPS"),
        0x001D: ("ascii", "2024:11:21"),
    }


def standard_ifd0() -> dict:
    return {
        0x010F: ("ascii", "Canon"),
        0x0110: ("ascii", "Canon EOS R6"),
        0x0112: ("short", 6),
        0x0131: ("ascii", "Firmware 1.2.0"),
        0x0132: ("ascii", "2024:11:21 14:02:33"),
        0x013B: ("ascii", "홍길동"),
        0x013C: ("ascii", "hong-MacBook-Pro"),
        0x8298: ("ascii", "© 홍길동"),
        0x010E: ("ascii", "우리 집 앞"),
    }


def standard_exif() -> dict:
    return {
        0x9003: ("ascii", "2024:11:21 14:02:33"),
        0x9004: ("ascii", "2024:11:21 14:02:33"),
        0x9011: ("ascii", "+09:00"),
        0x9291: ("ascii", "12"),
        0xA431: ("ascii", "SN-0421-8877"),
        0xA435: ("ascii", "LN-1123"),
        0xA430: ("ascii", "홍길동"),
        0xA420: ("ascii", "0123456789abcdef0123456789abcdef"),
        0x9286: ("undefined", b"UNICODE\x00" + "집 앞 정리".encode("utf-16-be")),
        0x927C: ("undefined", b"MAKER-INTERNAL-BLOB" * 4),
        0xA434: ("ascii", "RF24-70mm F2.8"),
    }


def make_gps_jpeg(path: str | Path, *, thumb_mode: str = "crop") -> Path:
    main_size = (900, 1200)
    if thumb_mode == "none":
        thumb = None
    elif thumb_mode == "same":
        buf = io.BytesIO()
        img = Image.new("RGB", main_size, (120, 140, 160))
        draw = ImageDraw.Draw(img)
        draw.rectangle([main_size[0] // 6, main_size[1] // 6,
                        main_size[0] * 5 // 6, main_size[1] * 5 // 6], fill=(30, 40, 60))
        draw.text((main_size[0] // 3, main_size[1] // 2), "PHOTO", fill=(240, 240, 240))
        img.resize((180, 240)).save(buf, "JPEG", quality=80)
        thumb = buf.getvalue()
    elif thumb_mode == "crop":
        thumb = thumbnail_jpeg((160, 213), (200, 80, 60))
    else:
        raise ValueError(thumb_mode)
    exif = build_exif(standard_ifd0(), standard_exif(), gps_ifd(), thumbnail=thumb)
    data = jpeg_with_segments([(0xE1, exif_app1(exif)),
                               (0xE1, xmp_packet(xpacket(
                                   '<exif:GPSLatitude>37,30.0N</exif:GPSLatitude>'
                                   '<exif:GPSLongitude>126,48.0E</exif:GPSLongitude>'
                                   '<xmp:CreatorTool>Adobe Lightroom 13.1</xmp:CreatorTool>'
                                   '<dc:creator><rdf:Seq><rdf:li>홍길동</rdf:li></rdf:Seq></dc:creator>'
                                   '<photoshop:City>서울</photoshop:City>'
                                   '<xmpMM:History><rdf:Seq><rdf:li>crs:Exposure2012</rdf:li></rdf:Seq></xmpMM:History>'))),
                               (0xED, iptc_app13()),
                               (0xFE, "원본: /Users/hong/사진/2024/우리집.jpg".encode("utf-8"))],
                              size=main_size)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def make_clean_jpeg(path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (100, 130, 170)).save(buf, "JPEG", quality=90)
    p.write_bytes(buf.getvalue())
    return p


def make_png(path: str | Path) -> Path:
    exif = build_exif({0x0110: ("ascii", "iPhone 15")},
                      {0x9003: ("ascii", "2025:01:02 09:10:11")})
    data = png_with_chunks([
        ("tEXt", b"Author\x00\xed\x99\x8d\xea\xb8\xb8\xeb\x8f\x99"),
        ("tEXt", b"Comment\x00\xec\xa7\x91\xec\x95\x9e\xea\xb0\x80"),
        ("tIME", struct.pack(">HBBBBB", 2025, 1, 2, 9, 10, 11)),
        ("eXIf", exif),
    ])
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def make_webp(path: str | Path) -> Path:
    exif = build_exif({0x0110: ("ascii", "Pixel 8")},
                      {0x9003: ("ascii", "2025:02:03 10:00:00")})
    data = webp_with_chunks([("EXIF", exif),
                             ("XMP ", xpacket('<exif:GPSLatitude>35,10.0N</exif:GPSLatitude>'
                                              '<exif:GPSLongitude>129,4.0E</exif:GPSLongitude>').encode("utf-8"))])
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def make_xmp_only_jpeg(path: str | Path) -> Path:
    data = jpeg_with_segments([(0xE1, xmp_packet(xpacket(
        '<exif:GPSLatitude>35,10.0N</exif:GPSLatitude>'
        '<exif:GPSLongitude>129,4.0E</exif:GPSLongitude>'
        '<xmp:CreatorTool>Snapseed</xmp:CreatorTool>')))])
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def make_extended_xmp_jpeg(path: str | Path) -> Path:
    body = xpacket('<exif:GPSLatitude>33,30.0N</exif:GPSLatitude>'
                   '<exif:GPSLongitude>126,30.0E</exif:GPSLongitude>').encode("utf-8")
    guid = b"0123456789abcdef0123456789abcdef"
    half = len(body) // 2
    chunks = [b"http://ns.adobe.com/xmp/extension/\x00" + guid
              + struct.pack(">I", len(body)) + struct.pack(">I", off) + part
              for off, part in ((0, body[:half]), (half, body[half:]))]
    main = xmp_packet(xpacket('<xmpNote:HasExtendedXMP>0123456789abcdef0123456789abcdef</xmpNote:HasExtendedXMP>'))
    data = jpeg_with_segments([(0xE1, main)] + [(0xE1, c) for c in chunks])
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p
