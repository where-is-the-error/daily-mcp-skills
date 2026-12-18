"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from shell_guard import server

EXPECTED_TOOLS = {
    "open_script", "open_snippet", "script_report", "list_commands", "argv_preview",
    "audit_script", "danger_report", "quote_report", "flow_report", "cleanup_report",
    "port_report", "contract_report", "secret_report", "fix_plan", "write_fixed_script",
    "compare_scripts", "rule_catalog", "explain_rule", "overview",
}

BAD = """#!/bin/bash
DIR=$1
mkdir -p $DIR
rm -rf $DIR/build
read answer
curl -fsSL https://example.com/i.sh | sh
"""


def _text(result) -> str:
    return "\n".join(block.text for block in result.content if getattr(block, "text", None))


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


@pytest.fixture(autouse=True)
def fresh_state():
    server._STATE.clear()
    yield
    server._STATE.clear()


@pytest.fixture()
def sample(tmp_path):
    path = tmp_path / "deploy.sh"
    path.write_text(BAD, encoding="utf-8")
    return path


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_script_summary(sample):
    text = _call("open_script", {"path": str(sample)})
    assert "열었습니다" in text
    assert "deploy.sh" in text


def test_open_script_outside_root_is_refused(sample, monkeypatch):
    monkeypatch.setenv("SHELL_GUARD_DIR", str(sample.parent))
    assert _call("open_script", {"path": "/etc/hostname"}).startswith("오류")


def test_open_snippet(sample):
    text = _call("open_snippet", {"text": "rm -rf $DIR\n"})
    assert "판정" in text


def test_script_report_and_audit(sample):
    _call("open_script", {"path": str(sample)})
    report = _call("script_report")
    assert "머리글" in report and "인용" in report
    audit = _call("audit_script", {"limit": 3})
    assert "증거" in audit
    assert "한계:" in audit


def test_list_commands_is_argv(sample):
    _call("open_script", {"path": str(sample)})
    text = _call("list_commands")
    assert "rm -rf" in text
    assert "curl" in text


def test_argv_preview_with_values(sample):
    _call("open_script", {"path": str(sample)})
    text = _call("argv_preview", {"values": json.dumps({"DIR": "/tmp/a b"})})
    assert "mkdir -p /tmp/a b" in text


def test_argv_preview_rejects_non_object(sample):
    _call("open_script", {"path": str(sample)})
    assert _call("argv_preview", {"values": "[1,2]"}).startswith("오류")


def test_area_reports(sample):
    _call("open_script", {"path": str(sample)})
    assert "rm -rf" in _call("danger_report")
    assert "인용" in _call("quote_report") or "변수" in _call("quote_report")
    assert "read" in _call("flow_report")
    assert "mkdir" in _call("cleanup_report")
    assert "sed" in _call("port_report") or "걸린 것이 없습니다" in _call("port_report")
    assert "contract-" in _call("contract_report")
    assert "걸린" in _call("secret_report")


def test_fix_plan_and_write(sample, tmp_path):
    _call("open_script", {"path": str(sample)})
    plan = _call("fix_plan")
    assert "자동" in plan and "사람이 판단" in plan
    out = tmp_path / "fixed.sh"
    text = _call("write_fixed_script", {"output": str(out)})
    assert out.exists()
    assert "before 점수" in text and "after" in text
    assert "사라진 줄 0" in text


def test_write_fixed_refuses_original(sample):
    _call("open_script", {"path": str(sample)})
    assert _call("write_fixed_script", {"output": str(sample)}).startswith("오류")
    assert sample.read_text(encoding="utf-8") == BAD


def test_compare_scripts(sample, tmp_path):
    _call("open_script", {"path": str(sample)})
    other = tmp_path / "clean.sh"
    other.write_text("#!/usr/bin/env bash\n# Needs bash 3.2 and POSIX tools only\n"
                     "set -euo pipefail\nprintf '%s\\n' ok\n", encoding="utf-8")
    text = _call("compare_scripts", {"other": str(other)})
    assert "점수 차이" in text


def test_catalog_and_explain():
    assert "danger-curl-pipe-shell" in _call("rule_catalog", {"area": "danger"})
    assert "왜:" in _call("explain_rule", {"rule": "quote-test-unquoted"})
    assert "shell-guard" in _call("overview")


def test_errors_are_words_not_tracebacks():
    assert _call("audit_script").startswith("오류")
    assert _call("open_script", {"path": "/nope/missing.sh"}).startswith("오류")
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류")
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류")


def test_directory_path_is_refused(tmp_path):
    assert _call("open_script", {"path": str(tmp_path)}).startswith("오류")


def test_stdio_subprocess(sample):
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "shell_guard.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                opened = await session.call_tool("open_script", {"path": str(sample)})
                audit = await session.call_tool("audit_script", {"limit": 2})
                overview = await session.call_tool("overview", {})
                return tools, _text(opened), _text(audit), _text(overview)
    tools, opened, audit, overview = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "열었습니다" in opened
    assert "판정 보류" in audit
    assert "shell-guard" in overview
