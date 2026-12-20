"""CLI — 실제 서브프로세스로 명령을 돌린다."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ics_guard import cli

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before/invite-bad.ics"
AFTER = EXAMPLES / "after/invite-good.ics"
DST = EXAMPLES / "cases/dst-series.ics"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "ics_guard.cli", *args], cwd=ROOT,
                          capture_output=True, text=True, timeout=60)


def test_check_text():
    r = run("check", str(BEFORE))
    assert r.returncode == 0
    assert "점수 0/100 · 판정 보류" in r.stdout and "missing-version" in r.stdout
    assert "한계:" in r.stdout


def test_check_json():
    r = run("check", str(BEFORE), "--json")
    data = json.loads(r.stdout)
    assert data["score"] == 0 and data["verdict"] == "hold" and len(data["findings"]) == 9


def test_check_clean():
    r = run("check", str(AFTER))
    assert "100/100 · 판정 통과" in r.stdout and "걸린 것이 없습니다." in r.stdout


def test_fix_command(tmp_path):
    out = tmp_path / "fixed.ics"
    r = run("fix", str(BEFORE), "--out", str(out))
    assert r.returncode == 0
    assert "점수 0 → 100" in r.stdout and "의미 보존(회차 지문): O" in r.stdout
    assert out.exists()
    again = run("fix", str(BEFORE), "--out", str(out))
    assert again.returncode == 2 and "오류" in again.stderr


def test_occurrences_command():
    r = run("occurrences", str(DST), "--from", "2026-03-01", "--to", "2026-03-25", "--json")
    data = json.loads(r.stdout)
    assert [o["utc_iso"] for o in data["active"]] == [
        "2026-03-02T14:00:00Z", "2026-03-09T13:00:00Z", "2026-03-16T13:00:00Z", "2026-03-23T13:00:00Z"]
    text = run("occurrences", str(DST), "--from", "2026-03-01", "--to", "2026-03-25")
    assert "활성 4 · 취소 0" in text.stdout


def test_zones_command():
    r = run("zones", str(DST), "--zones", "UTC,Asia/Seoul")
    assert "Asia/Seoul" in r.stdout and "+0900" in r.stdout
    data = json.loads(run("zones", str(DST), "--zones", "UTC", "--json").stdout)
    assert data[0]["zone"] == "UTC"


def test_compare_command():
    r = run("compare", str(BEFORE), str(AFTER))
    assert "점수 0 → 100" in r.stdout and "해결 9개" in r.stdout


def test_scan_command(tmp_path):
    (tmp_path / "a.ics").write_bytes(BEFORE.read_bytes())
    (tmp_path / "b.ics").write_bytes(AFTER.read_bytes())
    r = run("scan", str(tmp_path))
    assert r.returncode == 0 and "2개 파일" in r.stdout
    data = json.loads(run("scan", str(tmp_path), "--json").stdout)
    assert len(data) == 2


def test_rules_and_explain():
    r = run("rules", "--group", "alarm")
    assert "valarm-action-missing" in r.stdout and "규칙 110종" in r.stdout
    e = run("explain", "dst-shift-in-series")
    assert e.returncode == 0 and "괜찮은 조건" in e.stdout
    bad = run("explain", "no-such-rule")
    assert bad.returncode == 1


def test_missing_file_exit_2():
    r = run("check", "/no/such/file.ics")
    assert r.returncode == 2 and "오류" in r.stderr


def test_main_in_process(tmp_path, capsys):
    assert cli.main(["check", str(AFTER), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["score"] == 100
    assert cli.main(["check", "/no/such/file.ics"]) == 2


def test_parser_defaults():
    p = cli.build_parser()
    args = p.parse_args(["occurrences", "x.ics", "--days", "7"])
    assert args.days == 7 and args.max == 200
