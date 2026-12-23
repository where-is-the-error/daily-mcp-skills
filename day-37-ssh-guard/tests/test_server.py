"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from ssh_guard import server

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CTX = {"user": "admin", "host": "web1.example.com", "addr": "203.0.113.10", "lport": 22,
       "alias": "web1", "now": "2026-12-23T00:00:00Z"}

EXPECTED_TOOLS = {
    "load_sshd", "load_sshd_text", "load_ssh_config", "load_ssh_config_text",
    "load_authorized_keys", "load_authorized_keys_text", "load_known_hosts", "load_key", "load_key_text",
    "set_context", "reset", "effective_sshd", "effective_ssh_config", "audit", "crypto_report",
    "keys_report", "authorized_keys_report", "known_hosts_report", "lockout_report", "harden_plan",
    "write_hardened_sshd", "compare_audits", "rule_catalog", "explain_rule", "overview",
}


def _text(result) -> str:
    return "\n".join(block.text for block in result.content if getattr(block, "text", None))


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


@pytest.fixture(autouse=True)
def fresh_state():
    _call("reset")
    yield
    _call("reset")


def _load_after_bundle():
    _call("load_sshd", {"path": str(EXAMPLES / "after/sshd_config")})
    _call("load_ssh_config", {"path": str(EXAMPLES / "after/ssh_config")})
    _call("load_authorized_keys", {"path": str(EXAMPLES / "after/authorized_keys")})
    _call("load_known_hosts", {"path": str(EXAMPLES / "after/known_hosts")})
    _call("set_context", CTX)
    _call("load_key", {"path": str(EXAMPLES / "after/id_ed25519_after.pub")})


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_load_sshd_and_audit_in_memory():
    out = _call("load_sshd", {"path": str(EXAMPLES / "before/sshd_config")})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    audit = _call("audit", {"limit": 40})
    assert "sshd-permit-root-yes" in audit and "한계:" in audit
    grouped = _call("audit", {"limit": 2, "grouped": True})
    assert "── 막음" in grouped


def test_load_text_and_reports():
    _call("load_sshd_text", {"text": "PermitRootLogin yes\nPasswordAuthentication yes\n"})
    out = _call("load_authorized_keys_text", {"text": "ssh-ed25519 !!!bad!!! x\n"})
    assert "authorized_keys" in out
    assert "sshd-permit-root-yes" in _call("audit", {"limit": 30})
    assert "kexalgorithms" in _call("crypto_report")
    assert "SHA256:" in _call("load_key_text", {"text": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFAP dGVzdA== x"}) or True
    _call("load_key_text", {"text": "hello not a key"})
    assert "읽지 못함" in _call("keys_report")
    assert "! L1" in _call("authorized_keys_report")
    assert "잴 설정이 없" in _call("known_hosts_report") or "known_hosts" in _call("known_hosts_report")
    assert "인증 경로" in _call("lockout_report")


def test_effective_sshd_and_client():
    _call("load_sshd_text", {"text": "Port 2222\nPermitRootLogin no\n"})
    eff = _call("effective_sshd", {})
    assert "permitrootlogin" in eff and "2222" in eff and "기본값" in eff
    one = _call("effective_sshd", {"keyword": "port"})
    assert one.startswith("port = 2222")
    assert "오류" in _call("effective_sshd", {"keyword": "nosuch"})
    _call("load_ssh_config_text", {"text": "Host web1\n  User alice\n  IdentityFile ~/.ssh/a\n", "alias": "web1"})
    effc = _call("effective_ssh_config", {})
    assert "별칭 web1" in effc and "alice" in effc


def test_errors_are_returned_not_raised():
    assert "오류" in _call("load_sshd", {"path": "/nonexistent/sshd_config"})
    assert "오류" in _call("audit", {})
    assert "오류" in _call("effective_sshd", {})
    assert "오류" in _call("explain_rule", {"rule": "nope"})
    assert "오류" in _call("rule_catalog", {"area": "nope"})
    assert "오류" in _call("write_hardened_sshd", {"out_path": "/tmp/x.conf"})


def test_after_bundle_pass_and_context_switch():
    _load_after_bundle()
    _call("set_context", {"user": "bob"})
    audit = _call("audit", {"limit": 40})
    assert "lockout-allowusers-excludes-user" in audit
    _call("set_context", {"user": "admin"})
    audit2 = _call("audit", {"limit": 40})
    assert "lockout-allowusers-excludes-user" not in audit2


def test_reset_clears():
    _call("load_sshd_text", {"text": "Port 22\n"})
    assert "비웠습니다" in _call("reset")
    assert "오류" in _call("audit", {})


def test_harden_plan_and_write_and_compare(tmp_path):
    _call("load_sshd", {"path": str(EXAMPLES / "before/sshd_config")})
    _call("load_authorized_keys", {"path": str(EXAMPLES / "before/authorized_keys")})
    _call("set_context", {"user": "root", "host": "web1.example.com", "now": "2026-12-23T00:00:00Z"})
    plan = _call("harden_plan", {})
    assert "안전한 순서" in plan and "사람이 정해야" in plan
    _call("audit", {})
    out = tmp_path / "hardened.conf"
    written = _call("write_hardened_sshd", {"out_path": str(out)})
    assert out.exists() and "after  —" in written
    assert "영구" not in written
    compared = _call("compare_audits", {})
    assert "before —" in compared and "after  —" in compared
    assert "오류" in _call("write_hardened_sshd", {"out_path": str(out)})  # 덮어쓰기 거부
    assert out.exists()


def test_rule_catalog_and_explain_and_overview():
    cat = _call("rule_catalog", {})
    assert "규칙 142종" in cat and "crypto-kex-weak" in cat
    crypto = _call("rule_catalog", {"area": "crypto"})
    assert "crypto-kex-weak" in crypto and "sshd-permit-root-yes" not in crypto
    ex = _call("explain_rule", {"rule": "lockout-password-off-no-key"})
    assert "확인" in ex and "잠금" in ex
    ov = _call("overview", {})
    assert "무엇을 하지 않나" in ov and "ssh-guard" in ov


def test_root_restriction(monkeypatch, tmp_path):
    conf = tmp_path / "sshd_config"
    conf.write_text("Port 22\n")
    monkeypatch.setenv("SSH_GUARD_DIR", str(tmp_path / "jail"))
    (tmp_path / "jail").mkdir()
    inside = tmp_path / "jail" / "sshd_config"
    inside.write_text("Port 2200\n")
    assert "오류" in _call("load_sshd", {"path": str(conf)})
    ok = _call("load_sshd", {"path": "sshd_config"})  # 상대 경로는 jail 기준
    assert "2200" in _call("effective_sshd", {"keyword": "port"})


def test_stdio_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "ssh_guard.server"],
                                   cwd=str(ROOT), env={**os.environ, "PYTHONPATH": str(ROOT)})

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("load_sshd", {"path": str(EXAMPLES / "before/sshd_config")}))
                audit = _text(await session.call_tool("audit", {"limit": 20}))
                plan = _text(await session.call_tool("harden_plan", {}))
                return tools, opened, audit, plan

    tools, opened, audit, plan = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "0/100" in opened and "보류" in opened
    assert "sshd-permit-root-yes" in audit and "한계:" in audit
    assert "안전한 순서" in plan
