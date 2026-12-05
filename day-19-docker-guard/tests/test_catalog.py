"""규칙 목록의 약속 — 이름·등급·영역·이유·고치기가 다 있고, 테스트가 닿는가."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docker_guard import rules as rulesmod

TESTS = Path(__file__).resolve().parent
EXAMPLES = TESTS.parent / "examples"


def test_catalog_ids_unique():
    ids = [rule.id for rule in rulesmod.CATALOG]
    assert len(ids) == len(set(ids))


def test_catalog_count():
    assert len(rulesmod.CATALOG) >= 55
    assert rulesmod.BY_ID.keys() == {rule.id for rule in rulesmod.CATALOG}


@pytest.mark.parametrize("rule", rulesmod.CATALOG, ids=lambda rule: rule.id)
def test_rule_fields(rule):
    assert re.fullmatch(r"[a-z0-9-]+", rule.id)
    assert rule.severity in {"block", "warn", "info"}
    assert rule.area in rulesmod.AREAS
    assert len(rule.title) >= 4
    assert len(rule.why) >= 20
    assert len(rule.fix) >= 15


def test_auto_rules_are_limited():
    allowed = {"apt-no-recommends", "apt-no-clean", "apk-no-cache", "pip-no-cache"}
    auto = {rule.id for rule in rulesmod.CATALOG if rule.auto}
    assert auto == allowed


def test_severity_distribution():
    counts = {"block": 0, "warn": 0, "info": 0}
    for rule in rulesmod.CATALOG:
        counts[rule.severity] += 1
    assert counts["block"] >= 8
    assert counts["warn"] >= 15
    assert counts["info"] >= 10


def test_every_rule_is_named_in_tests():
    text = "\n".join(path.read_text(encoding="utf-8") for path in TESTS.glob("*.py"))
    missing = [rule.id for rule in rulesmod.CATALOG if rule.id not in text]
    assert missing == [], f"테스트가 닿지 않는 규칙: {missing}"


def test_every_area_has_rules():
    for area in rulesmod.AREAS:
        assert any(rule.area == area for rule in rulesmod.CATALOG), area


def test_area_list_matches_rules():
    assert set(rulesmod.AREAS) == {rule.area for rule in rulesmod.CATALOG}


def test_examples_before_after():
    before = (EXAMPLES / "Dockerfile.before").read_text(encoding="utf-8")
    after = (EXAMPLES / "Dockerfile.after").read_text(encoding="utf-8")
    from docker_guard.audit import audit_dockerfile
    from docker_guard.dockerfile import parse_text

    first = audit_dockerfile(parse_text(before))
    second = audit_dockerfile(parse_text(after))
    assert first.verdict() == "보류"
    assert second.verdict() == "통과"
    assert first.score() < second.score()
    assert len(first.blocks) >= 4
    assert second.blocks == []


def test_examples_do_not_contain_real_looking_secrets():
    """예제의 토큰은 전부 가짜여야 한다 — 공개 저장소에 올라간다."""
    for path in EXAMPLES.glob("Dockerfile*"):
        text = path.read_text(encoding="utf-8")
        assert "npm_" not in text or "npm_x" in text
        assert "hunter2-example-not-real" in text or "hunter2" not in text


def test_sources_are_recorded_somewhere():
    with_source = [rule for rule in rulesmod.CATALOG if rule.source]
    assert len(with_source) >= 2
    assert any("mcp-server-docker" in rule.source for rule in with_source)
    assert any("hub-mcp" in rule.source for rule in with_source)
