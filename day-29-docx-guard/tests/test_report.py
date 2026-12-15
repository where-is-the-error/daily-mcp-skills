"""출력 — 사람이 읽는 순서와 기계가 읽는 형태."""

from __future__ import annotations

import json

from docx_guard import report, rules


def test_brief_has_score_and_verdict(before_audit):
    text = report.render_brief(before_audit)
    assert "점수 0/100" in text and "판정 보류" in text


def test_summary_lists_areas(before_audit):
    text = report.render_summary(before_audit)
    assert "변경 내용 추적" in text and "메모" in text and "한계" in text


def test_summary_limits_line(before_audit):
    assert "읽지 못한 것은 통과로 바꾸지 않는다" in report.render_summary(before_audit)


def test_summary_after_has_no_area_lines(after_audit):
    text = report.render_summary(after_audit)
    assert "판정 통과" in text
    assert "■" not in text


def test_area_render(after_audit):
    assert "걸린 것 없음" in report.render_area(after_audit, "rev")


def test_area_render_before(before_audit):
    text = report.render_area(before_audit, "cmt")
    assert "cmt-present" in text


def test_findings_limit():
    findings = [rules.finding("rev-present", "a.docx", "b")] * 5
    text = report.render_findings(findings, limit=2)
    assert "외 3건" in text


def test_findings_evidence_toggle():
    finding = rules.finding("rev-deleted-text", "a.docx", "지움", "지운 문장")
    assert "증거" in report.render_findings([finding])
    assert "증거" not in report.render_findings([finding], evidence=False)


def test_json_roundtrip(before_audit):
    payload = json.loads(report.render_json(before_audit.to_dict()))
    assert payload["verdict"] == "보류" and payload["counts"]["block"] >= 10


def test_compare_render(before_audit, after_audit):
    text = report.render_compare(before_audit, after_audit)
    assert "전 0/100" in text and "후 100/100" in text
    assert "사라진 규칙" in text


def test_compare_same_document(after_audit):
    text = report.render_compare(after_audit, after_audit)
    assert "사라진 규칙 0" in text


def test_catalog_render():
    text = report.render_catalog("rev")
    assert "rev-present" in text and "왜 —" in text and "고치기 —" in text


def test_open_error_summary():
    from docx_guard import bundle
    audit = bundle.audit_file("/tmp/none.docx")
    text = report.render_summary(audit)
    assert "pkg-open-failed" in text


def test_kb_formatting():
    assert report._kb(2048) == "2KB"
    assert report._kb(3 * 1024 * 1024) == "3.0MB"
