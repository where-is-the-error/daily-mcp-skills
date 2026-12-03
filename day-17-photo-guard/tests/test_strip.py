"""지우기 — 계획, 새 파일, 다시 재기. 원본은 절대 덮지 않는다."""

from __future__ import annotations

import io
import struct

import photo_factory as factory
import pytest

from photo_guard import jpeg as jpegmod
from photo_guard import model, pixels, strip


def test_plan_lists_metadata_and_keeps(gps_photo):
    p = strip.plan(gps_photo)
    names = [a.what for a in p.actions]
    assert names[:4] == ["EXIF", "XMP", "IPTC", "COM"]
    assert "JFIF" in p.keeps
    assert p.reencode is True
    assert p.total_bytes > 3000


def test_plan_only_exif(gps_photo):
    p = strip.plan(gps_photo, only="exif")
    assert [a.what for a in p.actions] == ["EXIF"]
    assert p.reencode is True


def test_plan_reports_nothing_to_remove(clean_path):
    p = strip.plan(model.load(clean_path))
    assert p.actions == []
    assert p.total_bytes == 0


def test_plan_keeps_icc_when_asked():
    icc = b"ICC_PROFILE\x00\x01\x01" + b"icc-data" * 10
    data = factory.jpeg_with_segments([(0xE2, icc)])
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "icc.jpg"
        path.write_bytes(data)
        photo = model.load(path)
        assert "ICC" in strip.plan(photo, keep_icc=True).keeps
        assert "ICC" in [a.what for a in strip.plan(photo, keep_icc=False).actions]


def test_apply_lossless_keeps_pixels_exact(gps_photo, tmp_path):
    out = tmp_path / "clean.jpg"
    result = strip.apply(gps_photo, out, repair_orientation=False)
    assert out.exists()
    assert result.pixel_same is True
    assert result.after.field_count() == 0
    before = pixels.decode(gps_photo.data)
    after = pixels.decode(out.read_bytes())
    assert (before == after).all()


def test_apply_repairs_orientation(gps_photo, tmp_path):
    out = tmp_path / "upright.jpg"
    result = strip.apply(gps_photo, out)
    after = model.load(out)
    assert result.reencoded is True
    assert after.width == 1200 and after.height == 900
    assert after.orientation() == 1
    diff = pixels.compare_oriented(gps_photo, out.read_bytes())
    assert diff.mean_abs <= 1.0


def test_apply_without_orientation_marks_upright_lost(gps_photo, tmp_path):
    out = tmp_path / "sideways.jpg"
    result = strip.apply(gps_photo, out, repair_orientation=False)
    assert result.upright_lost is True


def test_apply_keeps_source_unchanged(gps_photo, tmp_path):
    before = gps_photo.data
    strip.apply(gps_photo, tmp_path / "x.jpg")
    assert gps_photo.path and open(gps_photo.path, "rb").read() == before


def test_apply_refuses_same_path(gps_photo):
    with pytest.raises(model.PhotoError):
        strip.apply(gps_photo, gps_photo.path)


def test_apply_refuses_existing_file(gps_photo, tmp_path):
    out = tmp_path / "exists.jpg"
    out.write_bytes(b"x")
    with pytest.raises(model.PhotoError):
        strip.apply(gps_photo, out)


def test_apply_exif_only_leaves_xmp_gps(gps_photo, tmp_path):
    out = tmp_path / "exif-only.jpg"
    strip.apply(gps_photo, out, only="exif", repair_orientation=False)
    after = model.load(out)
    assert after.gps_sources() == ["XMP"]
    assert after.location()[2] == "XMP"


def test_apply_removes_extended_xmp(ext_xmp_path, tmp_path):
    out = tmp_path / "no-ext.jpg"
    strip.apply(model.load(ext_xmp_path), out, repair_orientation=False)
    after = model.load(out)
    assert after.field_count() == 0


def test_apply_png(png_path, tmp_path):
    out = tmp_path / "clean.png"
    result = strip.apply(model.load(png_path), out)
    assert result.after.field_count() == 0
    assert result.pixel_same is True


def test_apply_webp(webp_path, tmp_path):
    out = tmp_path / "clean.webp"
    result = strip.apply(model.load(webp_path), out)
    assert result.after.field_count() == 0
    assert result.after.webp.of("EXIF") == []


def test_apply_unsupported_format(tmp_path):
    path = tmp_path / "x.heic"
    path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40)
    with pytest.raises(model.PhotoError):
        strip.apply(model.load(path), tmp_path / "out.heic")


def test_compare_reports_deltas(gps_photo, tmp_path):
    out = tmp_path / "c.jpg"
    strip.apply(gps_photo, out)
    after = model.load(out)
    d = strip.compare_photos(gps_photo, after)
    assert d["before_score"] == 0 and d["after_score"] == 100
    assert d["before_counts"]["block"] > 0 and d["after_counts"]["block"] == 0
    assert d["gps_before"] == ["EXIF", "XMP"] and d["gps_after"] == []
    assert d["before_fields"] > d["after_fields"]
    assert "gps-exif" in d["lost_rules"]
    assert d["new_rules"] == ["no-metadata"]


def test_compare_detects_upright_loss(gps_photo, tmp_path):
    out = tmp_path / "side.jpg"
    strip.apply(gps_photo, out, repair_orientation=False)
    d = strip.compare_photos(gps_photo, model.load(out))
    assert d["upright_lost"] is True
    assert d["orientation_before"] == 6


def test_strip_result_lines_include_sizes(gps_photo, tmp_path):
    result = strip.apply(gps_photo, tmp_path / "r.jpg")
    text = "\n".join(result.lines())
    assert "저장:" in text and "크기" in text and "메타데이터" in text


def test_strip_result_flags_growth(gps_photo, tmp_path):
    result = strip.apply(gps_photo, tmp_path / "g.jpg")
    assert result.written > result.before.size
    assert "재인코딩으로 +" in "\n".join(result.lines())


def test_pixels_compare_reports_shape_mismatch():
    a = factory.jpeg_with_segments([], size=(40, 30))
    b = factory.jpeg_with_segments([], size=(30, 40))
    diff = pixels.compare(a, b)
    assert diff.same is False
    assert diff.shape_before != diff.shape_after


def test_transpose_accepts_all_orientations():
    data = factory.jpeg_with_segments([], size=(40, 30))
    for orientation in range(1, 9):
        out = pixels.transpose(data, orientation)
        assert out[:2] == b"\xff\xd8"


def test_pixels_error_on_garbage():
    with pytest.raises(pixels.PixelError):
        pixels.decode(b"not an image")


def test_removed_bytes_counts_metadata_only(gps_photo, tmp_path):
    result = strip.apply(gps_photo, tmp_path / "m.jpg")
    assert result.removed_bytes == sum(a.bytes for a in result.removed)
