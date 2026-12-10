"""진짜 MCP 서버 — in-memory 와 stdio 양쪽."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from conftest import BROKEN, BUDGETS, FIXED, GLOSSARY
from i18n_guard import server

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_catalog", "release_gate", "list_locales", "find_problems", "inspect_key",
    "state_report", "placeholder_report", "plural_report", "glossary_report",
    "length_report", "consistency_report", "fix_plan", "apply_plan", "compare_catalogs",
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


def test_open_and_gate_hold():
    opened = _call("open_catalog", {"path": str(BROKEN), "glossary": str(GLOSSARY),
                                    "budgets": str(BUDGETS)})
    assert "열었습니다" in opened and "용어집" in opened
    assert "판정 보류" in _call("release_gate", {})


def test_gate_with_path_after():
    assert "판정 통과" in _call("release_gate", {"path": str(FIXED)})


def test_gate_without_open_is_error():
    assert "오류" in _call("release_gate", {})


def test_list_locales():
    _call("open_catalog", {"path": str(BROKEN)})
    text = _call("list_locales", {})
    assert "de" in text and "ko" in text


def test_find_problems_by_severity():
    _call("open_catalog", {"path": str(BROKEN)})
    text = _call("find_problems", {"severity": "block", "limit": 100})
    assert "■" in text and "▲" not in text.split("합계")[0]


def test_find_problems_by_rule_and_key():
    _call("open_catalog", {"path": str(BROKEN)})
    assert "상태 new" in _call("find_problems", {"rule": "state-new"})
    assert "home.plural" in _call("find_problems", {"key": "home.plural"})


def test_inspect_key():
    _call("open_catalog", {"path": str(BROKEN)})
    text = _call("inspect_key", {"key": "Settings"})
    assert "Settings" in text and "new" in text


def test_inspect_missing_key():
    _call("open_catalog", {"path": str(BROKEN)})
    assert "찾지 못했습니다" in _call("inspect_key", {"key": "nope"})


def test_state_plural_placeholder_reports():
    _call("open_catalog", {"path": str(BROKEN)})
    assert "state-new" in _call("state_report", {})
    assert "other" in _call("plural_report", {})
    assert "자리표시자" in _call("placeholder_report", {})


def test_glossary_and_length_reports():
    _call("open_catalog", {"path": str(BROKEN), "glossary": str(GLOSSARY),
                           "budgets": str(BUDGETS)})
    assert "메모" in _call("glossary_report", {})
    assert "예산" in _call("length_report", {})


def test_consistency_report():
    _call("open_catalog", {"path": str(BROKEN)})
    assert "editor.delete" in _call("consistency_report", {})


def test_fix_plan():
    _call("open_catalog", {"path": str(BROKEN)})
    text = _call("fix_plan", {"limit": 5})
    assert "추가할 키" in text and "손으로 고칠 것" in text


def test_apply_plan(tmp_path):
    _call("open_catalog", {"path": str(BROKEN)})
    text = _call("apply_plan", {"out": str(tmp_path / "out")})
    assert "추가한 키" in text and "0건" in text
    assert (tmp_path / "out/messages/de.json").exists()


def test_apply_plan_refuses_inside():
    _call("open_catalog", {"path": str(FIXED)})
    assert "오류" in _call("apply_plan", {"out": str(FIXED / "inside")})


def test_compare_catalogs():
    assert "→ 100" in _call("compare_catalogs", {"before": str(BROKEN), "after": str(FIXED)})


def test_rule_catalog_and_explain():
    assert "state-new" in _call("rule_catalog", {"area": "상태"})
    assert "왜:" in _call("explain_rule", {"rule": "state-new"})
    assert "모르는" in _call("explain_rule", {"rule": "nope"})


def test_overview_has_limits():
    _call("open_catalog", {"path": str(FIXED)})
    assert "모르는 것" in _call("overview", {})


def test_missing_path_is_error():
    assert _call("open_catalog", {"path": "/no/such/dir"}).startswith("오류")


def test_sandbox_refuses_outside(monkeypatch):
    monkeypatch.setenv("I18N_GUARD_DIR", str(ROOT / "examples"))
    assert "밖입니다" in _call("open_catalog", {"path": str(ROOT / "i18n_guard")})


def test_sandbox_relative(monkeypatch):
    monkeypatch.setenv("I18N_GUARD_DIR", str(ROOT / "examples"))
    assert "열었습니다" in _call("open_catalog", {"path": "fixed"})


def test_sandbox_apply_relative(monkeypatch, tmp_path):
    monkeypatch.setenv("I18N_GUARD_DIR", str(tmp_path))
    case = tmp_path / "case"
    case.mkdir()
    (case / "en.json").write_text('{"a": "A"}', encoding="utf-8")
    (case / "ko.json").write_text('{"a": "가"}', encoding="utf-8")
    _call("open_catalog", {"path": "case"})
    assert "새 폴더" in _call("apply_plan", {"out": "out"})
    assert (tmp_path / "out/en.json").exists()


def test_stdio_server_roundtrip():
    params = StdioServerParameters(command=sys.executable, args=["-m", "i18n_guard.server"],
                                   cwd=str(ROOT), env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                opened = await session.call_tool("open_catalog", {"path": str(FIXED)})
                gate = await session.call_tool("release_gate", {})
                return {t.name for t in tools.tools}, _text(opened), _text(gate)

    names, opened, gate = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "열었습니다" in opened
    assert "판정 통과" in gate
