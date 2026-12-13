"""진짜 MCP 서버 — in-memory 와 stdio 양쪽."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from conftest import AFTER, BEFORE  # noqa: E402
from query_guard import server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_workspace", "open_database", "list_tables", "table_report", "list_queries",
    "release_gate", "check_query", "explain_query", "plan_report", "find_problems",
    "workload_report", "suggest_indexes", "measure_index", "compare_queries",
    "rule_catalog", "explain_rule", "overview",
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


def test_open_workspace_and_gate():
    opened = _call("open_workspace", {"path": str(BEFORE)})
    assert "열었습니다" in opened and "쿼리 15개" in opened
    assert "판정 보류" in _call("release_gate", {})


def test_gate_without_open_is_error():
    assert _call("release_gate", {}).startswith("오류")


def test_list_queries():
    _call("open_workspace", {"path": str(AFTER)})
    text = _call("list_queries", {})
    assert "latest-orders" in text and "100/100" in text


def test_check_query_by_name_and_inline():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("check_query", {"query": "top-price"})
    assert "sort-temp-btree" in text
    inline = _call("check_query", {"query": "SELECT * FROM orders WHERE ordered_at LIKE 'a%'"})
    assert "pred-like-case-insensitive" in inline


def test_explain_query():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("explain_query", {"query": "SELECT * FROM orders WHERE customer_id = 1"})
    assert "SEARCH orders" in text


def test_plan_report_shows_agreement():
    _call("open_workspace", {"path": str(AFTER)})
    text = _call("plan_report", {})
    assert "예측 대 실측 일치" in text


def test_find_problems_filters():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("find_problems", {"severity": "block", "limit": 5})
    assert "■" in text
    none = _call("find_problems", {"rule": "no-such-rule"})
    assert "없습니다" in none


def test_workload_report():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("workload_report", {})
    assert "access-full-scan" in text


def test_suggest_indexes():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("suggest_indexes", {"query": "latest-orders"})
    assert "CREATE INDEX" in text


def test_measure_index_on_workspace():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("measure_index", {"query": "latest-orders", "repeats": 1})
    assert "→" in text and "행" in text


def test_compare_queries():
    _call("open_workspace", {"path": str(BEFORE)})
    text = _call("compare_queries", {
        "before_sql": "SELECT * FROM customer WHERE name LIKE 'kim%'",
        "after_sql": "SELECT * FROM customer WHERE name GLOB 'kim*'",
    })
    assert "해결" in text


def test_rule_catalog_and_explain():
    text = _call("rule_catalog", {})
    assert "규칙 합계" in text
    explained = _call("explain_rule", {"rule": "access-leftmost-prefix"})
    assert "왜:" in explained


def test_tables_and_table_report():
    _call("open_workspace", {"path": str(BEFORE)})
    assert "order_item" in _call("list_tables", {})
    assert "rowid 별칭" in _call("table_report", {"name": "orders"})
    assert "order_item" in _call("table_report", {})


def test_overview():
    _call("open_workspace", {"path": str(BEFORE)})
    assert "모르는 것" in _call("overview", {})


def test_open_database(tmp_path):
    import sqlite3
    path = tmp_path / "shop.db"
    conn = sqlite3.connect(path)
    conn.executescript((BEFORE / "schema.sql").read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    text = _call("open_database", {"path": str(path)})
    assert "읽기 전용" in text
    inline = _call("open_database", {"path": str(path),
                                     "sql": "SELECT * FROM orders WHERE total > 1"})
    assert "검사한 쿼리 1개" in inline


def test_stdio_server_lists_tools():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "query_guard.server"],
        env={"PYTHONPATH": str(ROOT)},
    )

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool("open_workspace", {"path": str(AFTER)})
                text = "\n".join(getattr(block, "text", "") for block in result.content
                                 if getattr(block, "text", None))
                return {tool.name for tool in tools.tools}, text

    names, opened = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "100/100" in opened or "열었습니다" in opened
