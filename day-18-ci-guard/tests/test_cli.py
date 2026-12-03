"""명령줄 — 종료 코드가 판정을 그대로 말하는지, JSON·SARIF 이 유효한지."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ci_guard.cli import main

CLEAN = """
on: push
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
        with:
          persist-credentials: false
      - run: pytest
"""

WARN = """
on: push
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v4
"""

BLOCK = """
on: pull_request_target
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo "${{ github.event.pull_request.title }}"
"""


@pytest.fixture
def files(tmp_path):
    for name, text in (("clean.yml", CLEAN), ("warn.yml", WARN), ("block.yml", BLOCK)):
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def run(capsys, *args):
    code = main(list(args))
    out = capsys.readouterr().out
    return code, out


class TestCheck:
    def test_clean_exit_0(self, files, capsys):
        code, out = run(capsys, "check", str(files / "clean.yml"))
        assert code == 0
        assert "판정 통과" in out

    def test_warn_exit_1(self, files, capsys):
        code, out = run(capsys, "check", str(files / "warn.yml"))
        assert code == 1
        assert "판정 주의" in out

    def test_block_exit_2(self, files, capsys):
        code, out = run(capsys, "check", str(files / "block.yml"))
        assert code == 2
        assert "판정 보류" in out

    def test_json(self, files, capsys):
        code, out = run(capsys, "check", str(files / "block.yml"), "--json")
        data = json.loads(out)
        assert data["verdict"] == "보류"
        assert code == 2

    def test_severity_filter(self, files, capsys):
        code, out = run(capsys, "check", str(files / "block.yml"), "--severity", "block")
        assert "unpinned-tag" not in out

    def test_ignore(self, files, capsys):
        code, out = run(capsys, "check", str(files / "warn.yml"), "--ignore", "unpinned-tag")
        assert "unpinned-tag" not in out

    def test_missing_file(self, tmp_path, capsys):
        code, out = run(capsys, "check", str(tmp_path / "nope.yml"))
        assert code == 3


class TestScan:
    def test_folder(self, files, capsys):
        code, out = run(capsys, "scan", str(files))
        assert "파일 3개" in out
        assert code == 2

    def test_sarif(self, files, capsys):
        code, out = run(capsys, "scan", str(files), "--sarif")
        data = json.loads(out)
        assert data["version"] == "2.1.0"
        assert code == 2

    def test_json(self, files, capsys):
        code, out = run(capsys, "scan", str(files), "--json")
        data = json.loads(out)
        assert len(data) == 3


class TestReports:
    def test_jobs(self, files, capsys):
        code, out = run(capsys, "jobs", str(files / "block.yml"))
        assert "■ a" in out

    def test_uses(self, files, capsys):
        code, out = run(capsys, "uses", str(files / "warn.yml"))
        assert "actions/checkout" in out

    def test_inject(self, files, capsys):
        code, out = run(capsys, "inject", str(files / "block.yml"))
        assert "pull_request.title" in out

    def test_secrets(self, files, capsys):
        code, out = run(capsys, "secrets", str(files / "clean.yml"))
        assert "없습니다" in out

    def test_plan(self, tmp_path, capsys):
        path = tmp_path / "w.yml"
        path.write_text("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n",
                        encoding="utf-8")
        code, out = run(capsys, "plan", str(path))
        assert "add-default-permissions" in out


class TestRulesAndExplain:
    def test_rules(self, capsys):
        code, out = run(capsys, "rules")
        assert code == 0
        assert "규칙 62종" in out

    def test_rules_domain(self, capsys):
        code, out = run(capsys, "rules", "--domain", "시크릿")
        assert "hardcoded-credential" in out
        assert "pr-target" not in out

    def test_explain(self, capsys):
        code, out = run(capsys, "explain", "unpinned-tag")
        assert code == 0
        assert "왜:" in out

    def test_explain_unknown(self, capsys):
        code, out = run(capsys, "explain", "nope")
        assert code == 3


class TestFixAndCompare:
    def test_fix(self, files, tmp_path, capsys):
        (files / "noperm.yml").write_text(
            "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n",
            encoding="utf-8")
        code, out = run(capsys, "fix", str(files / "noperm.yml"), "--out", str(tmp_path / "out.yml"))
        assert code == 0
        assert (tmp_path / "out.yml").exists()
        assert "원본은 그대로" in out

    def test_fix_nothing_to_do(self, files, tmp_path, capsys):
        code, out = run(capsys, "fix", str(files / "clean.yml"), "--out", str(tmp_path / "out.yml"))
        assert code == 3

    def test_compare(self, files, tmp_path, capsys):
        (files / "noperm.yml").write_text(
            "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n",
            encoding="utf-8")
        run(capsys, "fix", str(files / "noperm.yml"), "--out", str(tmp_path / "out.yml"))
        code, out = run(capsys, "compare", str(files / "noperm.yml"), str(tmp_path / "out.yml"))
        assert code == 0
        assert "점수" in out

    def test_pin(self, files, capsys):
        code, out = run(capsys, "pin", str(files / "warn.yml"))
        assert "gh api repos/actions/checkout/commits/v4" in out

    def test_pin_none(self, files, capsys):
        code, out = run(capsys, "pin", str(files / "clean.yml"))
        assert "없습니다" in out
