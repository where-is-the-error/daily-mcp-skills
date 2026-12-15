"""한 문서를 한 번에 재는 층 — `bundle`."""

from __future__ import annotations

import pytest
from conftest import AFTER, BEFORE, core_xml, make_docx, paragraph, rule_ids

from docx_guard import bundle


def test_audit_clean_document(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    audit = bundle.audit_file(path)
    assert audit.open_error == ""
    assert audit.info.parts >= 3
    assert audit.counts()["block"] == 0


def test_audit_missing_file():
    audits = bundle.audit("/tmp/no-such-docx.docx")
    assert audits[0].open_error
    assert audits[0].verdict == "보류"


def test_audit_directory(tmp_path):
    make_docx(tmp_path, paragraph("하나"), name="a.docx")
    make_docx(tmp_path, paragraph("둘"), name="b.docx")
    audits = bundle.audit(tmp_path)
    assert [audit.name for audit in audits] == ["a.docx", "b.docx"]


def test_audit_ignores_other_files(tmp_path):
    make_docx(tmp_path, paragraph("가"), name="a.docx")
    (tmp_path / "note.txt").write_text("무시")
    assert len(bundle.audit(tmp_path)) == 1


def test_before_example_is_hold(before_audit):
    assert before_audit.verdict == "보류"
    assert before_audit.score == 0
    assert before_audit.counts()["block"] >= 10


def test_after_example_passes(after_audit):
    assert after_audit.verdict == "통과"
    assert after_audit.score == 100


@pytest.mark.parametrize("rule", ["rev-present", "rev-deleted-text", "cmt-present",
                                  "hid-vanish", "ext-local-path", "ext-attached-template",
                                  "ext-include-field", "ext-dde-field", "sec-ole",
                                  "pii-rrn", "rev-view-markup-off"])
def test_before_example_blocks(before_audit, rule):
    assert rule in rule_ids(before_audit.findings)


@pytest.mark.parametrize("rule", ["meta-company", "meta-creator", "meta-custom",
                                  "rev-author", "cmt-unresolved", "media-orphan",
                                  "hid-white-text", "hid-tiny-font"])
def test_before_example_warns(before_audit, rule):
    assert rule in rule_ids(before_audit.findings)


def test_after_example_has_no_blocks(after_audit):
    assert after_audit.counts()["block"] == 0
    assert after_audit.counts()["warn"] == 0


def test_after_example_still_has_info(after_audit):
    """통과해도 참고는 남는다 — 링크와 연락처는 정상이다."""
    assert after_audit.counts()["info"] >= 1
    assert "ext-hyperlink" in rule_ids(after_audit.findings)


def test_area_counts_populated(before_audit):
    areas = before_audit.to_dict()["areas"]
    assert areas["rev"] and areas["cmt"] and areas["meta"]


def test_stats_shape(before_audit):
    for key in ("structure", "metadata", "revisions", "comments", "hidden", "external",
                "media", "access", "pii", "text"):
        assert key in before_audit.stats


def test_summary_counts(after_audit):
    summary = bundle.summary([after_audit])
    assert summary["documents"] == 1 and summary["worst"] == "통과"


def test_summary_worst(before_audit, after_audit):
    summary = bundle.summary([before_audit, after_audit])
    assert summary["worst"] == "보류"
    assert summary["stats"]["with_revisions"] == 1


def test_summary_counts_flags(tmp_path):
    path = make_docx(tmp_path, paragraph("가"), parts={"word/vbaProject.bin": b"\x00"})
    summary = bundle.summary([bundle.audit_file(path)])
    assert summary["stats"]["with_macros"] == 1


def test_to_dict_json_ready(before_audit):
    import json
    payload = before_audit.to_dict()
    text = json.dumps(payload, ensure_ascii=False)
    assert "rev-present" in text and "limits" in payload


def test_limits_mentions_not_reading(tmp_path):
    assert "읽지 못한" in bundle.LIMITS


def test_docinfo_fields(after_audit):
    assert after_audit.info.main_part == "word/document.xml"
    assert after_audit.info.title.startswith("지원서")


def test_audit_file_does_not_modify_source(tmp_path):
    path = make_docx(tmp_path, paragraph("가"))
    before = path.read_bytes()
    bundle.audit_file(path)
    assert path.read_bytes() == before
