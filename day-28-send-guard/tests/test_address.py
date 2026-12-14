"""주소 — 형식·역할·일회용·오타."""

from __future__ import annotations

import pytest

from send_guard import address as A


@pytest.mark.parametrize("value", [
    "kim@example.com", "kim.min-su+news@shop.co.kr", "a_b-c@sub.example.co.kr",
])
def test_valid_addresses(value):
    assert A.check(value) == []


@pytest.mark.parametrize("value,needle", [
    ("kim@@example.com", "`@` 가 하나가 아니다"),
    ("kim@", "도메인이 비어 있다"),
    ("@example.com", "로컬 파트가 비어 있다"),
    ("kim..lee@example.com", "쓸 수 없는 문자"),
    (".kim@example.com", "쓸 수 없는 문자"),
    ("kim@-example.com", "도메인 형식이 틀렸다"),
    ("kim@example", "도메인 형식이 틀렸다"),
])
def test_invalid_addresses(value, needle):
    problems = A.check(value)
    assert any(needle in message for _rule, message in problems), problems


def test_length_limit():
    local = "a" * 65
    problems = A.check(f"{local}@example.com")
    assert any(rule == "addr-length" for rule, _message in problems)


def test_role_address():
    problems = A.check("noreply@example.com")
    assert any(rule == "addr-role" for rule, _message in problems)


def test_disposable_domain():
    problems = A.check("someone@mailinator.com")
    assert any(rule == "addr-disposable" for rule, _message in problems)


@pytest.mark.parametrize("value", ["kim@gmial.com", "kim@navr.com", "kim@hanmail.co"])
def test_typo_domain(value):
    rules = [rule for rule, _message in A.check(value)]
    assert "addr-typo" in rules


def test_idn_domain():
    problems = A.check("kim@xn--9n2bp8q.example")
    assert any(rule == "addr-idn" for rule, _message in problems)


def test_distance_one():
    assert A.distance_one("gmai.com", "gmail.com")
    assert A.distance_one("gmail.co", "gmail.com")
    assert not A.distance_one("gmail.com", "gmail.com")
    assert not A.distance_one("hotmail.com", "gmail.com")


def test_audit_report():
    report = A.audit("김민수 <minsu.kim@gmial.com>")
    assert report.facts["addresses"] == ["minsu.kim@gmial.com"]
    assert [finding.rule for finding in report.findings] == ["addr-typo"]


def test_audit_unreadable():
    report = A.audit("nobody")
    assert [finding.rule for finding in report.findings] == ["addr-syntax"]
