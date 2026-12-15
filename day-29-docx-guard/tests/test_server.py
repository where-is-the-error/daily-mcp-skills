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

from conftest import AFTER, BEFORE, make_docx, paragraph
from docx_guard import server

EXPECTED_TOOLS = {
    "open_document", "document_report", "check_file", "revision_report", "comment_report",
    "hidden_report", "metadata_report", "external_report", "media_report", "access_report",
    "pii_report", "structure_report", "find_text", "clean_document", "compare_documents",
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


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_report():
    opened = _call("open_document", {"path": str(BEFORE)})
    assert "열었습니다" in opened and "판정 보류" in opened
    assert "변경 기록 3" in opened


def test_document_report_before():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("document_report")
    assert "cmt-present" in text and "한계" in text


def test_check_file():
    text = _call("check_file", {"path": str(AFTER)})
    assert "판정 통과" in text


def test_requires_open():
    assert "먼저 open_document" in _call("revision_report")


def test_revision_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("revision_report")
    assert "지운 글자" in text and "게으르지만" in text


def test_comment_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("comment_report")
    assert "박서준" in text and "미해결" in text


def test_hidden_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("hidden_report")
    assert "숨김" in text and "2차 면접" in text


def test_metadata_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("metadata_report")
    assert "한빛소프트" in text and "고객코드" in text


def test_external_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("external_report")
    assert "Templates" in text and "DDEAUTO" in text


def test_media_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("media_report")
    assert "고아" in text


def test_access_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("access_report")
    assert "대체 텍스트" in text


def test_pii_report_masked():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("pii_report")
    assert "900***" in text and "900101-1234567" not in text


def test_structure_report():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("structure_report")
    assert "파트" in text and "OLE" in text


def test_find_text():
    _call("open_document", {"path": str(BEFORE)})
    assert "꼼꼼한" in _call("find_text", {"needle": "꼼꼼한"})
    assert "찾지 못했습니다" in _call("find_text", {"needle": "없는문장"})


def test_find_text_in_comment():
    _call("open_document", {"path": str(BEFORE)})
    assert "메모" in _call("find_text", {"needle": "면접"})


def test_clean_document(tmp_path):
    _call("open_document", {"path": str(BEFORE)})
    out = tmp_path / "server-cleaned.docx"
    text = _call("clean_document", {"output": str(out), "title": "지원서"})
    assert out.exists()
    assert "사라진 규칙" in text and "새 파일" in text


def test_clean_refuses_same_path():
    _call("open_document", {"path": str(BEFORE)})
    text = _call("clean_document", {"output": str(BEFORE)})
    assert "오류" in text and "같은 경로" in text


def test_clean_switches_state(tmp_path):
    _call("open_document", {"path": str(BEFORE)})
    out = tmp_path / "s2.docx"
    _call("clean_document", {"output": str(out)})
    assert "판정" in _call("document_report")


def test_compare_documents(tmp_path):
    out = tmp_path / "cmp.docx"
    _call("open_document", {"path": str(BEFORE)})
    _call("clean_document", {"output": str(out)})
    text = _call("compare_documents", {"other": str(AFTER)})
    assert "전 " in text and "후 " in text


def test_rule_catalog():
    text = _call("rule_catalog")
    assert "rev-present" in text and "pii-rrn" in text


def test_rule_catalog_area():
    assert "a11y-img-alt" in _call("rule_catalog", {"area": "a11y"})


def test_rule_catalog_bad_area():
    assert "오류" in _call("rule_catalog", {"area": "nope"})


def test_explain_rule():
    text = _call("explain_rule", {"rule": "rev-deleted-text"})
    assert "지운 문장이 파일에 남아 있다" in text and "고치기 —" in text


def test_explain_unknown_rule():
    assert "없습니다" in _call("explain_rule", {"rule": "rev-nope"})


def test_explain_suggests_near_rule():
    assert "rev-" in _call("explain_rule", {"rule": "rev-xyz"})


def test_overview():
    text = _call("overview")
    assert "규칙" in text and "하지 않는 것" in text


def test_missing_file_error():
    assert "오류" in _call("open_document", {"path": "/tmp/does-not-exist.docx"})


def test_sandbox_blocks_outside(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCX_GUARD_DIR", str(tmp_path))
    (tmp_path / "inside.docx").write_bytes(BEFORE.read_bytes())
    _call("open_document", {"path": "inside.docx"})
    text = _call("open_document", {"path": "/etc/passwd"})
    assert "밖입니다" in text


def test_stdio_subprocess():
    """MCP 클라이언트가 프로세스를 띄워 말을 걸어도 같은 답이 온다."""
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "docx_guard.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                result = await session.call_tool("check_file", {"path": str(BEFORE)})
                return tools, _text(result)
    tools, text = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "판정 보류" in text
