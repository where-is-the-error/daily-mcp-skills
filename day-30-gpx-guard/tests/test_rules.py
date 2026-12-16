"""규칙 카탈로그 — 76+ 규칙이 서로 겹치지 않고, 모두 설명이 있는가."""

from __future__ import annotations

import pytest

from gpx_guard import rules
from gpx_guard.model import SEVERITY_ORDER


def test_rule_count():
    assert len(rules.all_rules()) >= 76


def test_rule_ids_unique():
    ids = [rule.rule for rule in rules.all_rules()]
    assert len(ids) == len(set(ids))


def test_areas_are_known():
    for rule in rules.all_rules():
        assert rule.area in rules.AREA_TITLE


def test_every_area_has_rules():
    for area in rules.AREA_ORDER:
        assert rules.by_area(area)


@pytest.mark.parametrize("rule", rules.all_rules(), ids=lambda r: r.rule)
def test_rule_fields(rule):
    assert rule.severity in SEVERITY_ORDER
    assert len(rule.title) >= 4
    assert len(rule.why) >= 20
    assert len(rule.fix) >= 10
    assert rule.ok


@pytest.mark.parametrize("rule", rules.all_rules(), ids=lambda r: r.rule)
def test_get_returns_rule(rule):
    assert rules.get(rule.rule) is rule


def test_unknown_rule_raises():
    with pytest.raises(KeyError):
        rules.get("nope-nope")


def test_finding_uses_catalog_severity():
    finding = rules.finding("priv-round-trip", "a.gpx", "메시지", evidence="증거")
    assert finding.severity == "block"
    assert finding.rule == "priv-round-trip"
    assert finding.evidence == "증거"


def test_catalog_text_contains_every_rule():
    text = rules.catalog_text()
    for rule in rules.all_rules():
        assert rule.rule in text


def test_catalog_text_area_filter():
    text = rules.catalog_text("priv")
    assert "priv-round-trip" in text
    assert "qual-speed-spike" not in text


def test_catalog_text_unknown_area():
    with pytest.raises(KeyError):
        rules.catalog_text("nope")


def test_area_titles_have_dash():
    for area, title in rules.AREA_TITLE.items():
        assert " — " in title


def test_priv_blocks_include_round_trip():
    blocks = [rule.rule for rule in rules.by_area("priv") if rule.severity == "block"]
    assert "priv-round-trip" in blocks
    assert "priv-start-dwell" in blocks


def test_multi_has_shared_start_block():
    blocks = [rule.rule for rule in rules.by_area("multi") if rule.severity == "block"]
    assert "multi-shared-start" in blocks
