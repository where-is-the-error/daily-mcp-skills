"""진짜 MCP 서버 — in-memory 와 stdio 양쪽."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from conftest import AFTER, BEFORE  # noqa: E402
from send_guard import server  # noqa: E402

EXPECTED_TOOLS = {
    "open_bundle", "release_gate", "list_messages", "spf_report", "dmarc_report",
    "dkim_report", "mx_report", "message_report", "alignment_report", "address_report",
    "lookalike_report", "find_problems", "compare_bundles", "check_address",
    "record_lookup", "rule_catalog", "explain_rule", "overview",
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


def test_open_and_gate():
    opened = _call("open_bundle", {"path": str(BEFORE)})
    assert "열었습니다" in opened and "메일 2통" in opened
    assert "판정 보류" in _call("release_gate", {})
    _call("open_bundle", {"path": str(AFTER)})
    assert "판정 통과" in _call("release_gate", {})
    assert "2048" in _call("dkim_report", {"selectors": "google"})


def test_gate_without_open_is_error():
    assert _call("release_gate", {}).startswith("오류")


def test_list_messages():
    _call("open_bundle", {"path": str(BEFORE)})
    text = _call("list_messages", {})
    assert "reminder.eml" in text and "notice.eml" in text


def test_domain_reports():
    _call("open_bundle", {"path": str(BEFORE)})
    assert "include:mail.mochidental.kr (SPF 없음)" in _call("spf_report", {})
    assert "p=none" in _call("dmarc_report", {})
    assert "1024" in _call("dkim_report", {})
    assert "mail.mochidental.kr" in _call("mx_report", {})
    assert "1024" in _call("dkim_report", {"selectors": "default"})


def test_message_and_alignment_reports():
    _call("open_bundle", {"path": str(BEFORE)})
    text = _call("message_report", {"name": "reminder.eml"})
    assert "msg-link-mismatch" in text
    align = _call("alignment_report", {"name": "reminder.eml"})
    assert "from=mochidental.kr" in align
    assert _call("message_report", {"name": "nope.eml"}).startswith("메일을 찾지 못했습니다")


def test_address_and_lookalike():
    _call("open_bundle", {"path": str(BEFORE)})
    assert "addr-typo" in _call("address_report", {"address": "a@gmial.com"})
    assert "addr-disposable" in _call("address_report", {"address": "a@mailinator.com"})
    text = _call("lookalike_report", {"fuzzers": "tld", "max_probe": 10})
    assert "변형 도메인" in text


def test_find_problems_and_compare():
    _call("open_bundle", {"path": str(BEFORE)})
    blocks = _call("find_problems", {"severity": "block", "limit": 3})
    assert "■" in blocks
    assert _call("find_problems", {"area": "nope"}) == "조건에 맞는 걸린 것이 없습니다"
    compared = _call("compare_bundles", {"before": str(BEFORE), "after": str(AFTER)})
    assert "해결" in compared and "100/100" in compared


def test_catalog_and_overview():
    text = _call("rule_catalog", {"area": "dmarc"})
    assert "DMARC —" in text and "dmarc-p-none" in text
    assert "왜:" in _call("explain_rule", {"rule": "spf-lookup-over"})
    overview = _call("overview", {})
    assert "하지 않는 것" in overview


def test_check_address():
    assert "걸린 것이 없습니다" in _call("check_address", {"address": "kim@example.com"})
    assert "addr-role" in _call("check_address", {"address": "info@example.com"})


def test_record_lookup_uses_fixture_when_asked():
    _call("open_bundle", {"path": str(AFTER)})
    text = _call("record_lookup", {"name": "_dmarc.mochidental.kr", "type": "TXT", "live": False})
    assert "p=reject" in text


def test_root_escape_is_refused(monkeypatch):
    monkeypatch.setenv("SEND_GUARD_DIR", str(BEFORE))
    assert _call("open_bundle", {"path": "../after"}).startswith("오류")


def test_stdio_subprocess_lists_tools_and_ranks():
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "send_guard.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("open_bundle", {"path": str(AFTER)}))
                gate = _text(await session.call_tool("release_gate", {}))
                return tools, opened, gate
    tools, opened, gate = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "열었습니다" in opened and "판정 통과" in gate
