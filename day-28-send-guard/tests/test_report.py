"""출력 — 사람이 읽는 순서."""

from __future__ import annotations

import json

from send_guard import bundle as B, report


def test_summary_text(before_audit):
    text = report.render_summary(before_audit, limit=3)
    assert text.startswith("점수 0/100 · 판정 보류")
    assert "도메인 —" in text and "메일 —" in text and "주소·변형 —" in text
    assert "외 " in text  # limit 을 넘은 것이 있다


def test_clean_summary(after_audit):
    text = report.render_summary(after_audit)
    assert "판정 통과" in text


def test_domains_text(after_audit):
    text = report.render_domains(after_audit)
    assert "include:_spf.google.com" in text
    assert "google._domainkey.mochidental.kr rsa 2048b" in text
    assert "aspmx.l.google.com" in text


def test_messages_text(before_audit):
    text = report.render_messages(before_audit)
    assert "reminder.eml —" in text and "notice.eml —" in text


def test_message_detail(before_audit):
    text = report.render_message(before_audit, "reminder.eml")
    assert "msg-link-mismatch" in text and "정렬 —" in text
    missing = report.render_message(before_audit, "nope.eml")
    assert "찾지 못했습니다" in missing and "reminder.eml" in missing


def test_area_text(before_audit):
    assert "DMARC —" in report.render_area(before_audit, "dmarc")
    assert "걸린 것이 없습니다" in report.render_area(before_audit, "nope")


def test_rules_text():
    text = report.render_rules()
    assert "합계 88종" in text and "막음" in text
    only = report.render_rules("spf")
    assert "DMARC" not in only


def test_rule_text():
    text = report.render_rule("spf-lookup-over")
    assert "왜:" in text and "고치기:" in text
    assert "찾지 못했습니다" in report.render_rule("nope")


def test_compare_text(before_audit, after_audit):
    text = report.render_compare(B.compare(before_audit, after_audit))
    assert "해결" in text and "0/100" in text and "100/100" in text


def test_overview_text(before_audit):
    text = report.render_overview(before_audit)
    assert "하지 않는 것" in text and "한계" in text
    assert "mochidental.kr" in text


def test_json_text(before_audit):
    payload = json.loads(report.render_json(before_audit.to_dict()))
    assert payload["verdict"] == "보류"


def test_lookalike_text(before_audit):
    text = report.render_lookalike(before_audit)
    assert "변형" in text and "인증 없음" in text


def test_lookalike_off(after_bundle):
    audit = B.audit(after_bundle, lookalike=False)
    assert "꺼져" in report.render_lookalike(audit)
