"""개인정보 — 형태 탐지와 가리기."""

from __future__ import annotations

import pytest
from conftest import make_docx, paragraph, rule_ids

from docx_guard import pii
from docx_guard.package import load


@pytest.mark.parametrize("text,kind", [
    ("900101-1234567", "rrn"),
    ("010-3156-8044", "phone"),
    ("01031568044", "phone"),
    ("02-123-4567", "landline"),
    ("gogimasita@gmail.com", "email"),
    ("110-123-456789", "account"),
])
def test_hits(text, kind):
    assert kind in pii.counts(text)


def test_no_hits():
    assert pii.hits("오늘은 2026년 12월 15일입니다") == []


def test_rrn_requires_gender_digit():
    assert "rrn" not in pii.counts("123456-9999999")


def test_phone_not_account():
    """휴대폰 번호가 계좌번호로도 세어지면 두 번 센다."""
    counts = pii.counts("010-3156-8044")
    assert counts == {"phone": 1}


@pytest.mark.parametrize("kind,value,expected", [
    ("phone", "010-3156-8044", "010***"),
    ("rrn", "900101-1234567", "900***"),
    ("email", "gogimasita@gmail.com", "go***@gmail.com"),
])
def test_mask_hides_value(kind, value, expected):
    assert pii.mask(value, kind) == expected


def test_mask_never_keeps_tail():
    masked = pii.mask("900101-1234567", "rrn")
    assert "1234567" not in masked


def test_filename_hits_phone():
    assert pii.filename_hits("지원서_010-3156-8044.docx")


def test_filename_clean():
    assert pii.filename_hits("지원서_백엔드.docx") == []


def test_report_uses_masked_values(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("연락처 010-3156-8044")))
    found, counts = pii.report(pkg)
    assert counts == {"phone": 1}
    assert "010-3156-8044" not in found[0].evidence
    assert found[0].severity == "info"


def test_rrn_is_block(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("주민번호 900101-1234567")))
    found, _ = pii.report(pkg)
    assert [f for f in found if f.rule == "pii-rrn"][0].severity == "block"


def test_account_is_warn(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("입금 계좌 110-123-456789")))
    found, _ = pii.report(pkg)
    assert [f for f in found if f.rule == "pii-account"][0].severity == "warn"


def test_report_clean_document(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("개인정보 없음")))
    found, counts = pii.report(pkg)
    assert found == [] and counts == {}


def test_filename_rule(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), name="지원서_010-3156-8044.docx")
    found, _ = pii.report(load(path))
    assert "pii-filename" in rule_ids(found)


def test_address_detected(tmp_path):
    pkg = load(make_docx(tmp_path, paragraph("주소는 선이로 17, 107동 505호")))
    assert "pii-address" in rule_ids(pii.report(pkg)[0])


def test_pii_in_header(tmp_path):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    header = (f'<?xml version="1.0"?><w:hdr xmlns:w="{W}"><w:p><w:r>'
              "<w:t>담당 010-3156-8044</w:t></w:r></w:p></w:hdr>")
    pkg = load(make_docx(tmp_path, paragraph("본문"), parts={"word/header1.xml": header}))
    assert pii.report(pkg)[1] == {"phone": 1}
