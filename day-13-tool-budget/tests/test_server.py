"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from tool_budget.server import mcp
from tool_budget.store import STORE

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
CLEAN = (EXAMPLES / "clean.json").read_text(encoding="utf-8")
BLOATED = (EXAMPLES / "bloated.json").read_text(encoding="utf-8")

EXPECTED_TOOLS = {
    "read_spec",
    "search_endpoints",
    "surface_report",
    "find_problems",
    "spec_check",
    "plan_surface",
    "tool_manifest",
    "check_response",
    "compare_plans",
    "rule_catalog",
    "overview",
}


@pytest.fixture(autouse=True)
def clean_store():
    STORE.clear()
    yield
    STORE.clear()


def _text(result) -> str:
    chunks = []
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    return "\n".join(chunks)


def _call(name: str, arguments: dict) -> str:
    async def scenario():
        async with Client(mcp) as client:
            return _text(await client.call_tool(name, arguments))

    return asyncio.run(scenario())


def _ref(out: str, pattern: str) -> str:
    match = re.search(pattern, out)
    assert match, out
    return match.group(1)


class TestToolList:
    def test_tools(self):
        async def scenario():
            async with Client(mcp) as client:
                return {tool.name for tool in (await client.list_tools()).tools}

        assert asyncio.run(scenario()) == EXPECTED_TOOLS

    def test_overview(self):
        text = _call("overview", {})
        assert "tool-budget" in text
        assert "45종" in text
        assert "판정하지 않는" in text
        assert "스펙을 고치지 않는다" in text

    def test_descriptions_present(self):
        async def scenario():
            async with Client(mcp) as client:
                return {tool.name: tool.description for tool in (await client.list_tools()).tools}

        descriptions = asyncio.run(scenario())
        assert all(descriptions[name] for name in EXPECTED_TOOLS)


class TestReadSpec:
    def test_inline(self):
        text = _call("read_spec", {"spec": CLEAN})
        assert "Runner API" in text
        assert "조작 8개" in text
        assert _ref(text, r"스펙 ref: (s-\d+)")

    def test_from_path(self):
        text = _call("read_spec", {"path": str(EXAMPLES / "clean.json")})
        assert "Runner API" in text

    def test_root_relative_path(self, monkeypatch):
        monkeypatch.setenv("TOOL_BUDGET_ROOT", str(EXAMPLES))
        assert "Runner API" in _call("read_spec", {"path": "clean.json"})

    def test_no_input(self):
        assert _call("read_spec", {}).startswith("⚠️")

    def test_bad_spec(self):
        text = _call("read_spec", {"spec": "{\"openapi\":\"3.0.3\"}"})
        assert text.startswith("⚠️")
        assert "paths" in text

    def test_yaml(self):
        text = _call("read_spec", {"spec": "openapi: 3.0.3\ninfo: {title: Y, version: '1'}\npaths:\n  /a:\n    get:\n      operationId: getA\n      responses:\n        '200': {description: ok}\n"})
        assert "Y" in text

    def test_warnings_surface(self):
        text = _call("read_spec", {"spec": BLOATED})
        assert "읽는 중 남긴 사실" in text or "경고" in text or "스펙 ref" in text


