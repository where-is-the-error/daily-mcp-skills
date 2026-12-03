"""사진 한 장의 사실 — 형식 감지, 필드 목록, 사람·기기·시간."""

from __future__ import annotations

import pytest

import photo_factory as factory
from conftest import photo_stub

from photo_guard import model


def test_sniff_each_format(gps_path, png_path, webp_path):
    assert model.sniff(gps_path.read_bytes()) == "JPEG"
    assert model.sniff(png_path.read_bytes()) == "PNG"
    assert model.sniff(webp_path.read_bytes()) == "WEBP"


def test_sniff_heic_and_tiff_and_unknown():
    heic = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 20
    assert model.sniff(heic) == "HEIC"
    assert model.sniff(b"II*\x00\x08\x00\x00\x00") == "TIFF"
    assert model.sniff(b"GIF89a") == "UNKNOWN"


def test_load_jpeg(gps_photo):
    assert gps_photo.fmt == "JPEG"
    assert gps_photo.width == 900 and gps_photo.height == 1200
    assert gps_photo.megapixels() == 1.1
    assert gps_photo.field_count() > 30
    assert gps_photo.location()[2] == "EXIF"


def test_load_png(png_path):
    photo = model.load(png_path)
    assert photo.fmt == "PNG"
    assert photo.width == 800 and photo.height == 600
    assert photo.exif is not None
    assert photo.taken_at() == "2025:01:02 09:10:11"


def test_load_webp(webp_path):
    photo = model.load(webp_path)
    assert photo.fmt == "WEBP"
    assert photo.width == 800
    assert photo.location()[2] == "XMP"


def test_load_heic_is_held_with_note(tmp_path):
    path = tmp_path / "IMG_0001.HEIC"
    path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
    photo = model.load(path)
    assert photo.fmt == "HEIC"
    assert photo.field_count() == 0
    assert "HEIC" in photo.notes[0]


def test_load_tiff_reads_exif(tmp_path):
    raw = factory.build_exif(factory.standard_ifd0())
    path = tmp_path / "scan.tif"
    path.write_bytes(raw)
    photo = model.load(path)
    assert photo.fmt == "TIFF"
    assert photo.maker() == "Canon EOS R6"
    assert photo.notes


def test_missing_file(tmp_path):
    with pytest.raises(model.PhotoError):
        model.load(tmp_path / "nope.jpg")


def test_directory_is_not_a_file(tmp_path):
    with pytest.raises(model.PhotoError):
        model.load(tmp_path)


def test_empty_file(tmp_path):
    path = tmp_path / "empty.jpg"
    path.write_bytes(b"")
    with pytest.raises(model.PhotoError):
        model.load(path)


def test_unknown_format_is_rejected(tmp_path):
    path = tmp_path / "x.gif"
    path.write_bytes(b"GIF89a" + b"\x00" * 20)
    with pytest.raises(model.PhotoError):
        model.load(path)


def test_corrupt_jpeg_is_reported(tmp_path):
    path = tmp_path / "bad.jpg"
    path.write_bytes(b"\xff\xd8\xff\xe1\x00")
    with pytest.raises(model.PhotoError):
        model.load(path)


def test_maker_does_not_repeat_brand_when_model_includes_it():
    photo = photo_stub()
    from conftest import exif_from
    photo.exif = exif_from({0x010F: ("ascii", "Canon"), 0x0110: ("ascii", "Canon EOS R6")})
    assert photo.maker() == "Canon EOS R6"


def test_maker_joins_when_model_is_short():
    photo = photo_stub()
    from conftest import exif_from
    photo.exif = exif_from({0x010F: ("ascii", "Apple"), 0x0110: ("ascii", "iPhone 15")})
    assert photo.maker() == "Apple iPhone 15"


def test_serials_and_people(gps_photo):
    assert gps_photo.serials()["BodySerialNumber"] == "SN-0421-8877"
    people = gps_photo.people()
    assert people["EXIF:CameraOwnerName"] == "홍길동"
    assert "IPTC:City" in people


def test_gps_sources_lists_both_vessels(gps_photo):
    assert gps_photo.gps_sources() == ["EXIF", "XMP"]


def test_xmp_only_location_is_labelled(xmp_only_path):
    photo = model.load(xmp_only_path)
    assert photo.gps_sources() == ["XMP"]
    assert photo.location()[2] == "XMP"


def test_extended_xmp_location_is_labelled(ext_xmp_path):
    photo = model.load(ext_xmp_path)
    assert photo.gps_sources() == ["XMP-EXT"]
    assert photo.location()[2] == "XMP-EXT"


def test_taken_at_falls_back_to_digitized():
    photo = photo_stub()
    from conftest import exif_from
    photo.exif = exif_from({0x010F: ("ascii", "X")},
                           {0x9004: ("ascii", "2023:05:05 05:05:05")})
    assert photo.taken_at() == "2023:05:05 05:05:05"


def test_offset_time_falls_back_in_order():
    photo = photo_stub()
    from conftest import exif_from
    photo.exif = exif_from({0x010F: ("ascii", "X")}, {0x9010: ("ascii", "+01:00")})
    assert photo.offset_time() == "+01:00"


def test_orientation_defaults_to_one():
    photo = photo_stub()
    assert photo.orientation() == 1


def test_fields_are_capped(gps_photo):
    assert len(gps_photo.fields(limit=5)) == 5
    assert gps_photo.field_count() > 5


def test_fields_include_sources(gps_photo):
    sources = {row.source for row in gps_photo.fields(limit=200)}
    assert {"EXIF", "XMP", "IPTC"} <= sources


def test_field_row_short_truncates():
    row = model.FieldRow("EXIF", "X", "a" * 100)
    assert len(row.short(20)) == 20


def test_summary_line_has_numbers(gps_photo):
    line = gps_photo.summary_line()
    assert "JPEG" in line and "필드" in line and "위치" in line


def test_thumbnail_exposed(gps_photo):
    assert gps_photo.thumbnail()[:2] == b"\xff\xd8"


def test_png_text_is_read(png_path):
    photo = model.load(png_path)
    keys = [k for k, _ in photo.png_text]
    assert "Author" in keys and "Comment" in keys


def test_inventory_available_for_every_format(gps_photo, png_path, webp_path):
    for path in (gps_photo.path, png_path, webp_path):
        photo = model.load(path)
        assert photo.inventory()
