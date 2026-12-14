"""정렬 — From · 반송 · 서명 d=."""

from __future__ import annotations

from conftest import make_message
from send_guard import alignment as AL, dkim as D


def sig(domain: str, selector: str = "s1", headers: str = "from:to:subject") -> D.Signature:
    return D.parse_signature(f"v=1; a=rsa-sha256; d={domain}; s={selector}; h={headers}; b=1")


def test_aligned_subdomain_is_info():
    message = make_message("본문", {"Return-Path": "<bounce@mail.shop.example>"})
    report = AL.audit(message, [sig("shop.example")])
    rules = [finding.rule for finding in report.findings]
    assert "align-bounce-subdomain" in rules
    assert "align-spf-domain" not in rules


def test_spf_domain_misaligned():
    message = make_message("본문", {"Return-Path": "<bounce@esp.example>"})
    report = AL.audit(message, [sig("shop.example")])
    assert "align-spf-domain" in [finding.rule for finding in report.findings]


def test_strict_alignment_breaks_subdomain():
    message = make_message("본문", {"Return-Path": "<bounce@mail.shop.example>"})
    report = AL.audit(message, [sig("shop.example")], aspf="s")
    assert "align-spf-domain" in [finding.rule for finding in report.findings]


def test_dkim_domain_misaligned():
    message = make_message("본문")
    report = AL.audit(message, [sig("esp.example")])
    assert "align-dkim-domain" in [finding.rule for finding in report.findings]


def test_no_path_when_nothing_aligns():
    message = make_message("본문", {"From": "Shop <hello@shop.example>",
                                    "Return-Path": "<bounce@esp.example>"})
    report = AL.audit(message, [sig("esp.example")])
    rules = [finding.rule for finding in report.findings]
    assert "align-no-path" in rules


def test_freemail_from():
    message = make_message("본문", {"From": "Shop <shop@gmail.com>",
                                    "Return-Path": "<shop@gmail.com>"})
    report = AL.audit(message, [])
    assert "align-freemail-from" in [finding.rule for finding in report.findings]


def test_missing_from_is_quiet():
    message = make_message("본문", {"From": None})
    report = AL.audit(message, [])
    assert report.findings == []
    assert report.facts["from"] == ""


def test_facts_and_summary():
    message = make_message("본문")
    report = AL.audit(message, [sig("shop.example")])
    assert report.facts["from"] == "shop.example"
    assert "정렬된 서명 1/1" in AL.summary(report)
