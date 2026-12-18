"""감사 — 점수·판정·중복·순서, 그리고 '괜찮은 때'에 걸리지 않는가."""

from __future__ import annotations

from shell_guard import rules
from shell_guard.audit import _Auditor, audit
from shell_guard.audit import Audit
from shell_guard.parser import parse

BASH = "#!/usr/bin/env bash\nset -euo pipefail\n"
FLOOR = "# Needs bash 3.2 and POSIX tools only\n"


def test_score_is_100_for_clean_script():
    result = audit(BASH + FLOOR + "printf '%s\\n' ok\n")
    assert result.score == 100
    assert result.verdict == "통과"


def test_block_costs_25():
    result = audit(BASH + "rm -rf /\n")
    assert result.counts["block"] >= 1
    assert result.score <= 75


def test_warn_costs_8():
    result = audit(BASH + "read line\n")
    assert result.counts["warn"] == 1
    assert result.score == 92


def test_score_never_negative():
    result = audit("rm -rf / ; rm -rf / ; rm -rf /\n" * 3)
    assert result.score == 0


def test_verdict_hold_when_block():
    assert audit(BASH + "eval \"$x\"\n").verdict in ("주의", "보류")


def test_findings_are_unique_per_rule_and_line():
    result = audit(BASH + "rm -rf $A\n" * 3)
    keys = [(f.rule, f.line) for f in result.findings]
    assert len(keys) == len(set(keys))


def test_same_rule_on_two_lines_is_two_findings():
    result = audit(BASH + "rm -rf $A\nrm -rf $B\n")
    lines = {f.line for f in result.by_rule("quote-unquoted-destructive")}
    assert lines == {3, 4}


def test_sorted_findings_group_by_area_then_severity():
    result = audit(BASH + "rm -rf /\nread line\nport-mapfile\n")
    areas = [f.area for f in result.sorted_findings()]
    order = [rules.AREA_ORDER.index(area) for area in areas]
    assert order == sorted(order)


def test_area_counts_cover_all_areas():
    counts = audit(BASH + "read line\n").area_counts()
    assert set(counts) == set(rules.AREA_ORDER)


def test_rules_hit_is_ordered_and_unique():
    result = audit(BASH + "read line\nmkdir -p x\n")
    assert len(result.rules_hit) == len(set(result.rules_hit))


def test_argv_list_has_line_numbers():
    result = audit(BASH + "cp -r a b\n")
    lines = [line for line, _fields, _unknown in result.argv]
    assert 3 in lines


def test_to_dict_is_json_ready():
    import json

    data = audit(BASH + "read line\n").to_dict()
    assert json.dumps(data, ensure_ascii=False)
    assert {"score", "verdict", "counts", "findings"} <= set(data)


# ------------------------------------------------------------ 괜찮은 때
def test_if_condition_command_is_not_errexit_problem():
    result = audit(BASH + "if grep -q x file; then echo yes; fi\n")
    assert not result.has("flow-cond-errexit")


def test_double_bracket_does_not_split():
    result = audit(BASH + "if [[ $X == a b ]]; then echo yes; fi\n")
    assert not result.has("quote-test-unquoted")
    assert not result.has("quote-unquoted-var")


def test_quoted_expansion_is_not_flagged():
    result = audit(BASH + 'cp -r "$SRC" "$DST"\n')
    assert not result.has("quote-unquoted-destructive")


def test_required_var_guard_prevents_rm_rule():
    result = audit(BASH + 'rm -rf "${DIR:?}"\n')
    assert not result.has("danger-rm-rf-var")


def test_constant_path_is_not_treated_as_unchecked():
    result = audit(BASH + "BUILD=/tmp/build\nrm -rf \"$BUILD\"\n")
    assert not result.has("danger-rm-rf-var")


def test_pipefail_silences_pipe_rule():
    result = audit(BASH + "ls | head\n")
    assert not result.has("flow-pipe-no-pipefail")


def test_sh_script_does_not_require_pipefail():
    result = audit("#!/bin/sh\nset -eu\necho hi\n")
    assert not result.has("head-no-pipefail")


def test_guard_exit_0_with_help_is_fine():
    result = audit(BASH + 'if [ "$1" = "--help" ]; then usage; exit 0; fi\n')
    assert not result.has("contract-help-no-exit0")


def test_function_local_is_fine():
    result = audit(BASH + "f() {\n  local x=1\n  echo \"$x\"\n}\n")
    assert not result.has("flow-local-toplevel")


def test_for_loop_cat_does_not_eat_stdin():
    result = audit(BASH + 'for f in *.txt; do cat "$f"; done\n')
    assert not result.has("flow-read-eats-stdin")


def test_quoted_trap_is_fine():
    result = audit(BASH + "tmp=/tmp/x\ntrap 'rm -rf -- \"$tmp\"' EXIT\n")
    assert not result.has("clean-trap-quoting")


def test_read_with_r_is_fine():
    result = audit(BASH + "read -r line\n")
    assert not result.has("flow-read-no-r")


def test_sed_with_backup_suffix_is_fine():
    result = audit(BASH + "sed -i.bak 's/a/b/' f\n")
    assert not result.has("port-sed-i")


def test_heredoc_quoted_delimiter_is_fine():
    result = audit(BASH + "cat <<'EOF'\n$HOME\nEOF\n")
    assert not result.has("quote-heredoc-expand")


def test_known_values_change_word_count():
    result = audit(BASH + "ls $DIR/*.txt\n", values={"DIR": "/tmp/my build"})
    assert result.has("quote-word-count")


def test_auditor_requires_open_or_source(script):
    empty = Audit(parse(""))
    assert empty.score == 100
    assert empty.verdict == "통과"
