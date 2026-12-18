"""고치기 — 자동으로 고치는 것만, 원본은 그대로, 고친 뒤 다시 잰다."""

from __future__ import annotations

from pathlib import Path

import pytest

from shell_guard.audit import audit
from shell_guard.fix import AUTO_RULES, compare, fix, write_fixed

BASH = "#!/usr/bin/env bash\n"

SOURCE = """#!/bin/bash
DIR=$1
mkdir -p $DIR
cp -r $DIR/out/* $DIR/backup
cd $DIR
read answer
local rev=$(cat VERSION)
"""


def test_shebang_is_rewritten():
    result = fix(SOURCE)
    assert result.fixed.startswith("#!/usr/bin/env bash")


def test_set_line_is_inserted_once():
    result = fix(SOURCE)
    assert "set -euo pipefail" in result.fixed
    assert result.fixed.count("set -euo pipefail") == 1


def test_set_line_not_added_twice_when_present():
    source = BASH + "set -euo pipefail\necho hi\n"
    assert fix(source).fixed.count("set -euo pipefail") == 1


def test_unquoted_expansion_gets_quoted():
    result = fix(BASH + "cp -r $SRC/out/* $DST\n")
    assert '"$SRC"/out/*' in result.fixed
    assert '"$DST"' in result.fixed


def test_glob_after_expansion_stays_out_of_quotes():
    fixed = fix(BASH + "rm -rf $DIR/*\n").fixed
    assert fixed.count('"$DIR"/*') == 1


def test_read_gets_r():
    assert "read -r answer" in fix(BASH + "read answer\n").fixed


def test_read_with_option_gets_r_first():
    fixed = fix(BASH + "read -p 'ok? ' answer\n").fixed
    assert "read -r -p" in fixed


def test_local_mask_is_split():
    fixed = fix(BASH + "f() {\n  local x=$(date)\n  echo \"$x\"\n}\n").fixed
    assert "local x\n" in fixed.replace("  local x", "local x")
    assert "x=$(date)" in fixed


def test_toplevel_local_is_dropped():
    fixed = fix(BASH + "local x=1\n").fixed
    assert "local x" not in fixed
    assert "x=1" in fixed


def test_mktemp_gets_trap():
    fixed = fix(BASH + "tmp=$(mktemp -d)\necho \"$tmp\"\n").fixed
    assert "trap 'rm -rf -- \"$tmp\"' EXIT" in fixed


def test_no_trap_added_when_one_exists():
    source = BASH + "tmp=$(mktemp -d)\ntrap 'rm -rf \"$tmp\"' EXIT\n"
    assert fix(source).fixed.count("trap ") == 1


def test_changes_record_before_and_after():
    result = fix(BASH + "read answer\n")
    change = next(c for c in result.changes if c.rule == "flow-read-no-r")
    assert change.before.strip() == "read answer"
    assert change.after.strip() == "read -r answer"


def test_after_is_reaudited_and_better():
    result = fix(SOURCE)
    assert result.after.score > result.before.score
    assert result.after.counts["block"] < result.before.counts["block"]


def test_auto_rules_only():
    for change in fix(SOURCE).changes:
        assert change.rule in AUTO_RULES


def test_manual_list_is_not_auto():
    result = fix(SOURCE + "sed -i 's/a/b/' f\n")
    assert isinstance(result.auto_count, int)
    assert set(result.manual) <= set(result.before.rules_hit)
    assert "port-sed-i" in result.manual


def test_write_fixed_creates_new_file(tmp_path):
    target = tmp_path / "fixed.sh"
    write_fixed(fix(SOURCE), str(target))
    assert target.exists()
    assert target.stat().st_mode & 0o111


def test_write_fixed_refuses_to_overwrite_original(tmp_path):
    original = tmp_path / "deploy.sh"
    original.write_text(SOURCE, encoding="utf-8")
    with pytest.raises(ValueError):
        write_fixed(fix(SOURCE), str(original), str(original))
    assert original.read_text(encoding="utf-8") == SOURCE


def test_fixed_file_is_valid_enough_to_parse():
    fixed = fix(SOURCE).fixed
    assert audit(fixed).script.errors == []


def test_no_source_line_disappears():
    result = fix(SOURCE)
    comparison = compare(result.before, result.after, result.source, result.fixed,
                         [c.before for c in result.changes])
    assert comparison.lost_lines == []


def test_compare_reports_resolved_and_introduced():
    result = fix(SOURCE)
    comparison = compare(result.before, result.after, result.source, result.fixed,
                         [c.before for c in result.changes])
    assert "head-no-errexit" in comparison.resolved
    assert comparison.introduced == []


def test_compare_detects_lost_lines():
    before = audit(BASH + "echo keep\necho gone\n")
    after = audit(BASH + "echo keep\n")
    comparison = compare(before, after, "#!/usr/bin/env bash\necho keep\necho gone\n",
                         "#!/usr/bin/env bash\necho keep\n")
    assert comparison.lost_lines == ["echo gone"]


def test_fix_is_idempotent_after_first_pass():
    once = fix(SOURCE).fixed
    twice = fix(once).fixed
    assert once == twice
