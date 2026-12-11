"""CLI — 종료 코드와 JSON."""

from __future__ import annotations

import json

import pytest

from conftest import AFTER, BEFORE
from k8s_guard.cli import main


def test_check_before_exits_two(capsys):
    assert main(["check", str(BEFORE)]) == 2
    out = capsys.readouterr().out
    assert "판정 보류" in out


def test_check_after_exits_zero(capsys):
    assert main(["check", str(AFTER)]) == 0
    assert "판정 통과" in capsys.readouterr().out


def test_check_json(capsys):
    assert main(["check", str(BEFORE), "--json", "--limit", "2"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] == "보류"
    assert payload["counts"]["block"] >= 1
    assert len(payload["findings"]) == 2


def test_find_severity(capsys):
    assert main(["find", str(BEFORE), "--severity", "block", "--limit", "5"]) == 2
    out = capsys.readouterr().out
    assert "■" in out and "합계 막음" in out


def test_find_nothing(after_bundle):
    assert main(["find", str(AFTER)]) == 0


def test_resources_network_order(capsys):
    for command in ("resources", "network", "order"):
        assert main([command, str(AFTER)]) == 0
        assert capsys.readouterr().out


def test_compare(capsys):
    assert main(["compare", str(BEFORE), str(AFTER)]) == 0
    assert "selector" in capsys.readouterr().out


def test_rules(capsys):
    assert main(["rules", "--area", "보안"]) == 0
    assert "privileged" in capsys.readouterr().out


def test_rule_and_unknown(capsys):
    assert main(["rule", "privileged"]) == 0
    assert "왜:" in capsys.readouterr().out
    assert main(["rule", "nope"]) == 3


def test_missing_path(capsys, tmp_path):
    assert main(["check", str(tmp_path / "nope")]) == 3
    assert "오류" in capsys.readouterr().err


def test_empty_folder(capsys, tmp_path):
    (tmp_path / "empty").mkdir()
    assert main(["check", str(tmp_path / "empty")]) == 3


def test_help_lists_commands(capsys):
    with pytest.raises(SystemExit):
        main([])
