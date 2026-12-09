"""진짜 MCP 서버 — in-memory 와 stdio 양쪽."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from index_guard import server

ROOT = Path(__file__).resolve().parent.parent
BEFORE = str(ROOT / "examples" / "before")
AFTER = str(ROOT / "examples" / "after")

EXPECTED_TOOLS = {
    "open_site", "check", "find_findings", "resolve_url", "list_sitemaps", "sitemap_stats",
    "robots_test", "list_entities", "validate_entity", "cross_check", "fix_plan",
    "compare_sites", "rule_catalog", "explain_rule", "overview",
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
    opened = _call("open_site", {"path": BEFORE})
    assert "URL 10" in opened
    checked = _call("check", {})
    assert "판정 보류" in checked


def test_check_with_path_passes_after():
    assert "판정 통과" in _call("check", {"path": AFTER})


def test_check_without_open_is_error():
    assert "오류" in _call("check", {})


def test_find_findings_by_severity():
    _call("open_site", {"path": BEFORE})
    text = _call("find_findings", {"severity": "block"})
    assert "■" in text and "▲" not in text


def test_find_findings_by_area():
    _call("open_site", {"path": BEFORE})
    assert "[연결]" in _call("find_findings", {"area": "연결", "limit": 100})


def test_find_findings_by_rule():
    _call("open_site", {"path": BEFORE})
    assert "사이트맵 URL 을 robots 가 막음" in _call("find_findings", {"rule": "robots-blocks-sitemap-url"})


def test_find_findings_none_for_clean_site():
    _call("open_site", {"path": AFTER})
    assert "없습니다" in _call("find_findings", {})


def test_resolve_url_blocked():
    _call("open_site", {"path": BEFORE})
    assert "색인 불가" in _call("resolve_url", {"url": "https://blog.example.com/guestbook"})


def test_resolve_url_ok_after():
    _call("open_site", {"path": AFTER})
    assert "색인 가능" in _call("resolve_url", {"url": "https://blog.example.com/entry/apple-ai"})


def test_list_sitemaps():
    _call("open_site", {"path": BEFORE})
    text = _call("list_sitemaps", {})
    assert "인덱스" in text and "URL 목록" in text


def test_sitemap_stats():
    _call("open_site", {"path": BEFORE})
    text = _call("sitemap_stats", {})
    assert "중복" in text


def test_robots_test():
    _call("open_site", {"path": BEFORE})
    assert "차단" in _call("robots_test", {"url": "/guestbook"})


def test_list_entities():
    _call("open_site", {"path": BEFORE})
    assert "BlogPosting" in _call("list_entities", {})


def test_validate_entity_ok():
    payload = json.dumps({"@context": "https://schema.org", "@type": "Article", "headline": "가",
                          "image": "https://e.com/i.png", "datePublished": "2026-12-09",
                          "author": {"@type": "Person", "name": "김"}})
    assert "문제 0건" in _call("validate_entity", {"jsonld": payload})


def test_validate_entity_bad_type():
    assert "jsonld-unknown-type" in _call("validate_entity", {"jsonld": '{"@type": "BlogPostng"}'})


def test_validate_entity_broken_json():
    assert "JSON 오류" in _call("validate_entity", {"jsonld": '{"@type": }'})


def test_cross_check():
    _call("open_site", {"path": AFTER})
    assert "BlogPosting" in _call("cross_check", {})


def test_fix_plan_lists_blocks_first():
    _call("open_site", {"path": BEFORE})
    text = _call("fix_plan", {"limit": 3})
    assert "[block]" in text


def test_compare_sites():
    text = _call("compare_sites", {"before": BEFORE, "after": AFTER})
    assert "0 → 100" in text


def test_rule_catalog_area():
    assert "robots-disallow-all" in _call("rule_catalog", {"area": "색인"})


def test_explain_rule():
    assert "왜:" in _call("explain_rule", {"rule": "sitemap-html"})


def test_explain_unknown_rule():
    assert "모르는" in _call("explain_rule", {"rule": "nope"})


def test_overview_has_limits():
    _call("open_site", {"path": AFTER})
    assert "모르는 것" in _call("overview", {})


def test_missing_path_is_error():
    assert _call("open_site", {"path": "/no/such/dir"}).startswith("오류")


def test_sandbox_refuses_outside(monkeypatch, tmp_path):
    monkeypatch.setenv("INDEX_GUARD_DIR", str(tmp_path))
    assert "밖입니다" in _call("open_site", {"path": str(ROOT / "examples" / "after")})


def test_sandbox_relative_path(monkeypatch):
    monkeypatch.setenv("INDEX_GUARD_DIR", str(ROOT / "examples"))
    assert "열었습니다" in _call("open_site", {"path": "after"})


def test_stdio_server_roundtrip():
    params = StdioServerParameters(command=sys.executable, args=["-m", "index_guard.server"],
                                   cwd=str(ROOT), env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                opened = await session.call_tool("open_site", {"path": AFTER})
                result = await session.call_tool("check", {})
                return {t.name for t in tools.tools}, _text(opened), _text(result)

    names, opened, checked = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "열었습니다" in opened
    assert "판정 통과" in checked


def test_stdio_server_lists_tools_only():
    params = StdioServerParameters(command=sys.executable, args=["-m", "index_guard.server"],
                                   cwd=str(ROOT), env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                return {t.name for t in tools.tools}

    assert asyncio.run(scenario()) == EXPECTED_TOOLS
