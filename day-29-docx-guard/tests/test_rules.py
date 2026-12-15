"""규칙 카탈로그 — 빠진 곳·겹치는 이름·이유 없는 규칙이 없는지."""

from __future__ import annotations

import pytest

from docx_guard import rules
from docx_guard.model import Finding, counts, score, verdict

AREAS = ["rev", "cmt", "hid", "meta", "ext", "sec", "pii", "media", "pkg", "a11y"]
SEVERITIES = {"block", "warn", "info"}


def test_catalog_is_not_empty():
    assert len(rules.RULES) >= 80


@pytest.mark.parametrize("area", AREAS)
def test_every_area_has_rules(area):
    assert len(rules.catalog(area)) >= 5


@pytest.mark.parametrize("area", AREAS)
def test_area_title_exists(area):
    assert area in rules.AREA_TITLE and "—" in rules.AREA_TITLE[area]


@pytest.mark.parametrize("rule", list(rules.RULES))
def test_rule_fields_are_filled(rule):
    spec = rules.RULES[rule]
    assert spec.title and spec.why and spec.fix
    assert spec.severity in SEVERITIES
    assert spec.area in AREAS
    assert rule.startswith(spec.area + "-")


@pytest.mark.parametrize("rule", list(rules.RULES))
def test_rule_has_ok_line(rule):
    assert rules.RULES[rule].ok


@pytest.mark.parametrize("rule", list(rules.RULES))
def test_finding_inherits_severity(rule):
    made = rules.finding(rule, "doc.docx", "메시지")
    assert made.severity == rules.RULES[rule].severity
    assert made.rule == rule


def test_unknown_rule_raises():
    with pytest.raises(KeyError):
        rules.finding("nope-not-here", "a", "b")


@pytest.mark.parametrize("area", AREAS)
def test_catalog_by_area(area):
    assert all(rule.area == area for rule in rules.catalog(area))


def test_area_order_covers_all():
    assert set(rules.AREA_ORDER) == set(AREAS)


@pytest.mark.parametrize("severity,weight", [("block", 10), ("warn", 3), ("info", 0)])
def test_score_weight(severity, weight):
    finding = Finding(rule="rev-present", subject="a", message="b", severity=severity)
    assert score([finding]) == 100 - weight


def test_score_floor_is_zero():
    many = [Finding(rule="rev-present", subject="a", message="b", severity="block")] * 20
    assert score(many) == 0


@pytest.mark.parametrize("severities,expected", [
    ([], "통과"),
    (["info"], "통과"),
    (["warn"], "주의"),
    (["info", "warn"], "주의"),
    (["warn", "block"], "보류"),
    (["block"], "보류"),
])
def test_verdict(severities, expected):
    findings = [Finding(rule="rev-present", subject="a", message="b", severity=s)
                for s in severities]
    assert verdict(findings) == expected


def test_counts():
    findings = [Finding(rule="rev-present", subject="a", message="b", severity=s)
                for s in ("block", "warn", "warn", "info")]
    assert counts(findings) == {"block": 1, "warn": 2, "info": 1}


def test_sorted_findings_puts_blocks_first():
    findings = [Finding(rule="a-x", subject="a", message="b", severity="info"),
                Finding(rule="b-x", subject="a", message="b", severity="block"),
                Finding(rule="c-x", subject="a", message="b", severity="warn")]
    assert [item.severity for item in rules.sorted_findings(findings)] == ["block", "warn", "info"]


def test_by_area_filters():
    findings = [rules.finding("rev-present", "a", "b"), rules.finding("cmt-present", "a", "b")]
    assert [item.rule for item in rules.by_area(findings, "cmt")] == ["cmt-present"]


def test_area_counts_zero_for_missing():
    out = rules.area_counts([])
    assert out["rev"] == 0 and set(out) == set(AREAS)


def test_rule_ids_are_unique():
    assert len({rule.rule for rule in rules.catalog()}) == len(rules.catalog())


@pytest.mark.parametrize("severity", ["block", "warn", "info"])
def test_every_severity_is_used(severity):
    assert any(rule.severity == severity for rule in rules.catalog())


def test_block_rules_are_the_serious_ones():
    blocks = {rule.rule for rule in rules.catalog() if rule.severity == "block"}
    for expected in ("rev-present", "rev-deleted-text", "cmt-present", "hid-vanish",
                     "pii-rrn", "sec-vba", "sec-encrypted", "ext-local-path"):
        assert expected in blocks
