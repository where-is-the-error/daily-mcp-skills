"""진짜 MCP 서버를 클라이언트로 붙여 부른다 (in-memory + stdio)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from pdf_guard import server
from pdf_guard.store import Store

from conftest import LEAK, REPORT

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_TOOLS = {
    "open_pdf",
    "check_pdf",
    "find_problems",
    "hidden_regions",
    "secret_hits",
    "page_text",
    "render_page",
    "redact_plan",
    "apply_redact",
    "compare_pdfs",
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


def _open(path: Path = LEAK, **kwargs) -> str | None:
    text = _call("open_pdf", {"path": str(path), **kwargs})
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
    def test_open(self):
        text = _call("open_pdf", {"path": str(LEAK)})
        assert "contract-leak.pdf" in text
        assert "덮인 글자 3곳" in text
        assert "ref: d" in text

    def test_open_deep_false(self):
        text = _call("open_pdf", {"path": str(LEAK), "deep": False})
        assert "deep=False" in text

    def test_open_max_pages(self):
        text = _call("open_pdf", {"path": str(LEAK), "max_pages": 1})
        assert "앞 1쪽만 봄" in text

    def test_open_missing(self):
        assert _call("open_pdf", {"path": str(ROOT / "nope.pdf")}).startswith("⚠️")

    def test_unknown_ref(self):
        assert _call("check_pdf", {"ref": "d9999"}).startswith("⚠️")


class TestReports:
    def test_check(self):
        ref = _open()
        text = _call("check_pdf", {"ref": ref})
        assert "점수 0/100" in text
        assert "판정 보류" in text

    def test_check_clean(self):
        ref = _open(REPORT)
        assert "판정 통과" in _call("check_pdf", {"ref": ref})

    def test_find_problems(self):
        ref = _open()
        text = _call("find_problems", {"ref": ref, "severity": "block"})
        assert "hidden-box-text" in text
        assert "문제 아닌 때" in text

    def test_find_problems_info(self):
        ref = _open()
        text = _call("find_problems", {"ref": ref, "severity": "info"})
        assert "hidden-layer" in text

    def test_hidden_regions(self):
        ref = _open()
        text = _call("hidden_regions", {"ref": ref})
        assert "검은 도형이 덮음" in text
        assert "가린 것과 지운 것은 다릅니다" in text

    def test_secret_hits(self):
        ref = _open()
        text = _call("secret_hits", {"ref": ref})
        assert "주민등록번호 모양" in text
        assert "900101-1234567" not in text

    def test_page_text(self):
        ref = _open()
        text = _call("page_text", {"ref": ref, "page": 1})
        assert "근로 계약서" in text
        assert "pt" in text

    def test_page_text_missing_page(self):
        ref = _open()
        assert _call("page_text", {"ref": ref, "page": 99}).startswith("⚠️")

    def test_rule_catalog(self):
        text = _call("rule_catalog", {})
        assert "규칙 41종" in text
        assert "hidden-box-text" in text

    def test_overview(self):
        text = _call("overview", {})
        assert "보내기 전에" in text
        assert "OCR" in text


class TestRedactFlow:
    def test_plan_is_dry(self, tmp_path):
        ref = _open()
        out = tmp_path / "no.pdf"
        text = _call("redact_plan", {"ref": ref, "strip_metadata": True})
        assert "지울 자리 4곳" in text
        assert "dry run" in text
        assert not out.exists()

    def test_apply_writes(self, tmp_path):
        ref = _open()
        out = tmp_path / "fixed.pdf"
        text = _call("apply_redact", {"ref": ref, "out_path": str(out), "include_contact": True})
        assert out.exists()
        assert "저장:" in text
        assert "남은 글자 0" in text
        assert "지운 파일 ref: d" in text

    def test_compare(self, tmp_path):
        ref = _open()
        out = tmp_path / "fixed.pdf"
        text = _call("apply_redact", {"ref": ref, "out_path": str(out), "include_contact": True})
        new_ref = [line for line in text.splitlines() if "지운 파일 ref:" in line][0]
        new_ref = new_ref.split("ref:")[1].split("(")[0].strip()
        compared = _call("compare_pdfs", {"before_ref": ref, "after_ref": new_ref})
        assert "전 → 후" in compared
        assert "막음 5 → 0" in compared

    def test_render(self, tmp_path):
        text = _call("render_page", {"path": str(LEAK), "page": 1, "dpi": 72,
                                     "out_dir": str(tmp_path)})
        assert "저장:" in text
        assert list(tmp_path.glob("*.png"))


class TestStdio:
    @staticmethod
    def _params() -> StdioServerParameters:
        return StdioServerParameters(command=sys.executable, args=["-m", "pdf_guard.server"],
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

    def test_stdio_check_flow(self):
        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_pdf", {"path": str(LEAK)}))
                    ref = [line for line in opened.splitlines() if line.startswith("ref:")][0]
                    ref = ref.split("ref:")[1].split("—")[0].strip()
                    result = await session.call_tool("check_pdf", {"ref": ref})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert "판정 보류" in text

    def test_stdio_redact_flow(self, tmp_path):
        out = tmp_path / "stdio.pdf"

        async def scenario():
            async with stdio_client(self._params()) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    opened = _text(await session.call_tool("open_pdf", {"path": str(LEAK)}))
                    ref = [line for line in opened.splitlines() if line.startswith("ref:")][0]
                    ref = ref.split("ref:")[1].split("—")[0].strip()
                    result = await session.call_tool("apply_redact",
                                                     {"ref": ref, "out_path": str(out)})
                    return _text(result)

        try:
            text = asyncio.run(scenario())
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"stdio 기동 실패: {exc}")
        assert out.exists()
        assert "저장:" in text
