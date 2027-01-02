from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import AFTER_DIR, BEFORE_ACL, BEFORE_CONF, BEFORE_DIR

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "redis_guard.cli", *args], cwd=str(cwd or ROOT),
                          capture_output=True, text=True, timeout=120)


def test_check_exit_codes_and_output():
    ok = run("check", str(AFTER_DIR))
    assert ok.returncode == 0 and "100/100" in ok.stdout and "판정 통과" in ok.stdout
    bad = run("check", str(BEFORE_DIR))
    assert bad.returncode == 2 and "0/100" in bad.stdout and "판정 보류" in bad.stdout
    assert "file-aclfile-and-user" in bad.stdout


def test_check_json_filters_grouped_areas():
    res = run("check", str(BEFORE_DIR), "--json")
    payload = json.loads(res.stdout)
    assert res.returncode == 2 and payload["score"] == 0 and payload["verdict"] == "hold"
    assert payload["counts"]["block"] == 17 and len(payload["findings"]) == 112
    assert payload["rule_count"] == 133
    filtered = run("check", str(BEFORE_DIR), "--severity", "block", "--limit", "3")
    assert filtered.stdout.count("■ [") == 3 and "나머지 14건" in filtered.stdout
    grouped = run("check", str(BEFORE_DIR), "--grouped", "--limit", "4")
    assert "×" in grouped.stdout and "나머지 규칙" in grouped.stdout
    areas = run("check", str(BEFORE_DIR), "--areas", "--limit", "1", "--json")
    assert json.loads(areas.stdout)["area_counts"]["acluser"] == 64
    limited_json = run("check", str(BEFORE_DIR), "--json", "--severity", "hold")
    assert json.loads(limited_json.stdout)["findings"] == []


def test_check_single_files_with_acl_option():
    res = run("check", str(BEFORE_CONF), "--acl", str(BEFORE_ACL), "--limit", "1")
    assert res.returncode == 2 and "판정 보류" in res.stdout
    missing = run("check", "/definitely/nope.conf")
    assert missing.returncode == 2 and "file-unreadable" in missing.stdout


def test_gate_command():
    assert run("gate", str(AFTER_DIR)).returncode == 0
    assert "GATE: 통과 (PASS)" in run("gate", str(AFTER_DIR)).stdout
    bad = run("gate", str(BEFORE_DIR))
    assert bad.returncode == 2 and "GATE: 보류 (FAIL)" in bad.stdout
    doc = run("gate", "--json", str(BEFORE_DIR))
    assert json.loads(doc.stdout)["verdict"] == "hold"
    # redis.conf 하나만 줘도 옆의 aclfile(users.acl)을 찾아 읽는다
    one = run("gate", "--json", str(ROOT / "examples" / "after" / "redis.conf"))
    assert json.loads(one.stdout)["verdict"] == "pass"
    acl_only = run("gate", "--json", str(ROOT / "examples" / "after" / "users.acl"))
    assert json.loads(acl_only.stdout)["verdict"] == "pass"   # ACL 파일 하나만 따로 채점해도 통과


def test_fix_cli_new_dir_and_dry(tmp_path):
    out = tmp_path / "fixed"
    res = run("fix", str(BEFORE_DIR), "--out", str(out))
    assert res.returncode == 2 and "새 파일에 썼습니다" in res.stdout
    assert "자동 적용 17건" in res.stdout and "해결 17종" in res.stdout
    assert (out / "redis.conf").is_file() and (out / "users.acl").is_file()
    again = run("fix", str(BEFORE_DIR), "--out", str(out))
    assert again.returncode == 1 and "이미 있습니다" in again.stdout
    dry = run("fix", str(BEFORE_DIR), "--dry")
    assert dry.returncode == 0 and "자동 수정 17건" in dry.stdout
    no_out = run("fix", str(BEFORE_DIR))
    assert no_out.returncode == 1 and "--out" in no_out.stdout
    clean = run("fix", str(AFTER_DIR), "--dry")
    assert clean.returncode == 0 and "고칠 것이 없습니다" in clean.stdout


def test_fix_cli_refuses_broken_quote(tmp_path):
    broken = tmp_path / "redis.conf"
    broken.write_text('requirepass "abc\n', encoding="utf-8")
    res = run("fix", str(broken), "--out", str(tmp_path / "x"))
    assert res.returncode == 1 and "고칠 수 없습니다" in res.stdout
    dry = run("fix", str(broken), "--dry")
    assert dry.returncode == 1


