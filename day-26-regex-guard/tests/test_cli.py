"""CLI — 종료 코드까지 CI 게이트로 쓸 수 있는지."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import cli  # noqa: E402

from conftest import AFTER, BEFORE  # noqa: E402


def test_check_before_exits_2(capsys):
    assert cli.main(["check", str(BEFORE), "--no-measure"]) == 2
    out = capsys.readouterr().out
    assert "판정 보류" in out


def test_check_after_exits_0(capsys):
    assert cli.main(["check", str(AFTER), "--no-measure"]) == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_verbose_lists_patterns(capsys):
    cli.main(["check", str(AFTER), "--no-measure", "--verbose"])
    assert "email" in capsys.readouterr().out


def test_check_json(capsys):
    cli.main(["check", str(AFTER), "--no-measure", "--json"])
    text = capsys.readouterr().out
    payload = json.loads(text[text.index("{"):])
    assert payload["score"] == 100


def test_check_risky_measures(capsys):
    cli.main(["check", str(BEFORE), "--timeout", "0.08"])
    assert "실측" in capsys.readouterr().out


def test_find_severity_filter(capsys):
    cli.main(["find", str(BEFORE), "--no-measure", "--severity", "block"])
    out = capsys.readouterr().out
    assert "■" in out


def test_find_area_filter(capsys):
    cli.main(["find", str(BEFORE), "--no-measure", "--area", "앵커"])
    assert "anchor" in capsys.readouterr().out


def test_find_pattern_filter(capsys):
    cli.main(["find", str(BEFORE), "--no-measure", "--pattern", "tags"])
    out = capsys.readouterr().out
    assert "tags" in out


def test_measure_command(capsys):
    cli.main(["measure", str(AFTER), "--timeout", "0.05"])
    assert "실측" in capsys.readouterr().out


def test_attack_command(capsys):
    cli.main(["attack", str(BEFORE), "--name", "tags", "--timeout", "0.08"])
    assert "tags" in capsys.readouterr().out


def test_fix_command(capsys):
    cli.main(["fix", str(BEFORE), "--no-measure", "--name", "email"])
    assert "dollar-to-Z" in capsys.readouterr().out


def test_fix_command_all(capsys):
    cli.main(["fix", str(BEFORE), "--no-measure"])
    assert "수정 후보" in capsys.readouterr().out


def test_compare_command(capsys):
    cli.main(["compare", str(BEFORE), str(AFTER), "--timeout", "0.08"])
    out = capsys.readouterr().out
    assert "100/100" in out


def test_rules_command(capsys):
    cli.main(["rules"])
    out = capsys.readouterr().out
    assert "합계 75종" in out


def test_rules_by_area(capsys):
    cli.main(["rules", "--area", "앵커"])
    out = capsys.readouterr().out
    assert "anchor-dollar-newline" in out and "문법" not in out


def test_rule_detail(capsys):
    cli.main(["rules", "--rule", "backtrack-nested-repeat"])
    out = capsys.readouterr().out
    assert "왜:" in out and "고치기:" in out


def test_overview_command(capsys):
    cli.main(["overview", str(AFTER), "--no-measure"])
    assert "모르는 것" in capsys.readouterr().out


def test_missing_path_exit():
    try:
        cli.main(["check", "/nonexistent/x.txt"])
    except FileNotFoundError:
        return
    raise AssertionError("FileNotFoundError 가 나야 한다")
