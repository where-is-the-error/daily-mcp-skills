"""변형 도메인 — 만들기와 판정."""

from __future__ import annotations

from conftest import rules_in, zone
from send_guard import lookalike as L


def test_permutations_are_deterministic_and_unique():
    first = list(L.permutations("mochi.kr", limit=200))
    second = list(L.permutations("mochi.kr", limit=200))
    assert first == second
    assert len(first) == len(set(first))
    assert "mochi.kr" not in first


def test_fuzzers_select_kinds():
    only_tld = L.permutations("mochi.kr", fuzzers=["tld"], limit=100)
    assert all(item.kinds == {"tld"} for item in only_tld.values())
    assert "mochi.com" in only_tld
    omission = L.permutations("mochi.kr", fuzzers=["omission"], limit=100)
    assert "mochit.kr" in omission or "moch.kr" in omission


def test_homoglyph_uses_other_script():
    made = L.permutations("mochi.kr", fuzzers=["homoglyph"], limit=100)
    names = list(made)
    assert names and any(not name.isascii() for name in names)


def test_limit_caps_results():
    assert len(L.permutations("mochidental.kr", limit=5)) == 5


def test_audit_none_registered():
    report = L.audit("mochi.kr", zone({}), max_probe=20)
    assert "look-none" in rules_in(report)
    assert "등록된 것이 없다" in report.findings[0].message


def test_audit_registered_and_unprotected():
    made = list(L.permutations("mochi.kr", fuzzers=["tld"], limit=10))
    target = next(name for name in made if name.endswith(".com"))
    report = L.audit("mochi.kr", zone({
        target: {"A": ["192.0.2.1"], "MX": ["10 mx." + target], "TXT": []},
        "mx." + target: {"A": ["192.0.2.2"]},
    }), fuzzers=["tld"], max_probe=10)
    found = rules_in(report)
    assert target in report.facts["registered"]
    assert "look-registered" in found and "look-unprotected" in found
    assert report.facts["unprotected"][0]["name"] == target


def test_audit_protected_variant():
    made = list(L.permutations("mochi.kr", fuzzers=["tld"], limit=10))
    target = next(name for name in made if name.endswith(".com"))
    report = L.audit("mochi.kr", zone({
        target: {"A": ["192.0.2.1"], "MX": ["10 mx." + target]},
        f"_dmarc.{target}": {"TXT": ["v=DMARC1; p=reject"]},
    }), fuzzers=["tld"], max_probe=10)
    assert "look-unprotected" not in rules_in(report)


def test_audit_homoglyph_registered():
    made = L.permutations("mochi.kr", fuzzers=["homoglyph"], limit=10)
    target = next(iter(made))
    report = L.audit("mochi.kr", zone({target: {"A": ["192.0.2.1"]}}),
                     fuzzers=["homoglyph"], max_probe=10)
    assert "look-homoglyph" in rules_in(report)


def test_summary_text():
    report = L.audit("mochi.kr", zone({}), max_probe=10)
    assert "변형" in L.summary(report)
