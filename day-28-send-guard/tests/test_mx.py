"""MX — 이 도메인이 메일을 받을 수 있는가."""

from __future__ import annotations

import pytest

from conftest import rules_in, zone
from send_guard import mx as X


def test_clean_mx():
    report = X.audit("example.com", zone({
        "example.com": {"MX": ["10 mx1.example.com", "20 mx2.example.com"]},
        "mx1.example.com": {"A": ["192.0.2.1"]},
        "mx2.example.com": {"A": ["192.0.2.2"]},
    }))
    assert report.findings == []
    assert report.facts["mx"] == ["10 mx1.example.com", "20 mx2.example.com"]


def test_missing_mx_and_a():
    report = X.audit("example.com", zone({}))
    assert rules_in(report) == ["mx-missing"]


def test_implicit_mx():
    report = X.audit("example.com", zone({"example.com": {"A": ["192.0.2.1"]}}))
    assert "mx-implicit" in rules_in(report)


def test_null_mx():
    report = X.audit("example.com", zone({"example.com": {"MX": ["0 ."]}}))
    assert rules_in(report) == ["mx-null"]


def test_mx_cname_and_missing_address():
    report = X.audit("example.com", zone({
        "example.com": {"MX": ["10 mail.example.com", "20 dead.example.com"]},
        "mail.example.com": {"CNAME": "ghs.example.net"},
        "ghs.example.net": {"A": ["192.0.2.5"]},
    }))
    found = rules_in(report)
    assert "mx-cname" in found and "mx-no-address" in found


def test_single_and_same_preference():
    report = X.audit("example.com", zone({
        "example.com": {"MX": ["10 mx1.example.com", "10 mx2.example.com"]},
        "mx1.example.com": {"A": ["192.0.2.1"]},
        "mx2.example.com": {"A": ["192.0.2.2"]},
    }))
    found = rules_in(report)
    assert "mx-same-preference" in found and "mx-single" not in found


def test_freemail_domain():
    report = X.audit("gmail.com", zone({
        "gmail.com": {"MX": ["5 gmail-smtp-in.l.google.com"]},
        "gmail-smtp-in.l.google.com": {"A": ["192.0.2.9"]},
    }))
    assert "mx-free-provider" in rules_in(report)


def test_mx_cname_followed_for_address():
    """MX 가 CNAME 이어도 A 를 따라가 주소 유무는 따로 판정한다."""
    report = X.audit("example.com", zone({
        "example.com": {"MX": ["10 mail.example.com"]},
        "mail.example.com": {"CNAME": "target.example.net"},
        "target.example.net": {"A": ["192.0.2.7"]},
    }))
    found = rules_in(report)
    assert "mx-no-address" not in found