def test_diff_cli():
    res = run("diff", str(BEFORE_DIR), str(AFTER_DIR))
    assert res.returncode == 0 and "유효 설정 변화" in res.stdout
    assert "protected-mode" in res.stdout and "해결" in res.stdout
    doc = run("diff", str(BEFORE_DIR), str(AFTER_DIR), "--json")
    payload = json.loads(doc.stdout)
    assert payload["compare"]["after"]["score"] == 100
    assert any(c["key"] == "bind" for c in payload["diff"]["config_changed"])


def test_acl_check_cli_exit_codes():
    ok = run("acl-check", "app", "GET", str(AFTER_DIR), "--keys", "app:1")
    assert ok.returncode == 0 and "허용" in ok.stdout
    denied = run("acl-check", "app", "GET", str(AFTER_DIR), "--keys", "read:1")
    assert denied.returncode == 1 and "거부" in denied.stdout
    sub = run("acl-check", "reader", "CONFIG", str(AFTER_DIR), "--args", "GET maxmemory")
    assert sub.returncode == 1 and "거부" in sub.stdout
    pubdeny = run("acl-check", "app", "PUBLISH", str(AFTER_DIR), "--channel", "app:events:x", "--json")
    payload = json.loads(pubdeny.stdout)
    assert payload["allowed"] is False and payload["reason"] == "command"
    unknown = run("acl-check", "ghost", "GET", str(AFTER_DIR))
    assert unknown.returncode == 1 and "오류" in unknown.stdout


def test_acl_check_cli_channel(tmp_path):
    (tmp_path / "redis.conf").write_text("aclfile users.acl\nport 6379\nbind 127.0.0.1\n", encoding="utf-8")
    (tmp_path / "users.acl").write_text(
        "user default off\nuser pub on #" + "a" * 64 + " ~events:* &app:events:* -@all +publish\n", encoding="utf-8")
    ok = run("acl-check", "pub", "PUBLISH", str(tmp_path), "--channel", "app:events:1")
    assert ok.returncode == 0 and "허용" in ok.stdout
    bad = run("acl-check", "pub", "PUBLISH", str(tmp_path), "--channel", "other")
    assert bad.returncode == 1 and "거부" in bad.stdout and "other" in bad.stdout


def test_user_acl_list_users_effective_directives_cli():
    u = run("user", "worker", str(AFTER_DIR), "--limit", "5")
    assert u.returncode == 0 and "사용자 worker" in u.stdout and "위험 0" in u.stdout
    uj = run("user", "app", str(AFTER_DIR), "--json")
    payload = json.loads(uj.stdout)
    assert payload["user"] == "app" and "get" in payload["allowed"]
    assert run("user", "ghost", str(AFTER_DIR)).returncode == 1
    lst = run("acl-list", str(AFTER_DIR))
    assert "user default off" in lst.stdout and "user app on #" in lst.stdout
    us = run("users", str(AFTER_DIR))
    assert "사용자 4명" in us.stdout
    eff = run("effective", str(AFTER_DIR), "--filter", "protected")
    assert "protected-mode = yes" in eff.stdout
    direc = run("directives", str(AFTER_DIR), "--limit", "2")
    assert "지시어 43개" in direc.stdout and "나머지 41개" in direc.stdout


def test_rules_explain_overview_stats_version():
    rules = run("rules")
    assert rules.returncode == 0 and "규칙 133종" in rules.stdout and "file-unreadable" in rules.stdout
    rj = json.loads(run("rules", "--area", "tls", "--json").stdout)
    assert len(rj) == 6 and all(r["area"] == "tls" for r in rj)
    ex = run("explain", "acl-pattern-after-allkeys")
    assert ex.returncode == 0 and "막음" in ex.stdout and "자동 수정" in ex.stdout
    assert run("explain", "nope").returncode == 1
    ov = run("overview")
    assert ov.returncode == 0 and "redis-guard" in ov.stdout and "판정하지 않는 것" in ov.stdout
    st = run("stats", str(AFTER_DIR))
    assert json.loads(st.stdout)["verdict"] == "pass"
    ver = run("--version")
    assert ver.returncode == 0 and "redis-guard 0.1.0" in ver.stdout
