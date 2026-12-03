"""규칙 48종 — 각각 걸리는 때와 '문제 아닌 때'를 함께 시험한다."""

from __future__ import annotations

import io
import struct
import time

import photo_factory as factory
import pytest
from conftest import exif_from, photo_stub
from PIL import Image

from photo_guard import model, rules


def ids(photo) -> set[str]:
    return {f.rule.id for f in rules.evaluate(photo)}


def find(photo, rid: str):
    return [f for f in rules.evaluate(photo) if f.rule.id == rid]


# ── 카탈로그 자체 ────────────────────────────────────────────────────────
def test_catalog_size_and_unique_ids():
    assert len(rules.CATALOG) == 48
    assert len({r.id for r in rules.CATALOG}) == 48


def test_every_rule_has_lesson_fine_when_and_fix():
    for rule in rules.CATALOG:
        assert rule.lesson.strip(), rule.id
        assert rule.fine_when.strip(), rule.id
        assert rule.fix.strip(), rule.id
        assert rule.severity in ("block", "warn", "info")


def test_catalog_rows_are_serialisable():
    rows = rules.catalog_rows()
    assert len(rows) == 48
    assert rows[0]["id"] == "gps-exif"
    assert isinstance(rows[0]["keep"], bool)


def test_domains_cover_every_rule():
    domains = {r.domain for r in rules.CATALOG}
    assert domains == set(rules.DOMAINS)


# ── 위치 ────────────────────────────────────────────────────────────────
def test_gps_exif_triggers(gps_photo):
    found = find(gps_photo, "gps-exif")
    assert found and found[0].severity == "block"
    assert "37.500000" in found[0].detail
    assert "N" in found[0].sample


def test_gps_exif_absent_on_clean(clean_path):
    assert "gps-exif" not in ids(model.load(clean_path))


def test_gps_xmp_triggers_on_xmp_only(xmp_only_path):
    photo = model.load(xmp_only_path)
    assert "gps-xmp" in ids(photo)
    assert "gps-exif" not in ids(photo)


def test_gps_extended_xmp_triggers(ext_xmp_path):
    photo = model.load(ext_xmp_path)
    assert "gps-extended-xmp" in ids(photo)
    assert "gps-xmp" not in ids(photo)


def test_gps_both_when_two_vessels(gps_photo):
    found = find(gps_photo, "gps-both")
    assert found and "EXIF" in found[0].detail and "XMP" in found[0].detail


def test_gps_both_absent_with_single_vessel(xmp_only_path):
    assert "gps-both" not in ids(model.load(xmp_only_path))


def test_gps_altitude_triggers_above_sea_level(gps_photo):
    assert "gps-altitude" in ids(gps_photo)


def test_gps_altitude_fine_when_zero():
    photo = photo_stub()
    photo.exif = exif_from({0x010F: ("ascii", "X")}, {}, factory.gps_ifd(37.5, 126.8, alt=0.0))
    assert "gps-altitude" not in ids(photo)


def test_gps_direction_triggers(gps_photo):
    assert "gps-direction" in ids(gps_photo)


def test_gps_direction_absent_without_value():
    gps = factory.gps_ifd()
    gps.pop(0x0011)
    photo = photo_stub()
    photo.exif = exif_from({0x010F: ("ascii", "X")}, {}, gps)
    assert "gps-direction" not in ids(photo)


def test_gps_timestamp_triggers(gps_photo):
    assert "gps-timestamp" in ids(gps_photo)


def test_gps_precision_triggers_on_hundredths():
    photo = photo_stub()
    photo.exif = exif_from({0x010F: ("ascii", "X")}, {}, factory.gps_ifd())
    found = find(photo, "gps-precision")
    assert found and "분모 100" in found[0].detail


def test_gps_precision_fine_when_whole_degrees():
    gps = factory.gps_ifd(37.0, 126.0)
    gps[0x0002] = ("rational", [(37, 1), (0, 1), (0, 1)])
    photo = photo_stub()
    photo.exif = exif_from({0x010F: ("ascii", "X")}, {}, gps)
    assert "gps-precision" not in ids(photo)


