"""CLI — exit code 0/1/2, JSON, fix, explain, diff, rules."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import AFTER_ID, AFTER_TRUST, BEFORE_ID, BEFORE_TRUST, OBJECT_ARN, policy

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "iam_guard.cli", *args], cwd=str(cwd or ROOT),
                          capture_output=True, text=True, timeout=120)


def test_check_exit_codes_and_output():
    ok = run("check", AFTER_ID)
    assert ok.returncode == 0 and "100/100" in ok.stdout and "판정 통과" in ok.stdout
    warn = run("check", AFTER_ID, "--json")
    assert warn.returncode == 0 and json.loads(warn.stdout)["verdict"] == "pass"
    bad = run("check", BEFORE_ID)
    assert bad.returncode == 2 and "0/100" in bad.stdout and "판정 보류" in bad.stdout
    assert "risk-admin-star" in bad.stdout


def test_check_json_and_filters():
    res = run("check", BEFORE_ID, "--json", "--areas")
    payload = json.loads(res.stdout)
    assert payload["score"] == 0 and payload["verdict"] == "hold"
    assert payload["counts"]["block"] == 13
    assert payload["kind"] == "mixed"
    assert len(payload["findings"]) == 48
    assert all("rule" in f and "severity" in f for f in payload["findings"])
    filtered = run("check", BEFORE_ID, "--severity", "block", "--limit", "3")
    assert filtered.stdout.count("■ [") == 3 and "나머지 10건" in filtered.stdout
    grouped = run("check", BEFORE_ID, "--grouped", "--limit", "4")
    assert "×" in grouped.stdout and "나머지 규칙" in grouped.stdout


def test_gate_command():
    assert run("gate", AFTER_ID).returncode == 0
    assert "GATE: 통과 (PASS)" in run("gate", AFTER_ID).stdout
    assert run("gate", BEFORE_TRUST, "--context", "trust").returncode == 2
    assert "GATE: 보류 (FAIL)" in run("gate", BEFORE_TRUST, "--context", "trust").stdout
    warn_doc = run("gate", "--json", BEFORE_TRUST, "--context", "trust")
    assert json.loads(warn_doc.stdout)["verdict"] == "hold"


def test_fix_cli_writes_new_file(tmp_path):
    out = tmp_path / "fixed.json"
    res = run("fix", BEFORE_ID, "--out", str(out))
    assert res.returncode == 2 and "새 파일에 썼습니다" in res.stdout
    assert "자동 적용 9건" in res.stdout and "해결 7종(지적 9건)" in res.stdout
    assert out.exists()
    again = run("fix", BEFORE_ID, "--out", str(out))
    assert again.returncode == 1 and "이미 있습니다" in again.stdout
    dry = run("fix", BEFORE_ID, "--dry")
    assert dry.returncode == 0 and "자동 수정 9건" in dry.stdout
    no_out = run("fix", BEFORE_ID)
    assert no_out.returncode == 1 and "--out" in no_out.stdout
    clean = run("fix", AFTER_ID, "--dry")
    assert clean.returncode == 0 and "고칠 것이 없습니다" in clean.stdout


def test_fix_cli_refuses_broken_json(tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    res = run("fix", str(broken), "--out", str(tmp_path / "x.json"))
    assert res.returncode == 1 and "고칠 수 없다" in res.stdout


def test_explain_and_expand():
    known = run("explain", "s3:GetObject")
    assert known.returncode == 0 and "읽기" in known.stdout
    perm = run("explain", "iam:AttachRolePolicy")
    assert perm.returncode == 0 and "권한 관리" in perm.stdout
    typo = run("explain", "s3:GetObjct")
    assert typo.returncode == 1 and "s3:GetObject" in typo.stdout
    svc = run("expand", "iam:*")
    assert svc.returncode == 0 and "개 액션" in svc.stdout and "권한 관리" in svc.stdout
    star = run("explain", "*")
    assert star.returncode == 0 and "서비스" in star.stdout
    none = run("expand", "s3:Zzz*")
    assert none.returncode == 1


def test_actions_report_trust_size_diff():
    acts = run("actions", BEFORE_ID, "--limit", "5")
    assert acts.returncode == 0 and "s3:GetObjct" in acts.stdout
    tr = run("trust", AFTER_TRUST, "--context", "trust")
    assert tr.returncode == 0 and "sts:AssumeRoleWithWebIdentity" in tr.stdout
    sz = run("size", AFTER_ID)
    assert sz.returncode == 0 and "6,144" in sz.stdout and "%" in sz.stdout
    sz2 = run("size", AFTER_ID, "--context", "user-inline")
    assert "2,048" in sz2.stdout
    df = run("diff", BEFORE_ID, AFTER_ID)
    assert df.returncode == 0 and "추가" in df.stdout and "삭제" in df.stdout


def test_report_command():
    res = run("report", AFTER_ID, "--limit", "5")
    assert res.returncode == 0
    for section in ("## 문장", "## 와일드카드", "## 리소스", "## 주체", "## 조건"):
        assert section in res.stdout


def test_rules_and_overview():
    res = run("rules")
    assert res.returncode == 0 and "규칙 128종" in res.stdout and "risk-admin-star" in res.stdout
    res = run("rules", "--area", "trust")
    assert "trust-service-confused-deputy" in res.stdout and "risk-admin-star" not in res.stdout
    assert run("rules", "--area", "nope").returncode == 1
    one = run("explain-rule", "res-arn-s3-shaped")
    assert one.returncode == 0 and "영역: res" in one.stdout
    assert run("explain-rule", "nope").returncode == 1
    ov = run("overview")
    assert ov.returncode == 0 and "iam-guard" in ov.stdout and "하지 않는 것" in ov.stdout


def test_missing_file_and_bad_kind(tmp_path):
    missing = run("check", str(tmp_path / "nope.json"))
    assert missing.returncode == 1 and "오류:" in missing.stdout
    bad = run("check", AFTER_ID, "--kind", "nope")
    assert bad.returncode == 2  # argparse 가 선택지 밖 값을 거부한다


def test_stdin_not_needed_but_docs_examples_run(tmp_path):
    p = tmp_path / "p.json"
    p.write_text(policy({"Effect": "Allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN}), encoding="utf-8")
    res = run("check", str(p))
    assert res.returncode == 0 and "100/100" in res.stdout
