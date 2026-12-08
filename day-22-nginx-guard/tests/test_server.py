"""진짜 MCP 서버 — in-memory 와 stdio 양쪽."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from nginx_guard import server

ROOT = Path(__file__).resolve().parent.parent
BEFORE = str(ROOT / "examples" / "before")
AFTER = str(ROOT / "examples" / "after")

EXPECTED_TOOLS = {
    "open_config", "check", "find_findings", "resolve_request", "list_servers",
    "list_locations", "header_flow", "upstream_map", "tls_summary",
    "compare_configs", "fix_plan", "rule_catalog", "explain_rule", "overview",
}


@pytest.fixture(autouse=True)
def fresh_state():
    server._STATE.clear()
    yield
    server._STATE.clear()


def _text(result) -> str:
    chunks = []
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    return "\n".join(chunks)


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


def test_open_then_check_hold():
    opened = _call("open_config", {"path": BEFORE})
    assert "server 3" in opened
    text = _call("check", {})
    assert "판정 보류" in text and "점수 0/100" in text


def test_check_with_path_passes_after():
    text = _call("check", {"path": AFTER})
    assert "판정 통과" in text and "100/100" in text


def test_check_without_open_is_error():
    assert _call("check", {}).startswith("오류:")


def test_find_findings_by_severity():
    _call("open_config", {"path": BEFORE})
    text = _call("find_findings", {"severity": "block"})
    assert "■" in text
    assert "보류" in text or "block" in text


def test_find_findings_by_rule():
    _call("open_config", {"path": BEFORE})
    text = _call("find_findings", {"rule": "alias-traversal"})
    assert text.count("alias-traversal") == 1


def test_find_findings_by_area():
    _call("open_config", {"path": BEFORE})
    assert "tls-old-protocol" in _call("find_findings", {"area": "TLS"})


def test_find_findings_none():
    _call("open_config", {"path": AFTER})
    assert "없습니다" in _call("find_findings", {"severity": "warn"})


def test_resolve_request():
    _call("open_config", {"path": AFTER})
    text = _call("resolve_request", {"uri": "/api/users", "host": "shop.example.com",
                                     "port": 443, "scheme": "https"})
    assert "proxy" in text and "/api/users" in text


def test_resolve_request_error():
    _call("open_config", {"path": BEFORE})
    text = _call("resolve_request", {"uri": "/api/v1/x", "host": "shop.example.com"})
    assert "설정 오류" in text


def test_list_servers():
    _call("open_config", {"path": BEFORE})
    assert "default_server" in _call("list_servers", {})


def test_list_locations():
    _call("open_config", {"path": BEFORE})
    text = _call("list_locations", {"server": "2"})
    assert "443" in text or "/" in text


def test_list_locations_bad_ref():
    _call("open_config", {"path": BEFORE})
    assert _call("list_locations", {"server": "42"}).startswith("오류:")


def test_header_flow():
    _call("open_config", {"path": BEFORE})
    text = _call("header_flow", {"uri": "/api/x", "host": "shop.example.com"})
    assert "상속되지 않습니다" in text


def test_upstream_map():
    _call("open_config", {"path": BEFORE})
    text = _call("upstream_map", {})
    assert "app_backend" in text and "max_fails=0" in text


def test_tls_summary():
    _call("open_config", {"path": BEFORE})
    text = _call("tls_summary", {})
    assert "TLSv1" in text and "HSTS" in text


def test_compare_configs():
    text = _call("compare_configs", {"before": BEFORE, "after": AFTER})
    assert "0 → 100" in text


def test_fix_plan():
    _call("open_config", {"path": BEFORE})
    text = _call("fix_plan", {"limit": 3})
    assert text.startswith("1.") and "→" in text


def test_rule_catalog():
    assert "proxy-pass-uri-regex" in _call("rule_catalog", {})
    assert "tls-old-protocol" in _call("rule_catalog", {"area": "TLS"})


def test_explain_rule():
    assert "왜:" in _call("explain_rule", {"rule": "alias-traversal"})


def test_explain_unknown():
    assert "없습니다" in _call("explain_rule", {"rule": "nope"})


def test_overview_has_limits():
    _call("open_config", {"path": BEFORE})
    text = _call("overview", {})
    assert "영역별" in text and "모르는 것" in text


def test_missing_path_is_error():
    assert _call("open_config", {"path": "/nope/nginx.conf"}).startswith("오류:")


def test_sandbox_refuses_outside(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "nginx.conf").write_text("http { }", encoding="utf-8")
    monkeypatch.setenv("NGINX_GUARD_DIR", str(root))
    text = _call("open_config", {"path": "../elsewhere/nginx.conf"})
    assert text.startswith("오류:") and "밖" in text


def test_sandbox_relative_path(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "nginx.conf").write_text("http { server { listen 80; server_name s.test; } }", encoding="utf-8")
    monkeypatch.setenv("NGINX_GUARD_DIR", str(root))
    assert "열었습니다" in _call("open_config", {"path": "."})


def test_stdio_server_roundtrip():
    params = StdioServerParameters(command=sys.executable, args=["-m", "nginx_guard.server"],
                                   cwd=str(ROOT), env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                opened = await session.call_tool("open_config", {"path": AFTER})
                result = await session.call_tool("check", {})
                return {t.name for t in tools.tools}, _text(opened), _text(result)

    names, opened, checked = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "열었습니다" in opened
    assert "판정 통과" in checked


def test_stdio_server_lists_tools_only():
    params = StdioServerParameters(command=sys.executable, args=["-m", "nginx_guard.server"],
                                   cwd=str(ROOT), env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                return [t.name for t in tools.tools]

    assert set(asyncio.run(scenario())) == EXPECTED_TOOLS
