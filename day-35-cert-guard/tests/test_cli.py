"""CLI — check · fix · host · chain · expiry · compare · scan · rules · explain."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cert_guard import cli

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
AT = "2026-12-21T00:00:00Z"
BASE = ["--hostname", "shop.example.test", "--trust", str(EX / "pki/test-root.pem"), "--at", AT]


def run(capsys, argv):
    code = cli.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_check_text_and_json(capsys):
    code, out, err = run(capsys, ["check", str(EX / "before/bundle-bad.pem"), *BASE])
    assert code == 0 and err == ""
    assert "점수 34/100 · 판정 보류" in out
    assert "[private-key-in-bundle]" in out and "[체인]" in out and "[호스트 이름]" in out
    assert "한계:" in out
    code, out, _ = run(capsys, ["check", str(EX / "after/bundle-good.pem"), *BASE, "--json"])
    data = json.loads(out)
    assert code == 0 and data["score"] == 100 and data["verdict"] == "pass"
    assert data["findings"] == []


def test_check_errors(capsys, tmp_path):
    code, out, err = run(capsys, ["check", str(tmp_path / "nope.pem")])
    assert code == 2 and "오류" in err
    code, _, err = run(capsys, ["check", str(EX / "after/bundle-good.pem"), "--at", "언젠가"])
    assert code == 2 and "시각" in err
    code, _, err = run(capsys, ["check", str(EX / "after/bundle-good.pem"), "--trust", "/no/such/roots.pem"])
    assert code == 2


def test_fix_text_and_json(capsys, tmp_path):
    out_file = tmp_path / "good.pem"
    code, out, _ = run(capsys, ["fix", str(EX / "before/bundle-bad.pem"), "--out", str(out_file), *BASE])
    assert code == 0
    assert "점수 34 → 100" in out and "판정 보류 → 통과" in out
    assert "체인 지문 보존: O" in out and "해결 5개" in out
    assert out_file.read_bytes() == (EX / "after/bundle-good.pem").read_bytes()
    # 같은 경로 다시 → 오류 2
    code, _, err = run(capsys, ["fix", str(EX / "before/bundle-bad.pem"), "--out", str(out_file), *BASE])
    assert code == 2 and "이미 있는 파일" in err
    # JSON
    out2 = tmp_path / "good2.pem"
    code, out, _ = run(capsys, ["fix", str(EX / "before/bundle-bad.pem"), "--out", str(out2), *BASE, "--json"])
    data = json.loads(out)
    assert code == 0 and data["before_score"] == 34 and data["after_score"] == 100
    assert data["preserved"] is True and "after" not in data


def test_host_command(capsys):
    code, out, _ = run(capsys, ["host", str(EX / "cases/wildcard.pem"),
                                "--hostname", "a.example.test", "--at", AT, "--trust", str(EX / "pki/test-root.pem")])
    assert code == 0 and "와일드카드 일치" in out and "[host-wildcard-match]" in out
    code, out, _ = run(capsys, ["host", str(EX / "cases/wrong-host.pem"), "--hostname", "shop.example.test",
                                "--at", AT, "--json"])
    data = json.loads(out)
    assert code == 0 and data["match"]["matched"] is False and "host-mismatch" in data["findings"]
    code, out, _ = run(capsys, ["host", str(EX / "after/bundle-good.pem"), "--hostname", "shop.example.test",
                                "--at", AT])
    assert "정확 일치" in out and "걸린 것이 없습니다" not in out and code == 0


def test_chain_and_expiry(capsys):
    code, out, _ = run(capsys, ["chain", str(EX / "before/bundle-bad.pem"), *BASE])
    assert code == 0 and "경로:" in out and "신뢰: O" in out and "한계:" in out
    code, out, _ = run(capsys, ["chain", str(EX / "after/bundle-good.pem"), *BASE, "--json"])
    assert json.loads(out)["chain"]["trusted"] is True
    code, out, _ = run(capsys, ["expiry", str(EX / "after/bundle-good.pem"), "--at", AT])
    assert code == 0 and "71.0일 남음" in out
    code, out, _ = run(capsys, ["expiry", str(EX / "after/bundle-good.pem"), "--at", AT, "--json"])
    rows = json.loads(out)
    assert rows[0]["days_left"] == 71.0


def test_compare_command(capsys):
    code, out, _ = run(capsys, ["compare", str(EX / "before/bundle-bad.pem"),
                                str(EX / "after/bundle-good.pem"), *BASE])
    assert code == 0 and "해결 5개" in out and "리프 지문 보존: O" in out
    code, out, _ = run(capsys, ["compare", str(EX / "before/bundle-bad.pem"),
                                str(EX / "after/bundle-good.pem"), *BASE, "--json"])
    data = json.loads(out)
    assert len(data["resolved"]) == 5 and data["remaining"] == []


def test_scan_command(capsys, tmp_path):
    (tmp_path / "a").mkdir()
    shutil.copy(EX / "after/bundle-good.pem", tmp_path / "a/good.pem")
    shutil.copy(EX / "before/bundle-bad.pem", tmp_path / "bad.crt")
    (tmp_path / "ignore.txt").write_text("hello")
    code, out, _ = run(capsys, ["scan", str(tmp_path), *BASE])
    assert code == 0 and "2개 파일" in out
    assert "100/100 통과" in out and "34/100 보류" in out
    code, out, _ = run(capsys, ["scan", str(tmp_path), *BASE, "--json"])
    rows = json.loads(out)
    assert len(rows) == 2 and {r["verdict"] for r in rows} == {"pass", "hold"}


def test_rules_and_explain(capsys):
    code, out, _ = run(capsys, ["rules"])
    assert code == 0 and "규칙 120종" in out and "private-key-in-bundle" in out
    code, out, _ = run(capsys, ["rules", "--group", "trust"])
    assert "trust-unchecked" in out and "pem-empty" not in out
    code, out, _ = run(capsys, ["explain", "chain-leaf-not-first"])
    assert code == 0 and "괜찮은 조건" in out and "할 일" in out
    code, out, err = run(capsys, ["explain", "no-such-rule"])
    assert code == 1 and "없습니다" in err


def test_module_entrypoint_runs():
    result = subprocess.run([sys.executable, "-m", "cert_guard.cli", "check",
                             str(EX / "after/bundle-good.pem"), *BASE, "--json"],
                            cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert json.loads(result.stdout)["verdict"] == "pass"
