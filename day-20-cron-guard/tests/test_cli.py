"""CLI — 종료 코드와 출력. 진짜 프로세스로 띄워서 본다."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "cron_guard.cli", *args], cwd=str(cwd or ROOT),
                          capture_output=True, text=True, encoding="utf-8")


@pytest.fixture
def before() -> Path:
    return EXAMPLES / "crontab.before"


@pytest.fixture
def after() -> Path:
    return EXAMPLES / "crontab.after"


class TestCheck:
    def test_before_is_hold(self, before: Path):
        result = run("check", str(before))
        assert result.returncode == 2
        assert "판정 보류" in result.stdout

    def test_after_is_pass(self, after: Path):
        result = run("check", str(after))
        assert result.returncode == 0
        assert "판정 통과" in result.stdout

    def test_severity_block_only(self, before: Path):
        result = run("check", str(before), "--severity", "block")
        assert "secret-in-command" in result.stdout
        assert "dom-dow-or" not in result.stdout

    def test_json(self, before: Path):
        result = run("check", str(before), "--json")
        payload = json.loads(result.stdout[result.stdout.index("{"):])
        assert payload["kind"] == "crontab"
        assert payload["verdict"] == "보류"
        assert payload["findings"]

    def test_with_collisions(self, before: Path):
        result = run("check", str(before), "--days", "14")
        assert "같은 분에 시작하는 순간" in result.stdout

    def test_workflow_before(self):
        result = run("workflow", str(EXAMPLES / "nightly.before.yml"))
        assert result.returncode == 2
        assert "gha-under-5min" in result.stdout

    def test_workflow_after(self):
        result = run("workflow", str(EXAMPLES / "nightly.after.yml"))
        assert result.returncode == 0

    def test_missing_file(self):
        result = run("check", "/nope/crontab")
        assert result.returncode == 2
        assert "오류" in result.stderr


class TestOther:
    def test_next(self, after: Path):
        result = run("next", str(after), "--count", "2")
        assert result.returncode == 0
        assert "매일 03:00" in result.stdout

    def test_calendar(self, before: Path):
        result = run("calendar", str(before), "--year", "2027", "--job", "0 4 1")
        assert result.returncode == 0
        assert "실행 61회" in result.stdout

    def test_collisions(self, before: Path):
        result = run("collisions", str(before), "--days", "7")
        assert result.returncode == 0
        assert "최대 동시 실행" in result.stdout

    def test_compare(self, before: Path, after: Path):
        result = run("compare", str(before), str(after), "--days", "30")
        assert result.returncode == 0
        assert "실행" in result.stdout

    def test_explain(self):
        result = run("explain", "0 0 1 * 1")
        assert result.returncode == 0
        assert "매월 1일 또는 매주 월요일" in result.stdout
        assert "dom-dow-or" in result.stdout

    def test_explain_shows_utc_equivalent(self):
        result = run("explain", "0 9 * * *")
        assert "UTC 로 적으면: 0 0 * * *" in result.stdout

    def test_explain_broken(self):
        result = run("explain", "0 0 9 * * *")
        assert "■" in result.stdout

    def test_ics(self, after: Path, tmp_path: Path):
        out = tmp_path / "runs.ics"
        result = run("ics", str(after), "--out", str(out), "--days", "7")
        assert result.returncode == 0
        assert out.exists()
        assert "VEVENT" in result.stdout

    def test_ics_refuses_existing(self, after: Path, tmp_path: Path):
        out = tmp_path / "runs.ics"
        out.write_text("x", encoding="utf-8")
        result = run("ics", str(after), "--out", str(out))
        assert result.returncode == 2
        assert "이미 있습니다" in result.stderr

    def test_rules_area(self):
        result = run("rules", "--area", "의미")
        assert result.returncode == 0
        assert "dom-dow-or" in result.stdout

    def test_rules_one(self):
        result = run("rules", "--rule", "dst-gap")
        assert result.returncode == 0
        assert "서머타임" in result.stdout

    def test_rules_unknown(self):
        assert run("rules", "--rule", "nope").returncode == 1

    def test_no_arguments(self):
        result = run()
        assert result.returncode == 0
        assert "cron-guard" in result.stdout
