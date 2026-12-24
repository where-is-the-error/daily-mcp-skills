"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

import testkit as K
from systemd_guard import server

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before/webhook-relay.service"
AFTER_DROPIN = EXAMPLES / "after/webhook-relay.service.d/99-systemd-guard.conf"

EXPECTED_TOOLS = {
    "reset", "load_unit", "load_unit_text", "load_dropin", "load_dropin_text", "set_context",
    "effective_unit", "parse_report", "exec_report", "specifier_report", "sandbox_report",
    "capability_report", "resource_report", "logging_report", "dependency_report",
    "install_report", "audit", "findings", "harden_plan", "write_hardened_dropin",
    "write_hardened_unit", "compare_audits", "rule_catalog", "explain_rule", "overview",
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


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_reports_need_something_loaded():
    for tool in ("audit", "effective_unit", "sandbox_report", "harden_plan", "compare_audits"):
        assert _call(tool).startswith("오류:")


def test_load_before_and_audit_in_memory():
    out = _call("load_unit", {"path": str(BEFORE)})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    audit = _call("audit", {"limit": 40})
    assert "svc-user-missing" in audit and "한계:" in audit
    grouped = _call("audit", {"limit": 2, "grouped": True})
    assert "── 막음" in grouped
    found = _call("findings", {"area": "service", "severity": "block"})
    assert "svc-user-missing" in found and "sb-" not in found
    assert "걸린 규칙이 없습니다" in _call("findings", {"area": "install"})
    assert "오류" in _call("findings", {"area": "nope"})


def test_load_text_clean_and_all_reports():
    out = _call("load_unit_text", {"text": K.CLEAN_UNIT, "name": "webapp.service"})
    assert "100/100" in out and "통과" in out
    assert "specifier" in _call("specifier_report")
    assert "샌드박스" in _call("sandbox_report") and "노출 0%" in _call("sandbox_report")
    assert "CAP_NET_BIND_SERVICE" in _call("capability_report")
    assert "MemoryMax=512M" in _call("resource_report")
    assert "StandardOutput=journal" in _call("logging_report")
    assert "After: network-online.target" in _call("dependency_report")
    assert "WantedBy: multi-user.target" in _call("install_report")
    assert "문법 — 파일 1개" in _call("parse_report")
    assert "실행:" in _call("exec_report")
    assert "유효 설정" in _call("effective_unit")
    assert "하드닝 계획" in _call("harden_plan")


def test_dropin_text_flow_reaches_100():
    _call("load_unit", {"path": str(BEFORE)})
    drop = AFTER_DROPIN.read_text(encoding="utf-8")
    out = _call("load_dropin_text", {"text": drop, "filename": "99-systemd-guard.conf",
                                     "folder": "webhook-relay.service.d"})
    assert "100/100" in out and "통과" in out
    assert "User=webhook" in _call("effective_unit")
    assert "applies" not in out.lower()


def test_write_hardened_dropin_and_compare(tmp_path, monkeypatch):
    _call("load_unit", {"path": str(BEFORE)})
    _call("audit")
    out_path = tmp_path / "webhook-relay.service.d/99-systemd-guard.conf"
    written = _call("write_hardened_dropin", {"path": str(out_path), "user": "webhook",
                                              "group": "webhook", "memory_max": "512M"})
    assert out_path.exists()
    assert "after 100/100 통과" in written and "새 파일" in written
    compared = _call("compare_audits")
    assert "before 0/100 보류 → after 100/100 통과" in compared
    assert "해결 35개" in compared
    assert "오류" in _call("write_hardened_dropin", {"path": str(out_path), "user": "webhook"})
    assert out_path.exists()
    assert "오류" in _call("write_hardened_dropin", {"path": str(tmp_path / "x.md"), "user": "webhook"})
    assert "오류" in _call("write_hardened_dropin", {"path": str(BEFORE), "user": "webhook",
                                                     "overwrite": True})


def test_write_hardened_unit_full(tmp_path):
    _call("load_unit", {"path": str(BEFORE)})
    out_path = tmp_path / "webhook-relay.service"
    written = _call("write_hardened_unit", {"path": str(out_path), "user": "webhook",
                                            "group": "webhook", "memory_max": "512M"})
    assert out_path.exists() and "after 100/100 통과" in written
    text = out_path.read_text(encoding="utf-8")
    assert "SystemCallFilter=@system-service" in text and "sk-live-EXAMPLE" not in text


def test_set_context_mode_and_masked(tmp_path):
    _call("load_unit", {"path": str(BEFORE)})
    ctx = _call("set_context", {"mode": "666"})
    assert "권한 0666" in ctx
    audit = _call("audit", {"limit": 60})
    assert "file-world-writable" in audit
    ctx2 = _call("set_context", {"masked": True, "unit_name": "webhook-relay"})
    assert "webhook-relay.service" in ctx2 and "masked" in ctx2
    assert "오류" in _call("set_context", {"mode": "zz"})
    assert "bad name.service" in _call("set_context", {"unit_name": "bad name.service"})
    assert "struct-unit-name-invalid" in _call("audit", {"limit": 80})


def test_load_dropin_file(tmp_path_patch=None):
    _call("load_unit", {"path": str(BEFORE)})
    out = _call("load_dropin", {"path": str(EXAMPLES / "after/webhook-relay.service.d/99-systemd-guard.conf")})
    assert "100/100" in out and "통과" in out
    assert "User=webhook" in _call("effective_unit")


def test_rule_catalog_and_explain_and_overview():
    cat = _call("rule_catalog")
    assert "규칙 129종" in cat and "svc-user-missing" in cat
    only = _call("rule_catalog", {"area": "exec"})
    assert "exec-bare-name" in only and "svc-user-missing" not in only
    assert "오류" in _call("rule_catalog", {"area": "nope"})
    ex = _call("explain_rule", {"rule": "svc-user-missing"})
    assert "막음" in ex and "systemd.exec" in ex
    assert "오류" in _call("explain_rule", {"rule": "nope"})
    ov = _call("overview")
    assert "툴 25개" in ov and "안 하는 것(한계)" in ov


def test_reset_clears():
    _call("load_unit_text", {"text": K.CLEAN_UNIT})
    assert "초기화" in _call("reset")
    assert "오류" in _call("audit")


def test_root_restriction(monkeypatch, tmp_path):
    jail = tmp_path / "jail"
    jail.mkdir()
    (jail / "app.service").write_text("[Unit]\nDescription=ok\n", encoding="utf-8")
    outside = tmp_path / "outside.service"
    outside.write_text("[Unit]\nDescription=no\n", encoding="utf-8")
    monkeypatch.setenv("SYSTEMD_GUARD_DIR", str(jail))
    assert "오류" in _call("load_unit", {"path": str(outside)})
    ok = _call("load_unit", {"path": "app.service"})
    assert "Description=ok" in _call("effective_unit") and "열었습니다" in ok


def test_stdio_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "systemd_guard.server"],
                                   cwd=str(ROOT), env={**os.environ, "PYTHONPATH": str(ROOT)})

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("load_unit", {"path": str(BEFORE)}))
                audit = _text(await session.call_tool("audit", {"limit": 20}))
                plan = _text(await session.call_tool("harden_plan", {}))
                return tools, opened, audit, plan

    tools, opened, audit, plan = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "0/100" in opened and "보류" in opened
    assert "svc-user-missing" in audit and "한계:" in audit
    assert "하드닝 계획" in plan
