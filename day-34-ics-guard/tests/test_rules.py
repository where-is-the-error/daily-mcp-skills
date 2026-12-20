"""규칙 책의 무결성 — id·그룹·심각도·문구·개수."""

from __future__ import annotations

import pytest

from ics_guard import rules as rules_mod


def test_rule_ids_unique():
    ids = [r.id for r in rules_mod.RULES]
    assert len(ids) == len(set(ids))


def test_rule_count_and_groups():
    assert len(rules_mod.RULES) == 110
    assert set(rules_mod.GROUPS) == set(rules_mod.GROUP_KO)
    assert sum(len(rules_mod.by_group(g)) for g in rules_mod.GROUPS) == len(rules_mod.RULES)
    for g in rules_mod.GROUPS:
        assert len(rules_mod.by_group(g)) > 0


def test_severity_counts():
    c = rules_mod.summary_counts()
    assert c["block"] + c["warn"] + c["info"] == len(rules_mod.RULES)
    assert set(rules_mod.SCORE_PENALTY) == {"block", "warn", "info"}
    assert rules_mod.SCORE_PENALTY == {"block": 25, "warn": 8, "info": 0}


@pytest.mark.parametrize("rule", rules_mod.RULES, ids=lambda r: r.id)
def test_rule_texts_nonempty(rule):
    assert rule.title.strip()
    assert rule.fine_when.strip()
    assert rule.advice.strip()


def test_by_id_lookup():
    assert rules_mod.BY_ID["dtend-and-duration"].severity == "block"
    assert rules_mod.BY_ID["floating-time"].severity == "warn"
    assert rules_mod.BY_ID["dst-shift-in-series"].severity == "info"
    assert rules_mod.BY_ID["dst-shift-in-series"].group == "timezone"


def test_by_group_filter():
    assert all(r.group == "alarm" for r in rules_mod.by_group("alarm"))
    assert len(rules_mod.by_group(None)) == len(rules_mod.RULES)
