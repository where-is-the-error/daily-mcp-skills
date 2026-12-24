"""CLI · 보고서 — 종료 코드·JSON·catalog·explain·effective·fix."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before/webhook-relay.service"
AFTER_DROPIN = EXAMPLES / "after/webhook-relay.service.d/99-systemd-guard.conf"


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "systemd_guard.cli", *args],
                          capture_output=True, text=True, cwd=str(cwd or ROOT),
                          env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"})


def test_check_before_exit_2_and_output():
    res = run("check", str(BEFORE))
    assert res.returncode == 2
    assert "0/100" in res.stdout and "보류" in res.stdout
    assert "svc-user-missing" in res.stdout
    assert "한계:" in res.stdout


def test_check_with_dropin_exit_0():
    res = run("check", str(BEFORE), "--dropin", str(AFTER_DROPIN))
    assert res.returncode == 0
    assert "100/100" in res.stdout and "통과" in res.stdout


def test_check_json_and_options():
    res = run("check", str(BEFORE), "--json")
    payload = json.loads(res.stdout)
    assert payload["score"] == 0 and payload["verdict"] == "hold"
    assert payload["counts"]["block"] == 5
    assert payload["unit"] == "webhook-relay.service"
    assert len(payload["findings"]) > 20
    grouped = run("check", str(BEFORE), "--grouped", "--limit", "2", "--plan", "--sandbox")
    assert "── 막음" in grouped.stdout and "하드닝 계획" in grouped.stdout
    assert "샌드박스" in grouped.stdout


def test_check_auto_loads_sibling_dropin_dir(tmp_path):
    unit_dir = tmp_path / "webhook-relay.service.d"
    unit_dir.mkdir()
    (tmp_path / "webhook-relay.service").write_text(BEFORE.read_text(encoding="utf-8"), encoding="utf-8")
    (unit_dir / "99-systemd-guard.conf").write_text(AFTER_DROPIN.read_text(encoding="utf-8"), encoding="utf-8")
    res = run("check", str(tmp_path / "webhook-relay.service"))
    assert res.returncode == 0 and "100/100" in res.stdout
    res2 = run("check", str(tmp_path / "webhook-relay.service"), "--no-auto-dropins")
    assert res2.returncode == 2 and "0/100" in res2.stdout


def test_check_mode_flag_triggers_file_rule():
    res = run("check", str(EXAMPLES / "before/webhook-relay.service"), "--mode", "0666", "--limit", "40")
    assert "file-world-writable" in res.stdout
    bad = run("check", str(BEFORE), "--mode", "zz")
    assert bad.returncode != 0


def test_effective_command_text_and_json():
    res = run("effective", str(BEFORE), "--dropin", str(AFTER_DROPIN))
    assert res.returncode == 0 and "User=webhook" in res.stdout and "유효 설정" in res.stdout
    js = run("effective", str(BEFORE), "--dropin", str(AFTER_DROPIN), "--json")
    payload = json.loads(js.stdout)
    assert payload["singles"]["User"]["value"] == "webhook"
    assert payload["lists"]["Environment"][0]["value"] == "PORT=8080"


def test_catalog_explain_overview():
    cat = run("catalog")
    assert cat.returncode == 0 and "규칙 129종" in cat.stdout and "svc-user-missing" in cat.stdout
    js = run("catalog", "--json")
    items = json.loads(js.stdout)
    assert len(items) == 129 and all("id" in i and "severity" in i for i in items)
    only_exec = run("catalog", "--area", "exec")
    assert "exec-bare-name" in only_exec.stdout and "svc-user-missing" not in only_exec.stdout
    assert run("catalog", "--area", "nope").returncode != 0
    ex = run("explain", "svc-user-missing")
    assert ex.returncode == 0 and "막음" in ex.stdout and "systemd.exec" in ex.stdout
    assert run("explain", "no-such-rule").returncode != 0
    ov = run("overview")
    assert "툴 25개" in ov.stdout


def test_fix_command_writes_and_refuses(tmp_path):
    out = tmp_path / "webhook-relay.service.d/99-systemd-guard.conf"
    res = run("fix", str(BEFORE), "--out", str(out), "--user", "webhook", "--group", "webhook")
    assert res.returncode == 0
    assert out.exists()
    assert "before 0/100 보류 → after 100/100 통과" in res.stdout
    again = run("fix", str(BEFORE), "--out", str(out), "--user", "webhook", "--group", "webhook")
    assert again.returncode == 1 and "오류" in again.stderr
    full = tmp_path / "full/webhook-relay.service"
    res_full = run("fix", str(BEFORE), "--out", str(full), "--user", "webhook", "--group", "webhook", "--full")
    assert res_full.returncode == 0 and full.exists() and "100/100" in res_full.stdout
    no_deny = run("fix", str(BEFORE), "--out", str(tmp_path / "x.conf"), "--user", "webhook",
                  "--group", "webhook", "--no-deny-write-execute")
    assert no_deny.returncode == 0
    assert "\nMemoryDenyWriteExecute=" not in (tmp_path / "x.conf").read_text(encoding="utf-8")


def test_package_import_and_version():
    import systemd_guard
    assert systemd_guard.__version__ == "0.1.0"
