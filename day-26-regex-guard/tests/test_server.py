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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from conftest import AFTER, BEFORE  # noqa: E402
from regex_guard import server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_ruleset", "release_gate", "list_patterns", "inspect_pattern", "validation_report",
    "backtracking_report", "measure_pattern", "attack_string", "charclass_report",
    "unicode_report", "group_report", "find_problems", "fix_pattern", "compare_rulesets",
    "explain_rule", "rule_catalog", "check_pattern", "overview",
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


def test_open_and_gate_before():
    opened = _call("open_ruleset", {"path": str(BEFORE)})
    assert "열었습니다" in opened and "패턴 11개" in opened
    assert "판정 보류" in _call("release_gate", {})


def test_gate_with_path_after():
    assert "판정 통과" in _call("release_gate", {"path": str(AFTER)})


def test_gate_without_open_is_error():
    assert _call("release_gate", {}).startswith("오류")


def test_list_patterns():
    _call("open_ruleset", {"path": str(AFTER)})
    text = _call("list_patterns", {})
    assert "email" in text and "통과" in text


def test_inspect_pattern_details():
    _call("open_ruleset", {"path": str(BEFORE)})
    text = _call("inspect_pattern", {"query": "tags"})
    assert "축약:" in text and "반복 겹침 2" in text


def test_validation_report_only_anchors():
    _call("open_ruleset", {"path": str(BEFORE)})
    text = _call("validation_report", {})
    assert "anchor-dollar-newline" in text


def test_backtracking_report_measures():
    _call("open_ruleset", {"path": str(BEFORE)})
    text = _call("backtracking_report", {"timeout": 0.08})
    assert "실측" in text and "backtrack-nested-repeat" in text


def test_measure_and_attack_string():
    _call("open_ruleset", {"path": str(BEFORE)})
    measured = _call("measure_pattern", {"name": "tags", "timeout": 0.08})
    assert "tags" in measured
    attack = _call("attack_string", {"name": "tags", "timeout": 0.08})
    assert "입력:" in attack


def test_charclass_unicode_group_reports():
    _call("open_ruleset", {"path": str(BEFORE)})
    assert "charclass" in _call("charclass_report", {})
    assert "unicode" in _call("unicode_report", {}) or "해당 없음" in _call("unicode_report", {})
    assert "group" in _call("group_report", {}) or "해당 없음" in _call("group_report", {})


def test_find_problems_filter():
    _call("open_ruleset", {"path": str(BEFORE)})
    text = _call("find_problems", {"severity": "block", "limit": 50})
    assert "■" in text


def test_fix_pattern():
    _call("open_ruleset", {"path": str(BEFORE)})
    text = _call("fix_pattern", {"name": "email"})
    assert "dollar-to-Z" in text


def test_compare_rulesets():
    text = _call("compare_rulesets", {"before": str(BEFORE), "after": str(AFTER),
                                      "timeout": 0.08})
    assert "100/100" in text


def test_rule_catalog_and_explain():
    text = _call("rule_catalog", {})
    assert "합계 75종" in text
    explained = _call("explain_rule", {"rule": "backtrack-nested-repeat"})
    assert "왜:" in explained


def test_check_pattern_inline():
    text = _call("check_pattern", {"pattern": "^[a-z]+$", "where": "match"})
    assert "anchor-dollar-newline" in text


def test_overview():
    _call("open_ruleset", {"path": str(AFTER)})
    assert "모르는 것" in _call("overview", {})


def test_unknown_query_is_error():
    _call("open_ruleset", {"path": str(AFTER)})
    assert _call("inspect_pattern", {"query": "없는패턴"}).startswith("패턴을 찾지")


def test_rule_catalog_area():
    text = _call("rule_catalog", {"area": "반복"})
    assert "backtrack-measured-timeout" in text


def test_stdio_server_lists_tools():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "regex_guard.server"],
        env={"PYTHONPATH": str(ROOT)},
    )

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool("open_ruleset", {"path": str(AFTER)})
                text = "\n".join(getattr(block, "text", "") for block in result.content
                                 if getattr(block, "text", None))
                return {tool.name for tool in tools.tools}, text

    names, opened = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "패턴 11개" in opened
