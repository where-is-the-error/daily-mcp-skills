"""규칙 카탈로그 — 116종, 영역·심각도·OWASP 인용이 빠짐없이 채워져 있다."""

from __future__ import annotations

import pytest

from headers_guard import rules


def test_rule_count_and_unique_ids():
    assert len(rules.RULES) == 116
    assert len(rules.BY_ID) == 116


def test_groups_cover_all_rules():
    assert len(rules.GROUPS) == 13
    counted = sum(len(rules.by_group(g)) for g in rules.GROUPS)
    assert counted == len(rules.RULES)
    for g in rules.GROUPS:
        assert g in rules.GROUP_KO and rules.GROUP_KO[g]


def test_severity_counts_add_up():
    c = rules.count_by_severity()
    assert c["block"] + c["warn"] + c["info"] == len(rules.RULES)
    assert c["block"] == 17 and c["info"] == 30 and c["warn"] == 69


@pytest.mark.parametrize("rule", rules.RULES, ids=[r.id for r in rules.RULES])
def test_every_rule_is_complete(rule):
    assert rule.id and rule.id == rule.id.lower()
    assert len(rule.title) >= 4
    assert rule.fine_when and rule.advice
    assert rule.severity in rules.WEIGHTS
    assert rule.group in rules.GROUPS
    assert rule.owasp.startswith("A")
    assert rule.cheat


def test_by_group_unknown_raises_and_none_returns_all():
    with pytest.raises(ValueError):
        rules.by_group("nope")
    assert len(rules.by_group(None)) == len(rules.RULES)
