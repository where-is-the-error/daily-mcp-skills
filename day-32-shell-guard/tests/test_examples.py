"""예제 — 같은 스크립트가 0점에서 100점이 된다는 주장을 파일로 확인한다."""

from __future__ import annotations

from pathlib import Path

import pytest

from shell_guard.audit import audit_file
from shell_guard.fix import compare, fix

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "examples" / "before" / "deploy.sh"
AFTER = ROOT / "examples" / "after" / "deploy.sh"


@pytest.fixture()
def before():
    return audit_file(str(BEFORE))


@pytest.fixture()
def after():
    return audit_file(str(AFTER))


def test_before_is_hold(before):
    assert before.score == 0
    assert before.verdict == "보류"
    assert before.counts["block"] >= 8


def test_after_passes(after):
    assert after.score == 100
    assert after.verdict == "통과"
    assert after.counts["block"] == 0
    assert after.counts["warn"] == 0


def test_after_keeps_only_notes(after):
    assert after.counts["note"] <= 2


def test_same_findings_before_are_resolved_after(before, after):
    comparison = compare(before, after)
    assert "danger-curl-pipe-shell" not in after.rules_hit
    assert "quote-cd-unquoted" in comparison.resolved
    assert "port-sed-i" in comparison.resolved
    from shell_guard import rules as rules_mod
    assert all(rules_mod.RULES[rule].severity == rules_mod.NOTE
               for rule in comparison.introduced)


def test_before_points_at_concrete_lines(before):
    lines = {}
    for finding in before.findings:
        lines.setdefault(finding.rule, []).append(finding.line)
    assert 5 in lines["quote-unquoted-destructive"]
    assert lines["flow-local-mask"] == [14]
    assert lines["port-sed-i"] == [17]


def test_argv_preview_shows_split_with_space(before):
    from shell_guard.expand import argv_of
    from shell_guard.lexer import tokenize, words_only

    segment = next(seg for seg in before.script.segments if seg.command == "cp")
    argv, _unknown = argv_of(segment.argv, {"DIR": "/tmp/my build", "BUILD": "/tmp/b"})
    assert argv[2].endswith("/tmp/my")
    assert argv[3].startswith("build")


def test_auto_fix_improves_but_does_not_finish():
    result = fix(BEFORE.read_text(encoding="utf-8"), str(BEFORE))
    assert result.before.score == 0
    assert result.after.counts["block"] < result.before.counts["block"]
    assert result.after.verdict in ("보류", "주의")      # 자동으로 다 고칠 수는 없다
    assert "danger-curl-pipe-shell" in result.manual