def test_gps_processing_method_is_decoded():
    photo = photo_stub()
    gps = factory.gps_ifd()
    gps[0x001B] = ("undefined", b"ASCII\x00\x00\x00GPS")
    photo.exif = exif_from({0x010F: ("ascii", "X")}, {}, gps)
    found = find(photo, "gps-processing")
    assert found and "\\x00" not in found[0].detail


def test_location_iptc_triggers(gps_photo):
    found = find(gps_photo, "location-iptc")
    assert found and "서울" in found[0].detail


def test_location_iptc_falls_back_to_xmp():
    photo = photo_stub()
    photo.xmp = __import__("photo_guard.xmp", fromlist=["x"]).parse(
        factory.xpacket("<photoshop:City>부산</photoshop:City>").encode())
    assert "location-iptc" in ids(photo)


# ── 사람 ────────────────────────────────────────────────────────────────
def test_owner_name_triggers(gps_photo):
    found = find(gps_photo, "owner-name")
    assert found and "홍길동" in found[0].detail


def test_owner_name_from_xmp_only():
    photo = photo_stub()
    photo.xmp = __import__("photo_guard.xmp", fromlist=["x"]).parse(
        factory.xpacket("<xmp:OwnerName>김철수</xmp:OwnerName>").encode())
    assert "owner-name" in ids(photo)


def test_artist_copyright_triggers(gps_photo):
    assert "artist-copyright" in ids(gps_photo)


def test_artist_copyright_fine_when_empty(clean_path):
    assert "artist-copyright" not in ids(model.load(clean_path))


def test_iptc_byline_triggers(gps_photo):
    assert "iptc-byline" in ids(gps_photo)


def test_caption_text_triggers_from_iptc(gps_photo):
    found = find(gps_photo, "caption-text")
    assert found and "집 앞" in found[0].detail


def test_user_comment_triggers(gps_photo):
    found = find(gps_photo, "user-comment")
    assert found and "집 앞 정리" in found[0].detail


def test_keywords_trigger(gps_photo):
    found = find(gps_photo, "keywords")
    assert found and "가족" in found[0].detail


def test_keywords_absent_when_none():
    photo = photo_stub()
    photo.iptc = __import__("photo_guard.iptc", fromlist=["x"]).parse_app13(
        factory.iptc_app13(keywords=()))
    assert "keywords" not in ids(photo)


# ── 기기 ────────────────────────────────────────────────────────────────
def test_serial_number_triggers(gps_photo):
    found = find(gps_photo, "serial-number")
    assert found and "SN-0421-8877" in found[0].detail


def test_image_unique_id_triggers(gps_photo):
    assert "image-unique-id" in ids(gps_photo)


def test_device_model_triggers(gps_photo):
    found = find(gps_photo, "device-model")
    assert found and "Canon EOS R6" in found[0].detail


def test_device_software_triggers(gps_photo):
    found = find(gps_photo, "device-software")
    assert found and "Firmware" in found[0].detail


def test_host_computer_triggers(gps_photo):
    found = find(gps_photo, "host-computer")
    assert found and "MacBook" in found[0].detail


def test_maker_notes_triggers(gps_photo):
    found = find(gps_photo, "maker-notes")
    assert found and "B" in found[0].detail


def test_maker_notes_absent_without_tag():
    photo = photo_stub()
    photo.exif = exif_from({0x010F: ("ascii", "X")})
    assert "maker-notes" not in ids(photo)


# ── 시간 ────────────────────────────────────────────────────────────────
def test_taken_at_triggers(gps_photo):
    found = find(gps_photo, "taken-at")
    assert found and "2024:11:21" in found[0].detail


def test_time_with_offset_triggers(gps_photo):
    assert "time-with-offset" in ids(gps_photo)


def test_time_mismatch_fires_when_file_is_much_newer(gps_photo):
    assert "time-mismatch" in ids(gps_photo)


