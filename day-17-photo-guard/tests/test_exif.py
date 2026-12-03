"""EXIF(TIFF) 읽기 — 값 타입·GPS 변환·썸네일·오류."""

from __future__ import annotations

import pytest

import photo_factory as factory
from conftest import big_endian_exif, exif_from

from photo_guard import exif as exifmod


def test_parse_standard_ifd0(gps_path):
    raw = factory.build_exif(factory.standard_ifd0(), factory.standard_exif(), factory.gps_ifd())
    ex = exifmod.parse(raw)
    assert ex.byte_order == "II"
    assert ex.str("Make") == "Canon"
    assert ex.str("Model") == "Canon EOS R6"
    assert ex.int("Orientation") == 6
    assert ex.str("Artist") == "홍길동"
    assert ex.str("Copyright").startswith("©")


def test_parse_exif_sub_ifd(gps_path):
    raw = factory.build_exif(factory.standard_ifd0(), factory.standard_exif())
    ex = exifmod.parse(raw)
    assert ex.str("DateTimeOriginal") == "2024:11:21 14:02:33"
    assert ex.str("OffsetTimeOriginal") == "+09:00"
    assert ex.str("BodySerialNumber") == "SN-0421-8877"
    assert ex.str("CameraOwnerName") == "홍길동"
    assert ex.get("MakerNote") is not None
    assert len(ex.get("MakerNote").raw) > 40


def test_gps_decimal_and_dms():
    ex = exif_from({0x010F: ("ascii", "X")}, {}, factory.gps_ifd(37.5, 126.8))
    loc = exifmod.location(ex)
    assert loc is not None
    assert round(loc.latitude, 4) == 37.5
    assert round(loc.longitude, 4) == 126.8
    assert loc.dms()[0].endswith("N")
    assert loc.dms()[1].endswith("E")
    assert loc.altitude == pytest.approx(42.0, abs=0.1)


def test_southern_and_western_hemispheres_become_negative():
    gps = factory.gps_ifd(33.86, 151.2)
    gps[0x0001] = ("ascii", "S")
    gps[0x0003] = ("ascii", "W")
    ex = exif_from({0x010F: ("ascii", "X")}, {}, gps)
    loc = exifmod.location(ex)
    assert loc.latitude < 0 and loc.longitude < 0
    assert loc.dms()[0].endswith("S")


def test_gps_altitude_below_sea_level_is_negative():
    gps = factory.gps_ifd(37.5, 126.8, alt=3.0)
    gps[0x0005] = ("undefined", b"\x01")
    ex = exif_from({0x010F: ("ascii", "X")}, {}, gps)
    assert exifmod.location(ex).altitude == pytest.approx(-3.0)


def test_gps_direction_and_times():
    ex = exif_from({0x010F: ("ascii", "X")}, {}, factory.gps_ifd())
    loc = exifmod.location(ex)
    assert loc.direction == pytest.approx(271.0)
    assert loc.date_stamp == "2024:11:21"
    assert loc.time_stamp.startswith("06:02")


def test_missing_gps_returns_none():
    ex = exif_from({0x010F: ("ascii", "X")})
    assert exifmod.location(ex) is None
    assert ex.has_gps() is False


def test_has_gps_true_when_ifd_present():
    ex = exif_from({0x010F: ("ascii", "X")}, {}, factory.gps_ifd())
    assert ex.has_gps() is True


def test_thumbnail_is_extracted_with_length():
    thumb = factory.thumbnail_jpeg()
    ex = exif_from({0x010F: ("ascii", "X")}, {}, None, thumbnail=thumb)
    assert ex.thumbnail == thumb
    assert ex.thumbnail_length == len(thumb)
    assert ex.thumbnail_mime == "image/jpeg"
    assert ex.count() >= 1


def test_no_thumbnail_returns_none():
    ex = exif_from({0x010F: ("ascii", "X")})
    assert ex.thumbnail is None


def test_user_comment_unicode_charset():
    raw = factory.build_exif({0x010F: ("ascii", "X")},
                             {0x9286: ("undefined", b"UNICODE\x00" + "집 앞".encode("utf-16-be"))})
    ex = exifmod.parse(raw)
    assert exifmod.user_comment(ex) == "집 앞"


def test_user_comment_ascii_charset():
    raw = factory.build_exif({0x010F: ("ascii", "X")},
                             {0x9286: ("undefined", b"ASCII\x00\x00\x00hello")})
    assert exifmod.user_comment(exifmod.parse(raw)) == "hello"


