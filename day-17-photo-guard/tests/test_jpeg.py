"""JPEG 칸 읽기·다시 쓰기 — 픽셀(tail)은 건드리지 않는다."""

from __future__ import annotations

import struct

import pytest

import photo_factory as factory

from photo_guard import jpeg as jpegmod


def minimal(segments=()):
    return factory.jpeg_with_segments(list(segments), size=(64, 48))


def test_parse_returns_soi_segments_and_tail(gps_path):
    data = gps_path.read_bytes()
    j = jpegmod.parse(data)
    labels = [s.label() for s in j.segments]
    assert labels[:4] == ["EXIF", "XMP", "IPTC", "COM"]
    assert j.tail.startswith(b"\xff\xda")
    assert j.tail.endswith(b"\xff\xd9")
    assert j.width == 900 and j.height == 1200
    assert len(j.segments) >= 10


def test_rebuild_is_byte_identical(gps_path):
    data = gps_path.read_bytes()
    j = jpegmod.parse(data)
    assert jpegmod.build(j) == data


def test_build_keep_only_named_segments(gps_path):
    j = jpegmod.parse(gps_path.read_bytes())
    out = jpegmod.build(j, keep={"JFIF"})
    j2 = jpegmod.parse(out)
    assert [s.label() for s in j2.segments] == ["JFIF", "DQT", "DQT", "SOF0",
                                               "DHT", "DHT", "DHT", "DHT", "SOS"]
    assert j2.tail == j.tail


def test_inventory_sorted_and_summed(gps_path):
    j = jpegmod.parse(gps_path.read_bytes())
    inv = j.inventory()
    sizes = [size for _, size in inv]
    assert sizes == sorted(sizes, reverse=True)
    names = dict(inv)
    assert names["EXIF"] == j.first("EXIF").size


def test_label_recognises_app_headers():
    seg = jpegmod.Segment(0xE1, jpegmod.EXIF_HEADER + b"x", 0)
    assert seg.label() == "EXIF"
    assert seg.kind() == "metadata"
    assert jpegmod.Segment(0xE1, jpegmod.XMP_HEADER + b"x", 0).label() == "XMP"
    assert jpegmod.Segment(0xE1, jpegmod.XMP_EXT_HEADER + b"x", 0).label() == "XMP-EXT"
    assert jpegmod.Segment(0xE0, jpegmod.JFIF_HEADER, 0).label() == "JFIF"
    assert jpegmod.Segment(0xE2, jpegmod.ICC_HEADER, 0).kind() == "color"
    assert jpegmod.Segment(0xEE, b"Adobe", 0).kind() == "color"
    assert jpegmod.Segment(0xED, jpegmod.PHOTOSHOP_HEADER, 0).label() == "IPTC"
    assert jpegmod.Segment(0xFE, b"hi", 0).kind() == "metadata"
    assert jpegmod.Segment(0xDB, b"q", 0).kind() == "image"


def test_unknown_app_label_falls_back_to_marker_name():
    seg = jpegmod.Segment(0xE5, b"???", 0)
    assert seg.label() == "APP5"


def test_parse_accepts_fill_bytes_before_marker():
    data = minimal()
    # SOI 뒤에 FF 채움 바이트를 넣어도 같은 마커로 읽어야 한다
    patched = data[:2] + b"\xff" + data[2:]
    j = jpegmod.parse(patched)
    assert j.width == 64


def test_parse_rejects_non_jpeg():
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)


def test_parse_rejects_short_file():
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(b"\xff\xd8")


def test_parse_rejects_missing_marker_byte():
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(b"\xff\xd8\x00\x00\x00\x00")


def test_parse_rejects_length_beyond_file():
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(b"\xff\xd8\xff\xe1\xff\xff" + b"\x00" * 4)


def test_parse_rejects_without_sos():
    body = b"\xff\xd8\xff\xd9"
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(body)


def test_parse_rejects_truncated_tail():
    data = minimal()[:-2]
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(data)


def test_parse_skips_standalone_restart_markers():
    base = minimal()
    tail_at = base.index(b"\xff\xda")
    patched = base[:tail_at] + b"\xff\xd0" + base[tail_at:]
    j = jpegmod.parse(patched)
    assert any(s.marker == 0xD0 for s in j.segments)


def test_progressive_flag():
    data = bytearray(minimal())
    idx = data.index(b"\xff\xc0")
    data[idx + 1] = 0xC2
    j = jpegmod.parse(bytes(data))
    assert j.progressive is True


def test_of_and_first_helpers(gps_path):
    j = jpegmod.parse(gps_path.read_bytes())
    assert len(j.of("DQT")) == 2
    assert j.first("EXIF").label() == "EXIF"
    assert j.first("NOPE") is None


def test_segment_size_matches_emitted_bytes(gps_path):
    j = jpegmod.parse(gps_path.read_bytes())
    seg = j.first("EXIF")
    emitted = jpegmod._emit(seg)
    assert len(emitted) == seg.size


def test_build_with_keep_none_drops_metadata(gps_path):
    j = jpegmod.parse(gps_path.read_bytes())
    out = jpegmod.build(j, keep=set())
    j2 = jpegmod.parse(out)
    assert all(s.kind() != "metadata" for s in j2.segments)
    assert j2.tail == j.tail


def test_marker_names_cover_sof_and_com():
    assert jpegmod.MARKER_NAMES[0xC0] == "SOF0"
    assert jpegmod.MARKER_NAMES[0xFE] == "COM"
    assert jpegmod.MARKER_NAMES[0xDA] == "SOS"


def test_scan_segments_returns_payload():
    seg = jpegmod.Segment(0xE1, b"payload", 0)
    assert jpegmod.scan_segments(seg) == [b"payload"]


def test_trailing_bytes_after_eoi_are_separated():
    data = factory.jpeg_with_segments([]) + b"AFCP-APPENDED-DATA"
    j = jpegmod.parse(data)
    assert j.tail.endswith(b"\xff\xd9")
    assert j.trailing == b"AFCP-APPENDED-DATA"


def test_build_drops_trailing_bytes():
    data = factory.jpeg_with_segments([]) + b"extra"
    j = jpegmod.parse(data)
    assert jpegmod.build(j) == jpegmod.build(jpegmod.parse(jpegmod.build(j)))


def test_no_eoi_is_rejected():
    base = factory.jpeg_with_segments([])
    with pytest.raises(jpegmod.JpegError):
        jpegmod.parse(base[:-2])
