"""보고서 문장과 CLI — check·catalog·explain·effective·plan·write."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

import sshkit as K
from ssh_guard import audit, bundle as B, cli, report

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def test_guess_kind():
    assert cli.guess_kind(Path("sshd_config")) == "sshd"
    assert cli.guess_kind(Path("10-hardening.sshd")) == "sshd"
    assert cli.guess_kind(Path("config")) == "client"
    assert cli.guess_kind(Path("ssh_config")) == "client"
    assert cli.guess_kind(Path("authorized_keys")) == "ak"
    assert cli.guess_kind(Path("known_hosts")) == "kh"
    assert cli.guess_kind(Path("id_ed25519.pub")) == "key"
    assert cli.guess_kind(Path("whatever.bin")) == "unknown"


def test_cli_check_before_exit_2(capsys):
    rc = cli.main([
        "check", str(EXAMPLES / "before/sshd_config"),
        "--ssh-config", str(EXAMPLES / "before/ssh_config"),
        "--authorized-keys", str(EXAMPLES / "before/authorized_keys"),
        "--known-hosts", str(EXAMPLES / "before/known_hosts"),
        "--key", str(EXAMPLES / "before/id_ed25519_before"),
        "--user", "root", "--host", "web1.example.com", "--addr", "203.0.113.10",
        "--lport", "22", "--alias", "web1", "--now", "2026-12-23T00:00:00Z", "--grouped", "--limit", "30",
    ])
    out = capsys.readouterr().out
    assert rc == 2
    assert "점수 0/100 · 판정 보류" in out and "sshd-permit-root-yes" in out
    assert "한계:" in out


def test_cli_check_after_exit_0(tmp_path, capsys):
    target = tmp_path / "after"
    shutil.copytree(EXAMPLES / "after", target)
    os.chmod(target / "id_ed25519_after", 0o600)
    rc = cli.main([
        "check", str(target / "sshd_config"),
        "--ssh-config", str(target / "ssh_config"),
        "--authorized-keys", str(target / "authorized_keys"),
        "--known-hosts", str(target / "known_hosts"),
        "--key", str(target / "id_ed25519_after"),
        "--user", "admin", "--host", "web1.example.com", "--addr", "203.0.113.10",
        "--lport", "22", "--alias", "web1", "--now", "2026-12-23T00:00:00Z",
    ])
    out = capsys.readouterr().out
    assert rc == 0
    assert "점수 100/100 · 판정 통과" in out


def test_cli_json_and_effective_and_plan(tmp_path, capsys):
    rc = cli.main(["check", str(EXAMPLES / "before/sshd_config"), "--json",
                   "--user", "admin", "--now", "2026-12-23T00:00:00Z"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 2 and data["verdict"] == "hold" and data["score"] == 0
    assert "sshd-permit-root-yes" in data["rules_hit"]

    rc = cli.main(["check", str(EXAMPLES / "before/sshd_config"), "--effective", "--plan",
                   "--user", "admin", "--now", "2026-12-23T00:00:00Z"])
    out = capsys.readouterr().out
    assert rc == 2
    assert "── sshd 유효 설정" in out and "permitrootlogin" in out
    assert "안전한 순서" in out


def test_cli_write_sshd(tmp_path, capsys):
    out_path = tmp_path / "hardened.conf"
    rc = cli.main(["check", str(EXAMPLES / "before/sshd_config"), "--authorized-keys",
                   str(EXAMPLES / "before/authorized_keys"), "--user", "admin",
                   "--now", "2026-12-23T00:00:00Z", "--write-sshd", str(out_path)])
    out = capsys.readouterr().out
    assert rc == 0 and out_path.exists()
    assert "새 파일을 썼습니다" in out and "after  —" in out
    assert "PermitRootLogin prohibit-password" in out_path.read_text()


def test_cli_catalog_and_explain(capsys):
    rc = cli.main(["catalog"])
    out = capsys.readouterr().out
    assert rc == 0 and "규칙 142종" in out and "sshd-permit-root-yes" in out
    rc = cli.main(["catalog", "--area", "crypto", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0 and data["count"] == 19
    rc = cli.main(["explain", "sshd-permit-root-yes"])
    out = capsys.readouterr().out
    assert rc == 0 and "PermitRootLogin" in out and "근거:" in out
    rc = cli.main(["explain", "nope"])
    assert rc == 1


def test_cli_effective_command(capsys):
    rc = cli.main(["effective", "--sshd", str(EXAMPLES / "after/sshd_config"),
                   "--ssh-config", str(EXAMPLES / "after/ssh_config"), "--alias", "web1"])
    out = capsys.readouterr().out
    assert rc == 0 and "permitrootlogin" in out and "별칭 web1" in out
    rc = cli.main(["effective", "--sshd", str(EXAMPLES / "after/sshd_config"), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0 and data[0]["permitrootlogin"]["value"] == "prohibit-password"


def test_cli_requires_files(capsys):
    with pytest.raises(SystemExit):
        cli.main(["check"])


def test_cli_unknown_kind_exits():
    with pytest.raises(SystemExit):
        cli.main(["check", "unknownfile.xyz"])


def test_report_crypto_keys_ak_kh_text():
    b = K.clean_bundle()
    B.load_key_text(b, K.ED_PUB + " a@b\n")
    B.load_key_text(b, K.ED_PRIV_ENC)
    assert "sshd kexalgorithms" in report.crypto_text(b)
    assert "HostKey" in report.crypto_text(b)
    keys_text = report.keys_text(b)
    assert "SHA256:" in keys_text and "암호 있음" in keys_text
    assert "authorized_keys" in report.authorized_keys_text(b)
    assert "web1.example.com" in report.known_hosts_text(b)


def test_report_client_effective_and_grouped():
    b = K.new_bundle()
    B.load_ssh_config_text(b, K.clean_client_text())
    from ssh_guard import sshconfig
    eff = sshconfig.effective_client(b.ssh_config, "web1", B.client_context(b.ctx))
    text = report.client_effective_text(eff)
    assert "별칭 web1" in text and "stricthostkeychecking" in text and "Host 블록 찾음" in text
    result = audit.audit_bundle(K.clean_bundle())
    assert report.grouped_lines(result) == ["걸린 규칙이 없습니다."]


def test_report_finding_lines_truncation():
    result = K.audit_text_sshd("PermitRootLogin yes\nPasswordAuthentication yes\nPermitEmptyPasswords yes\n"
                               "StrictModes no\nGatewayPorts yes\nMaxAuthTries 9\n")
    lines = report.finding_lines(result, limit=2)
    assert any("그 밖에" in line for line in lines)
    grouped = report.grouped_lines(result, limit_per_severity=1)
    assert any("+ " not in line and "+" in line and "건" in line for line in grouped)


def test_report_overview_text_mentions_limits():
    text = report.overview_text(25)
    assert "ssh-guard" in text and "무엇을 하지 않나" in text and "개인키 내용은 출력하지 않는다" in text


def test_report_audit_text_header_context():
    b = K.clean_bundle()
    result = audit.audit_bundle(b)
    text = report.audit_text(b, result, limit=3)
    assert "맥락:" in text and "user=admin" in text and "한계:" in text


def test_analyse_with_stdin_nothing_loaded_server_later():
    # report 함수가 빈 번들에서 죽지 않는지
    b = B.Bundle()
    assert "불러온 키가 없" in report.keys_text(b)
    assert "불러온 authorized_keys 가 없" in report.authorized_keys_text(b)
    assert "불러온 known_hosts 가 없" in report.known_hosts_text(b)
    assert "없" in report.crypto_text(b)
    assert report.header(b) == "(불러온 파일 없음)"
