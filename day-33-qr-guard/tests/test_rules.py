"""규칙 목록 자체의 정합성 — id·영역·심각도·문구."""

from __future__ import annotations

from qr_guard import rules


def test_rule_count_and_groups():
    assert len(rules.RULES) == 64
    assert rules.GROUPS == ("geometry", "quiet", "format", "contrast", "print", "payload",
                            "exposure", "decode", "probe")
    counts = {g: len(rules.by_group(g)) for g in rules.GROUPS}
    assert counts == {"geometry": 11, "quiet": 4, "format": 8, "contrast": 5, "print": 2,
                      "payload": 16, "exposure": 9, "decode": 4, "probe": 5}
    assert sum(counts.values()) == len(rules.RULES)


def test_rule_ids_unique_and_registered():
    ids = [r.id for r in rules.RULES]
    assert len(ids) == len(set(ids))
    assert set(rules.BY_ID) == set(ids)


def test_severity_values_and_penalties():
    for r in rules.RULES:
        assert r.severity in (rules.BLOCK, rules.WARN, rules.INFO)
    assert rules.SCORE_PENALTY == {"block": 25, "warn": 8, "info": 0}
    assert sum(1 for r in rules.RULES if r.severity == "block") == 14
    assert sum(1 for r in rules.RULES if r.severity == "warn") == 42
    assert sum(1 for r in rules.RULES if r.severity == "info") == 8


def test_every_rule_has_text():
    for r in rules.RULES:
        assert r.title and r.fine_when and r.advice, r.id
        assert len(r.title) >= 4


def test_catalog_and_by_id():
    assert rules.catalog() == rules.RULES
    assert rules.by_group("probe") and all(r.group == "probe" for r in rules.by_group("probe"))
    assert rules.by_group(None) == rules.RULES


def test_severity_sets_make_sense():
    blocks = {r.id for r in rules.RULES if r.severity == rules.BLOCK}
    assert {"no-symbol", "quiet-zone-missing", "module-under-3px", "exposure-otp-secret",
            "decoders-disagree", "no-decoder-reads"} <= blocks
