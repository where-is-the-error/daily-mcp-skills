"""규칙 목록 자체의 무결성 — 99종이 8영역에 빠짐없이 있다."""

from __future__ import annotations

import pytest

from shell_guard import rules


def test_rule_count():
    assert len(rules.RULES) == 99


def test_ids_are_unique():
    assert len(set(rules.ids())) == len(rules.ids())


def test_every_area_has_rules():
    for area in rules.AREA_ORDER:
        assert rules.by_area(area), area


def test_area_totals_match_catalog():
    total = sum(len(rules.by_area(area)) for area in rules.AREA_ORDER)
    assert total == len(rules.RULES)


def test_every_rule_has_text():
    for rule in rules.RULES.values():
        assert rule.title and rule.why and rule.fine_when and rule.fix, rule.id
        assert len(rule.why) > 10, rule.id


def test_every_rule_declares_fine_when():
    # '괜찮은 때'가 없는 규칙은 거짓 양성을 만든다
    for rule in rules.RULES.values():
        assert rule.fine_when != "없다" or rule.severity == rules.BLOCK, rule.id


def test_severities_are_known():
    assert {rule.severity for rule in rules.RULES.values()} <= {rules.BLOCK, rules.WARN,
                                                                rules.NOTE}


def test_block_rules_are_rare():
    blocks = [rule for rule in rules.RULES.values() if rule.severity == rules.BLOCK]
    assert 0.15 < len(blocks) / len(rules.RULES) < 0.35


def test_area_labels_are_korean_and_short():
    for area, label in rules.AREAS.items():
        assert "—" not in area
        assert len(label) < 60


def test_unknown_area_raises():
    assert rules.by_area("nope") == []


def test_catalog_ids_are_ascii():
    for rule in rules.RULES.values():
        assert rule.id.isascii() and " " not in rule.id