def test_time_mismatch_fine_when_close():
    photo = photo_stub()
    photo.exif = exif_from({0x010F: ("ascii", "X")},
                           {0x9003: ("ascii", "2026:12:02 10:00:00")})
    photo.mtime = time.time()
    assert "time-mismatch" not in ids(photo)


def test_gps_time_utc_triggers(gps_photo):
    assert "gps-time-utc" in ids(gps_photo)


# ── 사본 ────────────────────────────────────────────────────────────────
def test_thumbnail_present_triggers(gps_photo):
    found = find(gps_photo, "thumbnail-present")
    assert found and "B" in found[0].detail


def test_thumbnail_absent_without_ifd1(no_thumb_path):
    assert "thumbnail-present" not in ids(model.load(no_thumb_path))


def test_thumbnail_differs_when_cropped(gps_photo):
    found = find(gps_photo, "thumbnail-differs")
    assert found and "다른 장면" in found[0].detail


def test_thumbnail_differs_absent_when_same_scene(same_thumb_path):
    photo = model.load(same_thumb_path)
    assert "thumbnail-present" in ids(photo)
    assert "thumbnail-differs" not in ids(photo)


def test_thumbnail_large_fires_over_64kb(tmp_path):
    import os
    noise = Image.frombytes("RGB", (200, 200), os.urandom(200 * 200 * 3))
    buf = io.BytesIO()
    noise.save(buf, "JPEG", quality=90)
    big = buf.getvalue()
    if len(big) >= 60_000:
        buf = io.BytesIO()
        noise.save(buf, "JPEG", quality=70)
        big = buf.getvalue()
    assert 32_000 < len(big) < 60_000
    raw = factory.build_exif(factory.standard_ifd0(), {}, factory.gps_ifd(), thumbnail=big)
    data = factory.jpeg_with_segments([(0xE1, factory.exif_app1(raw))])
    path = tmp_path / "big-thumb.jpg"
    path.write_bytes(data)
    photo = model.load(path)
    assert "thumbnail-large" in ids(photo)


def test_png_exif_triggers(png_path):
    assert "png-exif" in ids(model.load(png_path))


def test_png_exif_absent_on_jpeg(gps_photo):
    assert "png-exif" not in ids(gps_photo)


# ── 편집 ────────────────────────────────────────────────────────────────
def test_edit_history_triggers(gps_photo):
    found = find(gps_photo, "edit-history")
    assert found and "Exposure2012" in found[0].detail


def test_creator_tool_triggers(gps_photo):
    found = find(gps_photo, "creator-tool")
    assert found and "Lightroom" in found[0].detail


def test_xmp_extended_triggers(ext_xmp_path):
    assert "xmp-extended" in ids(model.load(ext_xmp_path))


def test_xmp_unparsed_triggers_when_broken():
    photo = photo_stub()
    xmp_mod = __import__("photo_guard.xmp", fromlist=["x"])
    photo.xmp = xmp_mod.parse(b"<broken")
    assert "xmp-unparsed" in ids(photo)


