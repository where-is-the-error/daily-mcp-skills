"""보고서 — 화면에 붙일 수 있는 글, 숫자는 재서 넣는다."""

from __future__ import annotations

from conftest import photo_stub

from photo_guard import model, report, strip
from photo_guard.audit import audit


def test_header_has_numbers(gps_photo):
    text = report.header(gps_photo)
    assert "home-gps.jpg" in text
    assert "900×1200" in text
    assert "메타데이터 필드" in text
    assert "37.50000" in text
    assert "Canon EOS R6" in text


def test_render_audit_sections(gps_photo):
    text = report.render_audit(audit(gps_photo))
    assert "점수 0/100" in text
    assert "판정 보류" in text
    assert "[막음]" in text and "[주의]" in text and "[참고]" in text
    assert "→" in text  # 왜 문제인가
    assert "고치기" not in text  # fix 는 괄호 안에만
    assert "지웁니다" in text


def test_render_audit_block_only(gps_photo):
    text = report.render_audit(audit(gps_photo), severity="block")
    assert "gps-exif" in text
    assert "[참고]" not in text


def test_render_audit_warn_level_includes_blocks(png_path):
    text = report.render_audit(audit(model.load(png_path)), severity="warn")
    assert "png-text" in text
    assert "[참고]" not in text


def test_render_audit_clean_message(clean_path):
    text = report.render_audit(audit(model.load(clean_path)))
    assert "[참고]" in text
    assert "no-metadata" in text


def test_render_audit_limit(gps_photo):
    text = report.render_audit(audit(gps_photo), severity="info", limit=1)
    assert "건 더" in text


def test_render_audit_no_findings_branch():
    class FakeAudit:
        photo = photo_stub()
        score = 100
        verdict = "통과"
        findings = []

        def counts(self):
            return {"block": 0, "warn": 0, "info": 0}

        def by_domain(self):
            return []

    assert "걸린 규칙이 없습니다" in report.render_audit(FakeAudit())


def test_limits_are_always_shown(gps_photo):
    text = report.render_audit(audit(gps_photo))
    assert "HEIC" in text
    assert "OCR" in text
    assert "MakerNote" in text


def test_render_fields(gps_photo):
    text = report.render_fields(gps_photo, limit=5)
    assert "EXIF" in text
    assert "=" in text
    assert len([ln for ln in text.splitlines() if " = " in ln]) == 5


def test_render_fields_empty(clean_path):
    text = report.render_fields(model.load(clean_path))
    assert "메타데이터 필드가 없습니다" in text


def test_render_location(gps_photo):
    text = report.render_location(gps_photo)
    assert "37.500000" in text
    assert "N" in text and "E" in text
    assert "고도 42.0m" in text
    assert "방향 271°" in text
    assert "지도 링크를 만들지 않습니다" in text


def test_render_location_missing(clean_path):
    assert "위경도가 없습니다" in report.render_location(model.load(clean_path))


def test_render_location_xmp_only(xmp_only_path):
    text = report.render_location(model.load(xmp_only_path))
    assert "XMP 에만" in text


def test_render_device(gps_photo):
    text = report.render_device(gps_photo)
    assert "SN-0421-8877" in text
    assert "MakerNote" in text
    assert "해석하지 않음" in text


def test_render_device_empty(clean_path):
    assert "기기 정보가 없습니다" in report.render_device(model.load(clean_path))


def test_render_thumbnail_differs(gps_photo):
    text = report.render_thumbnail(gps_photo)
    assert "다른 장면" in text
    assert "자르거나 가린 뒤에도" in text


def test_render_thumbnail_same(same_thumb_path):
    text = report.render_thumbnail(model.load(same_thumb_path))
    assert "같은 장면" in text


def test_render_thumbnail_absent(no_thumb_path):
    assert "썸네일이 없습니다" in report.render_thumbnail(model.load(no_thumb_path))


def test_render_plan(gps_photo):
    text = report.render_plan(strip.plan(gps_photo))
    assert "· EXIF 1개" in text
    assert "남김" in text
    assert "다시 인코딩" in text
    assert "원본은 그대로" in text


def test_render_plan_exif_only_mode(gps_photo):
    text = report.render_plan(strip.plan(gps_photo, only="exif"))
    assert "EXIF 만 지우기" in text


def test_render_strip(gps_photo, tmp_path):
    result = strip.apply(gps_photo, tmp_path / "s.jpg")
    text = report.render_strip(result)
    assert "전 → 후" in text
    assert "점수 0 → 100" in text
    assert "막음 6 → 0" in text
    assert "위경도 있음 → 없음" in text


def test_render_strip_upright_warning(gps_photo, tmp_path):
    result = strip.apply(gps_photo, tmp_path / "u.jpg", repair_orientation=False)
    assert "사진이 눕습니다" in report.render_strip(result)


def test_severity_labels():
    assert report.SEV_LABEL == {"block": "막음", "warn": "주의", "info": "참고"}


def test_report_never_says_the_photo_is_clean_without_checking(clean_path):
    text = report.render_audit(audit(model.load(clean_path)))
    assert "판정 통과" in text
    assert "하지 않는 것" in text
