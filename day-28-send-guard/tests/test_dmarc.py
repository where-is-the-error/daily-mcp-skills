"""DMARC — 정책, 보고 주소, 하위 도메인 상속, 정렬."""

from __future__ import annotations

import pytest

from conftest import rules_in, zone
from send_guard import dmarc as DM


def test_parse_basic():
    parsed = DM.parse("v=DMARC1; p=reject; sp=quarantine; pct=50; rua=mailto:a@b.example")
    assert parsed.valid
    assert parsed.policy == "reject" and parsed.subdomain_policy == "quarantine"
    assert parsed.pct == 50 and parsed.rua == ["mailto:a@b.example"]
    assert parsed.alignment("adkim") == "r" and parsed.alignment("aspf") == "r"


@pytest.mark.parametrize("record,needle", [
    ("p=reject", "v=DMARC1"),
    ("v=DMARC1; p=maybe", "하나여야 한다"),
    ("v=DMARC1", "`p` 태그가 없다"),
    ("v=DMARC1; p=reject; pct=120", "0~100"),
    ("v=DMARC1; p=reject; pct=abc", "숫자가 아니다"),
    ("v=DMARC1; p=reject; adkim=x", "r 또는 s"),
    ("v=DMARC1; p=reject; p=quarantine", "같은 태그가 두 번"),
])
def test_parse_errors(record, needle):
    parsed = DM.parse(record)
    assert any(needle in error for error in parsed.errors), parsed.errors


def test_unknown_tag_is_warning_only():
    parsed = DM.parse("v=DMARC1; p=reject; zebra=1")
    assert parsed.valid and parsed.warnings


@pytest.mark.parametrize("domain,org", [
    ("shop.example.com", "example.com"),
    ("mochi.co.kr", "mochi.co.kr"),
    ("a.b.mochi.co.kr", "mochi.co.kr"),
    ("deep.sub.example.com", "example.com"),
    ("example.com", "example.com"),
])
def test_org_domain(domain, org):
    assert DM.org_domain(domain) == org


def test_find_inherits_from_org():
    resolver = zone({
        "_dmarc.shop.example.com": {"TXT": ["v=DMARC1; p=reject"]},
        "_dmarc.example.com": {"TXT": ["v=DMARC1; p=quarantine"]},
    })
    found, own, trail = DM.find("shop.example.com", resolver)
    assert own and found and found.dmarc.policy == "reject"
    inherited, _own, trail = DM.find("news.example.com", resolver)
    assert inherited and inherited.is_subdomain and inherited.source == "example.com"
    assert trail == ["_dmarc.news.example.com", "_dmarc.example.com"]


def test_audit_missing_and_multiple():
    missing = DM.audit("example.com", zone({}))
    assert rules_in(missing) == ["dmarc-missing"]
    multiple = DM.audit("example.com", zone({
        "_dmarc.example.com": {"TXT": ["v=DMARC1; p=reject", "v=DMARC1; p=none"]}}))
    assert "dmarc-multiple" in rules_in(multiple)


@pytest.mark.parametrize("record,rule", [
    ("v=DMARC1; p=none; rua=mailto:d@example.com", "dmarc-p-none"),
    ("v=DMARC1; p=quarantine; rua=mailto:d@example.com", "dmarc-p-quarantine"),
    ("v=DMARC1; p=reject; pct=50; rua=mailto:d@example.com", "dmarc-pct"),
    ("v=DMARC1; p=reject; rua=mailto:d@example.com", "dmarc-relaxed-alignment"),
    ("v=DMARC1; p=reject; ruf=mailto:f@example.com; rua=mailto:d@example.com", "dmarc-ruf"),
    ("v=DMARC1; p=reject; sp=none; rua=mailto:d@example.com", "dmarc-sp-none"),
])
def test_audit_rules(record, rule):
    report = DM.audit("example.com", zone({"_dmarc.example.com": {"TXT": [record]}}))
    assert rule in rules_in(report)


def test_strict_alignment_not_flagged():
    report = DM.audit("example.com", zone({
        "_dmarc.example.com": {"TXT": [
            "v=DMARC1; p=reject; adkim=s; aspf=s; rua=mailto:d@example.com"]}}))
    assert "dmarc-relaxed-alignment" not in rules_in(report)
    assert report.findings == []


def test_pct_zero_is_blocking():
    report = DM.audit("example.com", zone({
        "_dmarc.example.com": {"TXT": ["v=DMARC1; p=reject; pct=0; rua=mailto:d@example.com"]}}))
    assert "dmarc-pct" in rules_in(report)
    assert any("한 통도" in finding.message for finding in report.findings)


def test_rua_missing_and_invalid():
    missing = DM.audit("example.com", zone({
        "_dmarc.example.com": {"TXT": ["v=DMARC1; p=reject"]}}))
    assert "dmarc-rua-missing" in rules_in(missing)
    invalid = DM.audit("example.com", zone({
        "_dmarc.example.com": {"TXT": ["v=DMARC1; p=reject; rua=https://example.com/report"]}}))
    assert "dmarc-rua-invalid" in rules_in(invalid)


def test_rua_external_needs_authorization():
    records = {"_dmarc.example.com": {
        "TXT": ["v=DMARC1; p=reject; rua=mailto:reports@vendor.example"]}}
    unauthorized = DM.audit("example.com", zone(records))
    assert "dmarc-rua-external" in rules_in(unauthorized)
    records["example.com._report._dmarc.vendor.example"] = {"TXT": ["v=DMARC1"]}
    authorized = DM.audit("example.com", zone(records))
    assert "dmarc-rua-external" not in rules_in(authorized)


def test_inherited_record_is_info():
    report = DM.audit("news.example.com", zone({
        "_dmarc.example.com": {"TXT": [
            "v=DMARC1; p=reject; adkim=s; aspf=s; rua=mailto:d@example.com"]}}))
    assert "dmarc-org-fallback" in rules_in(report)
    assert report.facts["inherited"] is True and report.facts["source"] == "example.com"


@pytest.mark.parametrize("source,auth,mode,ok", [
    ("example.com", "mail.example.com", "r", True),
    ("example.com", "mail.example.com", "s", False),
    ("example.com", "example.com", "s", True),
    ("example.com", "evil.example", "r", False),
    ("mochi.co.kr", "send.mochi.co.kr", "s", False),
])
def test_alignment(source, auth, mode, ok):
    assert DM.alignment_ok(source, auth, mode) is ok


def test_effective_policy():
    parsed = DM.parse("v=DMARC1; p=reject; sp=quarantine")
    assert DM.effective(parsed, from_domain="example.com", record_domain="example.com") == "reject"
    assert DM.effective(parsed, from_domain="news.example.com",
                        record_domain="example.com") == "quarantine"
    assert DM.effective(parsed, from_domain="other.example",
                        record_domain="example.com") == ""


def test_summary_text():
    report = DM.audit("example.com", zone({
        "_dmarc.example.com": {"TXT": ["v=DMARC1; p=reject; pct=100; rua=mailto:d@example.com"]}}))
    assert DM.summary(report).startswith("p=reject")