def test_user_comment_missing_returns_empty():
    ex = exif_from({0x010F: ("ascii", "X")})
    assert exifmod.user_comment(ex) == ""


def test_orientation_names_for_all_eight():
    names = [exifmod.orientation_name(i) for i in range(1, 9)]
    assert names[0] == "정상"
    assert "90°" in names[5]
    assert exifmod.orientation_name(99).startswith("알 수 없음")


def test_rational_accepts_tuple_list_and_plain():
    assert exifmod.rational([(3, 2)]) == 1.5
    assert exifmod.rational((1, 4)) == 0.25
    assert exifmod.rational(2.0) == 2.0
    assert exifmod.rational(None, 7.0) == 7.0
    assert exifmod.rational([(1, 0)]) == 0.0


def test_big_endian_file_is_read():
    ex = exifmod.parse(big_endian_exif())
    assert ex.byte_order == "MM"
    assert ex.str("Make") == "Canon"
    assert ex.int("Orientation") == 6


def test_parse_app1_requires_exif_header():
    with pytest.raises(exifmod.ExifError):
        exifmod.parse_app1(b"nope")


def test_parse_app1_strips_header():
    raw = factory.build_exif({0x010F: ("ascii", "Canon")})
    ex = exifmod.parse_app1(b"Exif\x00\x00" + raw)
    assert ex.str("Make") == "Canon"


def test_parse_png_exif_uses_raw_tiff():
    raw = factory.build_exif({0x010F: ("ascii", "Canon")})
    assert exifmod.parse_png_exif(raw).str("Make") == "Canon"


def test_short_data_is_rejected():
    with pytest.raises(exifmod.ExifError):
        exifmod.parse(b"II*\x00")


def test_bad_byte_order_is_rejected():
    with pytest.raises(exifmod.ExifError):
        exifmod.parse(b"ZZ\x00*\x00\x00\x00\x08")


def test_bad_magic_is_rejected():
    with pytest.raises(exifmod.ExifError):
        exifmod.parse(b"II\x00\x2b\x00\x00\x00\x08")


def test_ifd_offset_out_of_range_is_rejected():
    with pytest.raises(exifmod.ExifError):
        exifmod.parse(b"II*\x00\xff\xff\x00\x00")


def test_ifd_count_out_of_range_is_rejected():
    data = b"II*\x00\x08\x00\x00\x00" + (900).to_bytes(2, "little")
    with pytest.raises(exifmod.ExifError):
        exifmod.parse(data)


def test_pointer_to_missing_ifd_is_tolerated():
    raw = factory.build_exif({0x010F: ("ascii", "X"), 0x8769: ("long", 99999)})
    ex = exifmod.parse(raw)
    assert ex.exif.entries == {}


def test_unknown_field_type_is_kept_raw():
    # 타입 99(알 수 없음)를 가진 항목 하나만 있는 IFD
    import struct
    ifd = struct.pack("<H", 1) + struct.pack("<HHI", 0x010F, 99, 2) + b"abcd" + struct.pack("<I", 0)
    data = b"II*\x00" + struct.pack("<I", 8) + ifd
    ex = exifmod.parse(data)
    assert ex.ifd0.entries[0x010F].type == 99


def test_text_of_decodes_bytes_and_lists():
    tag = exifmod.Tag(0x010F, 2, 3, b"abc", b"abc")
    assert exifmod.text_of(tag) == "abc"
    tag2 = exifmod.Tag(0x0002, 5, 1, [(1, 2)], b"")
    assert exifmod.text_of(tag2) == "1/2"
    tag3 = exifmod.Tag(0x0100, 3, 2, [3, 4], b"")
    assert exifmod.text_of(tag3) == "3, 4"


def test_tag_name_falls_back_to_hex():
    assert exifmod.Tag(0x9999, 3, 1, [1]).name.startswith("Tag(")


def test_as_dict_and_all_tags():
    ex = exif_from({0x010F: ("ascii", "X")}, {0x9003: ("ascii", "2024:01:01 00:00:00")},
                   factory.gps_ifd())
    d = ex.ifd0.as_dict()
    assert "Make" in d
    names = [name for _, name, _ in ex.all_tags()]
    assert "DateTimeOriginal" in names
    assert "GPSLatitude" in names
