"""규칙 카탈로그 — 빠진 것 없이, 쓰이지 않는 것 없이."""

from __future__ import annotations

from pathlib import Path

import pytest

from send_guard import rules
from send_guard.model import Finding

PACKAGE = Path(rules.__file__).parent


def test_rule_ids_unique_and_well_formed():
    ids = [rule.rule for rule in rules.catalog()]
    assert len(ids) == len(set(ids))
    for rule in rules.catalog():
        assert rule.rule.islower() and "-" in rule.rule
        assert rule.area in rules.AREA_TITLE
        assert rule.severity in ("block", "warn", "info")
        assert rule.title and rule.why and rule.fix


def test_every_rule_is_used_in_code():
    """카탈로그에만 있고 아무도 만들지 않는 규칙이 있으면, 문서가 거짓말이 된다."""
    source = "\n".join(path.read_text(encoding="utf-8")
                       for path in PACKAGE.glob("*.py") if path.name != "rules.py")
    unused = [rule.rule for rule in rules.catalog() if f'"{rule.rule}"' not in source]
    assert unused == []


def test_area_counts():
    grouped = rules.by_area()
    assert set(grouped) == set(rules.AREA_TITLE)
    for area, items in grouped.items():
        assert len(items) >= 4, area
    assert sum(len(items) for items in grouped.values()) == len(rules.catalog())


def test_catalog_filter_by_area():
    only = rules.catalog("spf")
    assert only and all(rule.area == "spf" for rule in only)


@pytest.mark.parametrize("severity,count", [("block", "보류"), ("warn", "주의"), ("info", "통과")])
def test_verdict_from_single_severity(severity, count):
    rule = next(rule for rule in rules.catalog() if rule.severity == severity)
    finding = Finding(rule=rule.rule, subject="s", message="m")
    assert rules.verdict([finding]) == count


def test_score_weights():
    block = next(rule for rule in rules.catalog() if rule.severity == "block")
    warn = next(rule for rule in rules.catalog() if rule.severity == "warn")
    info = next(rule for rule in rules.catalog() if rule.severity == "info")
    findings = [Finding(rule=block.rule, subject="s", message="m"),
                Finding(rule=warn.rule, subject="s", message="m"),
                Finding(rule=info.rule, subject="s", message="m")]
    assert rules.score([]) == 100
    assert rules.score(findings) == 100 - 10 - 3
    many = [Finding(rule=block.rule, subject=f"s{i}", message="m") for i in range(20)]
    assert rules.score(many) == 0


def test_counts_and_decorate():
    finding = Finding(rule="dmarc-p-none", subject="example.com", message="p=none")
    assert rules.counts([finding]) == {"block": 1, "warn": 0, "info": 0}
    decorated = rules.decorate(finding.to_dict())
    assert decorated["severity"] == "block" and decorated["fix"]


def test_unknown_rule_is_info():
    assert rules.severity_of("nope") == "info"
    assert rules.area_of("nope") == ""


def test_catalog_size():
    assert len(rules.catalog()) >= 70
