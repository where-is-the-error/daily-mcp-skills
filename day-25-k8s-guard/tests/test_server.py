"""진짜 MCP 서버 — in-memory 와 stdio 양쪽."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from conftest import AFTER, BEFORE
from k8s_guard import server

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_bundle", "release_gate", "list_resources", "find_problems", "inspect_resource",
    "workload_report", "placement_report", "network_report", "config_report",
    "storage_report", "availability_report", "security_report", "apply_order",
    "compare_bundles", "rule_catalog", "explain_rule", "overview",
}


@pytest.fixture(autouse=True)
def fresh_state():
    server._STATE.clear()
    yield
    server._STATE.clear()


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content
                     if getattr(block, "text", None))


def _call(name: str, arguments: dict) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments))
    return asyncio.run(scenario())


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_gate_hold():
    opened = _call("open_bundle", {"path": str(BEFORE)})
    assert "열었습니다" in opened and "문서 13개" in opened
    assert "판정 보류" in _call("release_gate", {})


def test_gate_with_path_after():
    assert "판정 통과" in _call("release_gate", {"path": str(AFTER)})


def test_gate_without_open_is_error():
    assert _call("release_gate", {}).startswith("오류")


def test_list_resources():
    _call("open_bundle", {"path": str(AFTER)})
    text = _call("list_resources", {})
    assert "Deployment" in text and "web" in text


def test_find_problems_by_severity_and_kind():
    _call("open_bundle", {"path": str(BEFORE)})
    text = _call("find_problems", {"severity": "block", "kind": "Service", "limit": 50})
    assert "Service/mochi/web" in text
    assert "▲" not in text.splitlines()[0]


def test_inspect_resource():
    _call("open_bundle", {"path": str(BEFORE)})
    text = _call("inspect_resource", {"query": "Deployment/mochi/worker"})
    assert "privileged" in text and "mochi-worker" in text


def test_reports():
    _call("open_bundle", {"path": str(BEFORE)})
    assert "QoS" in _call("workload_report", {})
    assert "probe" in _call("placement_report", {})
    assert "워크로드 0개" in _call("network_report", {})
    assert "mochi-config" in _call("config_report", {})
    assert "5Gi" in _call("storage_report", {})
    assert "minAvailable" in _call("availability_report", {})
    assert "privileged" in _call("security_report", {})
    assert "적용 순서" in _call("apply_order", {})


def test_compare_bundles():
    assert "selector" in _call("compare_bundles", {"before": str(BEFORE), "after": str(AFTER)})


def test_rule_catalog_and_explain():
    assert "service-selector-matches-nothing" in _call("rule_catalog", {"area": "배선"})
    assert "왜:" in _call("explain_rule", {"rule": "privileged"})
    assert "없습니다" in _call("explain_rule", {"rule": "nope"})


def test_overview_has_limits():
    _call("open_bundle", {"path": str(AFTER)})
    text = _call("overview", {})
    assert "모르는 것" in text and "읽기 전용" in text


def test_missing_path_is_error():
    assert _call("open_bundle", {"path": "/no/such/dir"}).startswith("오류")


def test_sandbox_refuses_outside(monkeypatch):
    monkeypatch.setenv("K8S_GUARD_DIR", str(ROOT / "examples"))
    assert "밖입니다" in _call("open_bundle", {"path": str(ROOT / "k8s_guard")})


def test_sandbox_relative(monkeypatch):
    monkeypatch.setenv("K8S_GUARD_DIR", str(ROOT / "examples"))
    assert "열었습니다" in _call("open_bundle", {"path": "after"})


def test_stdio_server_roundtrip():
    params = StdioServerParameters(command=sys.executable, args=["-m", "k8s_guard.server"],
                                   cwd=str(ROOT), env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                opened = await session.call_tool("open_bundle", {"path": str(BEFORE)})
                gate = await session.call_tool("release_gate", {})
                rules = await session.call_tool("rule_catalog", {})
                return ({t.name for t in tools.tools}, _text(opened), _text(gate), _text(rules))

    names, opened, gate, rules = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "열었습니다" in opened
    assert "판정 보류" in gate
    assert "service-selector-matches-nothing" in rules
