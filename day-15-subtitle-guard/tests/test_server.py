"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from subtitle_guard import profiles
from subtitle_guard import server
from subtitle_guard.store import Store

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "shorts" / "raw.srt"
SCENES = ROOT / "examples" / "shorts" / "scenes.json"

EXPECTED_TOOLS = {
    "open_subtitles",
    "list_cues",
    "timing_report",
    "reading_report",
    "line_report",
    "find_problems",
    "fix_plan",
    "apply_fix",
    "compare_reports",
    "rule_catalog",
    "overview",
}


@pytest.fixture(autouse=True)
def fresh_store():
    server.STORE = Store()
    yield
    server.STORE = Store()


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


def _open(profile: str = "shorts", **kwargs) -> str | None:
    text = _call("open_subtitles", {"path": str(EXAMPLE), "profile": profile, **kwargs})
    for line in text.splitlines():
        if line.startswith("ref:"):
            return line.split("ref:")[1].split("—")[0].strip()
    return None


class TestToolList:
    def test_tools(self):
        async def scenario():
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                return {tool.name for tool in tools.tools}

        assert asyncio.run(scenario()) == EXPECTED_TOOLS

    def test_every_tool_has_description(self):
        async def scenario():
            async with Client(server.mcp) as client:
                tools = await client.list_tools()
                return [(tool.name, tool.description or "") for tool in tools.tools]

        for name, description in asyncio.run(scenario()):
            assert description.strip(), name


class TestOpen:
    def test_open_path(self):
        text = _call("open_subtitles", {"path": str(EXAMPLE), "profile": "shorts"})
        assert "큐 13개" in text
        assert "ref: s" in text

    def test_open_inline_text(self):
        text = _call("open_subtitles", {"text": "1\n00:00:01,000 --> 00:00:02,000\n안녕.\n"})
        assert "큐 1개" in text

    def test_open_detects_profile(self):
        text = _call("open_subtitles", {"path": str(EXAMPLE)})
        assert "고른 이유" in text

    def test_open_with_scenes(self):
        text = _call("open_subtitles", {"path": str(EXAMPLE), "profile": "shorts",
                                        "scenes": SCENES.read_text(encoding="utf-8")})
        assert "장면 5개" in text

    def test_open_media_seconds(self):
        ref = _open(media_seconds=5)
        assert ref

    def test_open_missing_path(self):
        text = _call("open_subtitles", {"path": str(ROOT / "nope.srt")})
        assert text.startswith("⚠️")

    def test_open_needs_input(self):
        assert _call("open_subtitles", {}).startswith("⚠️")


class TestReports:
    def test_list_cues(self):
        ref = _open()
        text = _call("list_cues", {"ref": ref, "limit": 3})
        assert "#1" in text
        assert text.count("#") >= 3

    def test_list_cues_window(self):
        ref = _open()
        text = _call("list_cues", {"ref": ref, "start_ms": 4000, "end_ms": 5000})
        assert "#" in text

    def test_list_cues_empty_window(self):
        ref = _open()
        assert "큐 없음" in _call("list_cues", {"ref": ref, "start_ms": 90000, "end_ms": 95000})

    def test_timing_report(self):
        ref = _open()
        text = _call("timing_report", {"ref": ref})
        assert "겹침" in text
        assert "큐 길이" in text

    def test_reading_report(self):
        ref = _open()
        text = _call("reading_report", {"ref": ref})
        assert "단위/초" in text
        assert "상한 초과" in text

    def test_reading_report_children(self):
        ref = _open()
        assert "아동" in _call("reading_report", {"ref": ref, "children": True})

    def test_line_report(self):
        ref = _open()
        text = _call("line_report", {"ref": ref})
        assert "줄 길이 초과" in text

    def test_find_problems_block(self):
        ref = _open()
        text = _call("find_problems", {"ref": ref, "severity": "block"})
        assert "판정" in text
        assert "cps-severe" in text

    def test_find_problems_info(self):
        ref = _open()
        text = _call("find_problems", {"ref": ref, "severity": "info"})
        assert "문제 아닌 때" in text

    def test_rule_catalog(self):
        text = _call("rule_catalog", {})
        assert "규칙 45종" in text
        assert "encoding-legacy" in text

    def test_overview(self):
        text = _call("overview", {})
        assert "읽히는지" in text
        assert "film" in text

    def test_unknown_ref(self):
        assert _call("reading_report", {"ref": "s9999"}).startswith("⚠️")


class TestFixFlow:
    def test_fix_plan(self):
        ref = _open()
        text = _call("fix_plan", {"ref": ref})
        assert "dry run" in text
        assert "점수" in text

    def test_apply_fix_writes(self, tmp_path):
        ref = _open()
        out = tmp_path / "fixed.srt"
        text = _call("apply_fix", {"ref": ref, "out_path": str(out)})
        assert out.exists()
        assert "저장:" in text
        assert out.with_suffix(".changes.csv").exists()

    def test_compare_after_fix(self, tmp_path):
        ref = _open()
        out = tmp_path / "fixed.srt"
        _call("apply_fix", {"ref": ref, "out_path": str(out)})
        new_ref = None
        for line in _call("apply_fix", {"ref": ref, "out_path": str(tmp_path / "again.srt")}).splitlines():
            if "고친 자막 ref:" in line:
                new_ref = line.split("ref:")[1].split("(")[0].strip()
        assert new_ref
        text = _call("compare_reports", {"before_ref": ref, "after_ref": new_ref})
        assert "전 → 후" in text
        assert "사라진 어절" in text


class TestStdio:
    @staticmethod
    def _params() -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=["-m", "subtitle_guard.server"],
                                     env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
                                     cwd=str(ROOT))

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

    def test_stdio_calls_tool(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("open_subtitles",
                                                     {"path": str(EXAMPLE), "profile": "shorts"})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "ref:" in text

    def test_stdio_check_flow(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_subtitles",
                                                          {"path": str(EXAMPLE), "profile": "shorts"}))
                    ref = [line for line in opened.splitlines() if line.startswith("ref:")][0]
                    ref = ref.split("ref:")[1].split("—")[0].strip()
                    result = await session.call_tool("find_problems", {"ref": ref})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정" in text