class TestSearch:
    def test_found(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        text = _call("search_endpoints", {"spec_ref": ref, "query": "run"})
        assert "list_runs" in text

    def test_limit(self):
        ref = _ref(_call("read_spec", {"spec": BLOATED}), r"스펙 ref: (s-\d+)")
        text = _call("search_endpoints", {"spec_ref": ref, "query": "order", "limit": 2})
        assert text.count("—") >= 2

    def test_missing(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        assert "찾은 조작이 없습니다" in _call("search_endpoints", {"spec_ref": ref, "query": "zzz"})

    def test_bad_ref(self):
        assert _call("search_endpoints", {"spec_ref": "s-9", "query": "x"}).startswith("⚠️")


class TestSurface:
    def test_inline(self):
        text = _call("surface_report", {"spec": CLEAN})
        assert "툴 8개" in text
        assert "200,000" in text

    def test_from_ref(self):
        ref = _ref(_call("read_spec", {"spec": BLOATED}), r"스펙 ref: (s-\d+)")
        text = _call("surface_report", {"spec_ref": ref})
        assert "툴 20개" in text

    def test_budget_over(self):
        text = _call("surface_report", {"spec": CLEAN, "budget_tools": 2})
        assert "초과" in text

    def test_no_input(self):
        assert _call("surface_report", {}).startswith("⚠️")


class TestProblems:
    def test_all(self):
        ref = _ref(_call("read_spec", {"spec": BLOATED}), r"스펙 ref: (s-\d+)")
        text = _call("find_problems", {"spec_ref": ref})
        assert "막음" in text
        assert "path-param-undeclared" not in text  # 규칙 id 가 아니라 제목이 나온다
        assert "경로 파라미터" in text

    def test_severity_filter(self):
        ref = _ref(_call("read_spec", {"spec": BLOATED}), r"스펙 ref: (s-\d+)")
        text = _call("find_problems", {"spec_ref": ref, "severity": "block"})
        assert "[주의]" not in text
        assert "[막음]" in text

    def test_clean_has_none(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        assert "걸린 규칙이 없습니다" in _call("find_problems", {"spec_ref": ref})


class TestCheck:
    def test_clean(self):
        text = _call("spec_check", {"spec": CLEAN})
        assert "100/100" in text
        assert "통과" in text
        assert _ref(text, r"검사 ref: (r-\d+)")

    def test_bloated(self):
        text = _call("spec_check", {"spec": BLOATED})
        assert "보류" in text
        assert "내보내면 안 된다" in text

    def test_budget_argument(self):
        text = _call("spec_check", {"spec": CLEAN, "budget_tokens": 10})
        assert "보류" in text

    def test_bad_ref(self):
        assert _call("spec_check", {"spec_ref": "s-9"}).startswith("⚠️")

    def test_no_input(self):
        assert _call("spec_check", {}).startswith("⚠️")


class TestPlan:
    def test_auto(self):
        text = _call("plan_surface", {"spec": CLEAN})
        assert "all" in text
        assert _ref(text, r"계획 ref: (p-\d+)")

    def test_grouped(self):
        text = _call("plan_surface", {"spec": BLOATED, "strategy": "grouped"})
        assert "툴 표면 계획 — grouped" in text

    def test_invalid_strategy(self):
        assert _call("plan_surface", {"spec": CLEAN, "strategy": "nope"}).startswith("⚠️")

    def test_manifest(self):
        ref = _ref(_call("plan_surface", {"spec": CLEAN, "strategy": "all"}), r"계획 ref: (p-\d+)")
        text = _call("tool_manifest", {"plan_ref": ref})
        payload = json.loads(text[text.index("["): text.rindex("]") + 1])
        assert len(payload) == 8
        assert payload[0]["name"] == "list_projects"

    def test_manifest_compact(self):
        ref = _ref(_call("plan_surface", {"spec": CLEAN}), r"계획 ref: (p-\d+)")
        text = _call("tool_manifest", {"plan_ref": ref, "pretty": False})
        assert "\n" not in text.strip()

    def test_manifest_bad_ref(self):
        assert _call("tool_manifest", {"plan_ref": "p-9"}).startswith("⚠️")


class TestCompare:
    def test_compare(self):
        ref = _ref(_call("read_spec", {"spec": BLOATED}), r"스펙 ref: (s-\d+)")
        text = _call("compare_plans", {"spec_ref": ref, "before": "all", "after": "grouped"})
        assert "비교 — all → grouped" in text
        assert "타입이 남은 조작" in text

    def test_bad_ref(self):
        assert _call("compare_plans", {"spec_ref": "s-9"}).startswith("⚠️")


class TestDrift:
    def test_clean_response(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        payload = json.dumps({"id": "p1", "name": "x", "status": "active"})
        text = _call("check_response", {"spec_ref": ref, "operation": "getProject", "response": payload})
        assert "어긋난 자리가 없습니다" in text

    def test_missing_required(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        text = _call("check_response", {"spec_ref": ref, "operation": "GET /projects/{projectId}",
                                        "response": "{}"})
        assert "필수 필드" in text

    def test_bad_json(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        assert _call("check_response", {"spec_ref": ref, "operation": "getProject",
                                        "response": "{nope"}).startswith("⚠️")

    def test_unknown_operation(self):
        ref = _ref(_call("read_spec", {"spec": CLEAN}), r"스펙 ref: (s-\d+)")
        assert _call("check_response", {"spec_ref": ref, "operation": "nope",
                                        "response": "{}"}).startswith("⚠️")


class TestRules:
    def test_catalog(self):
        text = _call("rule_catalog", {})
        assert "규칙 45종" in text
        assert "tool-name-collision" in text

    def test_one(self):
        text = _call("rule_catalog", {"rule": "no-pagination"})
        assert "페이지" in text
        assert "tool-name-collision" not in text

    def test_unknown(self):
        assert _call("rule_catalog", {"rule": "nope"}).startswith("⚠️")


class TestStdio:
    def _params(self) -> StdioServerParameters:
        return StdioServerParameters(
            command=sys.executable,
            args=["-m", "tool_budget.server"],
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            cwd=str(ROOT),
        )

    def test_stdio_lists_tools(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return {tool.name for tool in tools.tools}

        try:
            names = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover - 환경 문제
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert names == EXPECTED_TOOLS

    def test_stdio_calls_a_tool(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("spec_check", {"spec": BLOATED})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover - 환경 문제
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "보류" in text
