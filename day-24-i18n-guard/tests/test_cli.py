"""CLI — 종료 코드·JSON·고치기·비교."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from conftest import BROKEN, BUDGETS, FIXED, GLOSSARY

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "i18n_guard.cli", *args], cwd=str(cwd),
                          capture_output=True, text=True, check=False)


def test_audit_broken_exit_2():
    result = run("audit", str(BROKEN), "--glossary", str(GLOSSARY), "--budgets", str(BUDGETS))
    assert result.returncode == 2
    assert "판정 보류" in result.stdout


def test_audit_fixed_exit_0():
    result = run("audit", str(FIXED), "--glossary", str(GLOSSARY), "--budgets", str(BUDGETS))
    assert result.returncode == 0
    assert "판정 통과" in result.stdout


def test_audit_json():
    result = run("audit", str(BROKEN), "--json", "--limit", "5")
    payload = json.loads(result.stdout)
    assert payload["verdict"] == "보류"
    assert isinstance(payload["score"], int)
    assert len(payload["findings"]) == 5


def test_audit_warn_exit_1(tmp_path):
    (tmp_path / "en.json").write_text('{"a": "Upgrade now"}', encoding="utf-8")
    (tmp_path / "ko.json").write_text('{"a": "지금 바로 업그레이드하세요"}', encoding="utf-8")
    case = tmp_path / "case"
    case.mkdir()
    (case / "en.json").write_text('{"a": "Upgrade now"}', encoding="utf-8")
    (case / "ko.json").write_text('{"a": "지금 바로 업그레이드하세요"}', encoding="utf-8")
    budgets = tmp_path / "budgets.json"
    budgets.write_text('{"keys": {"a": {"ko": 6}}}', encoding="utf-8")
    result = run("audit", str(case), "--budgets", str(budgets))
    assert result.returncode == 1
    assert "판정 주의" in result.stdout


def test_audit_missing_path_exit_3():
    result = run("audit", "/no/such/path")
    assert result.returncode == 3
    assert "오류" in result.stderr


def test_fix_command(tmp_path):
    out = tmp_path / "out"
    result = run("fix", str(BROKEN), "--out", str(out))
    assert result.returncode == 0
    assert "추가한 키" in result.stdout
    assert (out / "messages/de.json").exists()


def test_fix_refuses_inside(tmp_path):
    result = run("fix", str(FIXED), "--out", str(FIXED / "inside"))
    assert result.returncode == 3


def test_compare_command():
    result = run("compare", str(BROKEN), str(FIXED))
    assert result.returncode == 0
    assert "→" in result.stdout


def test_rules_command():
    result = run("rules", "--area", "상태")
    assert result.returncode == 0
    assert "state-new" in result.stdout


def test_rule_command():
    result = run("rule", "plural-missing-other")
    assert result.returncode == 0
    assert "other" in result.stdout


def test_rule_unknown_exit_3():
    result = run("rule", "nope")
    assert result.returncode == 3
