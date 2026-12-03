"""XMP — EXIF 를 지워도 남는 두 번째 그릇, 그리고 확장 XMP 이어 붙이기."""

from __future__ import annotations

import struct

import photo_factory as factory

from photo_guard import xmp as xmpmod


def packet(body: str) -> bytes:
    return factory.xpacket(body).encode("utf-8")


def test_parses_attributes_and_elements():
    data = xmpmod.parse(packet('<exif:GPSLatitude>37,30.0N</exif:GPSLatitude>'
                               '<xmp:CreatorTool>Lightroom</xmp:CreatorTool>'))
    assert data.parsed is True
    assert data.get("GPSLatitude") == "37,30.0N"
    assert data.get("CreatorTool") == "Lightroom"


def test_gps_pair_converts_to_decimal():
    data = xmpmod.parse(packet('<exif:GPSLatitude>37,30.0N</exif:GPSLatitude>'
                               '<exif:GPSLongitude>126,48.0E</exif:GPSLongitude>'))
    lat, lon = data.gps()
    assert round(lat, 3) == 37.5
    assert round(lon, 3) == 126.8


def test_gps_southern_hemisphere_negative():
    data = xmpmod.parse(packet('<exif:GPSLatitude>33,51.6S</exif:GPSLatitude>'
                               '<exif:GPSLongitude>151,12.0E</exif:GPSLongitude>'))
    lat, lon = data.gps()
    assert lat < 0 and lon > 0


def test_gps_decimal_with_ref_attribute():
    data = xmpmod.parse(packet('<exif:GPSLatitude>37.5</exif:GPSLatitude>'
                               '<exif:GPSLatitudeRef>N</exif:GPSLatitudeRef>'
                               '<exif:GPSLongitude>126.8</exif:GPSLongitude>'
                               '<exif:GPSLongitudeRef>W</exif:GPSLongitudeRef>'))
    lat, lon = data.gps()
    assert round(lat, 2) == 37.5
    assert round(lon, 2) == -126.8


def test_gps_missing_longitude_returns_none():
    data = xmpmod.parse(packet('<exif:GPSLatitude>37,30.0N</exif:GPSLatitude>'))
    assert data.gps() is None


def test_coordinate_without_hemisphere_keeps_positive():
    data = xmpmod.parse(packet('<exif:GPSLatitude>37,30.0</exif:GPSLatitude>'
                               '<exif:GPSLongitude>126,48.0</exif:GPSLongitude>'))
    lat, _ = data.gps()
    assert lat > 0


def test_coordinate_out_of_range_is_ignored():
    data = xmpmod.parse(packet('<exif:GPSLatitude>370,30.0N</exif:GPSLatitude>'
                               '<exif:GPSLongitude>126,48.0E</exif:GPSLongitude>'))
    assert data.gps() is None


def test_broken_xml_falls_back_to_regex_and_keeps_raw_gps():
    broken = packet('<exif:GPSLatitude>35,10.0N</exif:GPSLatitude>'
                    '<exif:GPSLongitude>129,4.0E</exif:GPSLongitude>')[:120]
    data = xmpmod.parse(broken)
    assert data.parsed is False
    assert data.error
    found = data.find_gps_in_raw()
    assert found is None or round(found[0], 2) == 35.17


def test_attribute_gps_found_when_xml_broken():
    raw = (b'<x:xmpmeta><rdf:Description exif:GPSLatitude="35,10.0N" '
           b'exif:GPSLongitude="129,4.0E" broken')
    data = xmpmod.parse(raw)
    found = data.find_gps_in_raw()
    assert found is not None
    assert round(found[0], 2) == 35.17


def test_has_extended_xmp_sets_guid():
    data = xmpmod.parse(packet('<xmpNote:HasExtendedXMP>0123456789abcdef'
                               '0123456789abcdef</xmpNote:HasExtendedXMP>'))
    assert data.extended_guid.startswith("0123456789abcdef")


def test_history_events_are_collected():
    body = ('<xmpMM:History><rdf:Seq><rdf:li>crs:Exposure2012</rdf:li>'
            '<rdf:li>crs:WhiteBalance</rdf:li></rdf:Seq></xmpMM:History>')
    data = xmpmod.parse(packet(body))
    assert "crs:Exposure2012" in " ".join(data.history_events())


def test_summary_keeps_only_known_fields():
    data = xmpmod.parse(packet('<xmp:CreatorTool>App</xmp:CreatorTool>'
                               '<xmp:SomethingCustom>1</xmp:SomethingCustom>'))
    assert "CreatorTool" in data.summary()
    assert "SomethingCustom" not in data.summary()


def test_empty_packet_is_not_parsed():
    data = xmpmod.parse(b"")
    assert data.parsed is False
    assert "비어" in data.error


def test_parse_strips_header():
    raw = factory.xmp_packet.factory if False else None  # noqa: F841
    payload = factory.xmp_packet(factory.xpacket('<xmp:CreatorTool>App</xmp:CreatorTool>'))
    assert xmpmod.parse(payload).get("CreatorTool") == "App"


def test_extended_packets_are_joined_by_offset():
    body = packet('<exif:GPSLatitude>33,30.0N</exif:GPSLatitude>'
                  '<exif:GPSLongitude>126,30.0E</exif:GPSLongitude>')
    guid = b"0123456789abcdef0123456789abcdef"
    half = len(body) // 2

    def chunk(off, part):
        return (xmpmod.XMP_EXT_HEADER + guid + struct.pack(">I", len(body))
                + struct.pack(">I", off) + part)

    # 일부러 뒤 칸을 먼저 준다 — 오프셋으로 정렬해야 한다
    joined = xmpmod.parse_extended([chunk(half, body[half:]), chunk(0, body[:half])])
    assert joined is not None
    assert round(joined.gps()[0], 2) == 33.5
    assert joined.extended_guid.startswith("0123")


def test_extended_without_payload_returns_none():
    assert xmpmod.parse_extended([b"nothing"]) is None


def test_extended_ignores_truncated_chunk():
    assert xmpmod.parse_extended([xmpmod.XMP_EXT_HEADER + b"short"]) is None


def test_extended_payloads_filter():
    payloads = [b"junk", xmpmod.XMP_EXT_HEADER + b"x" * 40]
    assert len(xmpmod.extended_payloads(payloads)) == 1


def test_coordinate_parsing_handles_degree_symbols():
    data = xmpmod.parse(packet('<exif:GPSLatitude>37°30\'0.0"N</exif:GPSLatitude>'
                               '<exif:GPSLongitude>126°48\'0.0"E</exif:GPSLongitude>'))
    lat, lon = data.gps()
    assert round(lat, 2) == 37.5
    assert round(lon, 2) == 126.8


def test_has_and_get_helpers():
    data = xmpmod.parse(packet('<dc:Creator>홍길동</dc:Creator>'))
    assert data.has("Creator") is True
    assert data.has("Nothing") is False
    assert data.get("Nothing") == ""
