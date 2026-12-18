"""규칙 배터리 — 99종 전부가 각자의 스크립트에서 걸린다.

이 테스트가 깨지는 경우는 둘이다: 규칙을 추가하고 `rule_battery.py` 에 스크립트를
안 넣었거나, 규칙이 더 이상 자기 사례를 잡지 못하거나. 둘 다 올리면 안 되는 상태다.
"""

from __future__ import annotations

import pytest

from rule_battery import RULE_CASES, RULE_VALUES
from shell_guard import rules
from shell_guard.audit import audit


def test_battery_covers_every_rule():
    missing = [rule for rule in rules.RULES if rule not in RULE_CASES]
    assert missing == []


def test_battery_has_no_unknown_rules():
    assert [rule for rule in RULE_CASES if rule not in rules.RULES] == []


@pytest.mark.parametrize("rule_id", sorted(RULE_CASES))
def test_rule_fires_on_its_case(rule_id):
    result = audit(RULE_CASES[rule_id], values=RULE_VALUES.get(rule_id))
    assert rule_id in result.rules_hit, sorted(result.rules_hit)


@pytest.mark.parametrize("rule_id", sorted(RULE_CASES))
def test_rule_case_reports_a_line(rule_id):
    result = audit(RULE_CASES[rule_id], values=RULE_VALUES.get(rule_id))
    for finding in result.by_rule(rule_id):
        assert finding.line >= 1
        assert finding.title


def test_clean_script_has_no_block_or_warn():
    clean = """#!/usr/bin/env bash
# Needs bash 3.2 and POSIX tools only
set -euo pipefail
usage() {
  cat >&2 <<'USAGE'
usage: clean.sh FILE
USAGE
}
if [ "$#" -lt 1 ]; then
  usage
  exit 2
fi
file=$1
if [ ! -r "$file" ]; then
  printf '%s\\n' "error: cannot read $file" >&2
  exit 1
fi
printf '%s\\n' "$(wc -l < "$file")"
"""
    result = audit(clean)
    assert result.counts["block"] == 0
    assert result.counts["warn"] == 0
    assert result.verdict == "통과"
