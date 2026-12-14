"""DKIM — 공개키 상태와 서명 헤더."""

from __future__ import annotations

import base64

import pytest

from conftest import AFTER, BEFORE, key_of, rules_in, zone
from send_guard import dkim as D

KEY_1024 = key_of(BEFORE, "default")
KEY_2048 = key_of(AFTER, "google")


def test_key_bits_1024_and_2048():
    assert D.parse_key("s", KEY_1024).bits == 1024
    assert D.parse_key("s", KEY_2048).bits == 2048


def test_key_testing_flag():
    key = D.parse_key("s", KEY_1024)
    assert key.testing and key.ktype == "rsa" and key.valid


def test_key_revoked():
    key = D.parse_key("s", "v=DKIM1; k=rsa; p=")
    assert key.revoked and key.bits == 0


def test_key_ed25519():
    raw = "v=DKIM1; k=ed25519; p=" + base64.b64encode(b"\x01" * 32).decode()
    key = D.parse_key("s", raw)
    assert key.ktype == "ed25519" and key.bits == 256 and key.valid


@pytest.mark.parametrize("record,needle", [
    ("v=DKIM1; k=rsa", "`p`(공개키) 태그가 없다"),
    ("v=DKIM2; p=abc", "v=DKIM1"),
    ("v=DKIM1; k=rsa; p=!!!notbase64", "base64"),
])
def test_key_errors(record, needle):
    key = D.parse_key("s", record)
    assert any(needle in error for error in key.errors), key.errors


def test_selector_cname_is_followed():
    resolver = zone({
        "google._domainkey.example.com": {"CNAME": "google.domainkey.example.net"},
        "google.domainkey.example.net": {"TXT": [f"v=DKIM1; k=rsa; p={KEY_2048.split('p=')[1]}"]},
    })
    key = D.selector_record("google", "example.com", resolver)
    assert key is not None and key.bits == 2048 and key.cname.endswith("example.net")


def test_audit_missing_selector():
    report = D.audit("example.com", zone({}), ["default"])
    assert "dkim-selector-missing" in rules_in(report)


def test_audit_weak_and_1024():
    report = D.audit("example.com", zone({
        "default._domainkey.example.com": {"TXT": [f"v=DKIM1; k=rsa; p={KEY_1024.split('p=')[1]}"]},
    }), ["default"])
    rules = rules_in(report)
    assert "dkim-key-1024" in rules and "dkim-key-type" in rules


def test_audit_revoked_and_testing():
    report = D.audit("example.com", zone({
        "default._domainkey.example.com": {"TXT": ["v=DKIM1; k=rsa; p="]},
    }), ["default"])
    assert "dkim-key-revoked" in rules_in(report)


def test_audit_good_key_no_blocks():
    report = D.audit("example.com", zone({
        "google._domainkey.example.com": {"TXT": [f"v=DKIM1; k=rsa; p={KEY_2048.split('p=')[1]}"]},
    }), ["google"])
    found = rules_in(report)
    assert "dkim-key-1024" not in found and "dkim-key-revoked" not in found
    assert "dkim-key-type" in found


def test_signature_parse():
    signature = D.parse_signature(
        "v=1; a=rsa-sha256; d=mail.example.com; s=google; h=from:to:subject; bh=abc; b=def")
    assert signature.domain == "mail.example.com" and signature.selector == "google"
    assert signature.signed_headers == ["from", "to", "subject"]


def test_signature_rules():
    weak = D.parse_signature("v=1; a=rsa-sha1; d=other.example; s=x; h=to:subject; b=1")
    report = D.audit("example.com", zone({}), ["default"], [weak], from_domain="example.com")
    rules = rules_in(report)
    assert "dkim-sig-domain-mismatch" in rules
    assert "dkim-sig-sha1" in rules
    assert "dkim-sig-without-from" in rules


def test_signature_aligned_under_relaxed():
    signature = D.parse_signature("v=1; a=rsa-sha256; d=send.example.com; s=x; "
                                  "h=from:to; b=1")
    report = D.audit("example.com", zone({}), ["default"], [signature], from_domain="example.com")
    assert "dkim-sig-domain-mismatch" not in rules_in(report)