def test_exif_unparsed_triggers_on_broken_exif(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(factory.jpeg_with_segments([(0xE1, b"Exif\x00\x00II*\x00\xff\xff\xff\xff")]))
    photo = model.load(path)
    assert photo.exif is None and photo.exif_error
    assert "exif-unparsed" in ids(photo)


def test_jpeg_comment_triggers(gps_photo):
    found = find(gps_photo, "jpeg-comment")
    assert found and "우리집" in found[0].detail


def test_app12_ducky_triggers():
    data = factory.jpeg_with_segments([(0xEC, b"Ducky\x00\x01")])
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "ducky.jpg"
        path.write_bytes(data)
        photo = model.load(path)
        assert "app12-ducky" in ids(photo)


# ── 형식·색 ─────────────────────────────────────────────────────────────
def test_orientation_rule_triggers(gps_photo):
    found = find(gps_photo, "orientation-not-normal")
    assert found and "Orientation=6" in found[0].detail


def test_orientation_rule_fine_when_normal(clean_path):
    assert "orientation-not-normal" not in ids(model.load(clean_path))


def test_icc_profile_is_reported_and_kept():
    icc = b"ICC_PROFILE\x00" + b"\x01\x01" + b"fake-icc-profile"
    data = factory.jpeg_with_segments([(0xE2, icc)])
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "icc.jpg"
        path.write_bytes(data)
        photo = model.load(path)
        assert photo.icc is True
        found = find(photo, "icc-profile")
        assert found and found[0].rule.keep is True


def test_adobe_app14_rule():
    data = factory.jpeg_with_segments([(0xEE, b"Adobe\x00\x64\x00\x00\x00\x00\x00")])
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "adobe.jpg"
        path.write_bytes(data)
        photo = model.load(path)
        assert photo.adobe is True
        assert find(photo, "adobe-app14")[0].rule.keep is True


def test_metadata_heavy_triggers(gps_photo):
    assert "metadata-heavy" in ids(gps_photo)


def test_metadata_heavy_fine_on_clean(clean_path):
    assert "metadata-heavy" not in ids(model.load(clean_path))


def test_png_time_triggers(png_path):
    assert "png-time" in ids(model.load(png_path))


def test_png_text_triggers(png_path):
    found = find(model.load(png_path), "png-text")
    assert found and "Author" in found[0].detail


def test_webp_metadata_triggers(webp_path):
    found = find(model.load(webp_path), "webp-metadata")
    assert found and "EXIF" in found[0].detail


def test_filename_hint_triggers(png_path):
    assert "filename-hint" in ids(model.load(png_path))


def test_filename_hint_fine_for_plain_name(tmp_path):
    path = tmp_path / "garden.jpg"
    path.write_bytes(factory.jpeg_with_segments([]))
    assert "filename-hint" not in ids(model.load(path))


def test_unsupported_format_heic(tmp_path):
    path = tmp_path / "IMG_1.HEIC"
    path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
    photo = model.load(path)
    assert "unsupported-format" in ids(photo)


def test_no_metadata_on_clean(clean_path):
    assert "no-metadata" in ids(model.load(clean_path))


def test_no_metadata_absent_on_gps(gps_photo):
    assert "no-metadata" not in ids(gps_photo)


# ── 정렬·표본 ───────────────────────────────────────────────────────────
def test_findings_sorted_block_first(gps_photo):
    findings = rules.evaluate(gps_photo)
    severities = [f.severity for f in findings]
    assert severities == sorted(severities, key=lambda s: {"block": 0, "warn": 1, "info": 2}[s])


def test_findings_carry_rule_objects(gps_photo):
    finding = rules.evaluate(gps_photo)[0]
    assert finding.rule.id in {r.id for r in rules.CATALOG}
    assert finding.where and finding.detail


def test_trailing_data_rule(tmp_path):
    data = factory.jpeg_with_segments([]) + b"AFCP\x00\x00\x00\x10appended"
    path = tmp_path / "afcp.jpg"
    path.write_bytes(data)
    photo = model.load(path)
    found = find(photo, "trailing-data")
    assert found and "B" in found[0].detail


def test_trailing_data_absent_on_normal(gps_photo):
    assert "trailing-data" not in ids(gps_photo)


def test_rotated_thumbnail_is_still_the_same_scene(tmp_path):
    import io
    from PIL import Image
    base = factory.jpeg_with_segments([], size=(300, 200))
    with Image.open(io.BytesIO(base)) as img:
        thumb = io.BytesIO()
        img.rotate(90, expand=True).resize((100, 150)).save(thumb, "JPEG", quality=85)
    raw = factory.build_exif(factory.standard_ifd0(), {}, factory.gps_ifd(),
                             thumbnail=thumb.getvalue())
    data = base[:2] + b"\xff\xe1" + struct.pack(">H", len(factory.exif_app1(raw)) + 2) \
        + factory.exif_app1(raw) + base[2:]
    path = tmp_path / "rot-thumb.jpg"
    path.write_bytes(data)
    photo = model.load(path)
    assert "thumbnail-present" in ids(photo)
    assert "thumbnail-differs" not in ids(photo)
