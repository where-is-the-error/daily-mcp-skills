"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from conftest import LATIN_TEXT, make_font
from font_guard import server
from helpers import build

EXPECTED_TOOLS = {
    "open_font", "font_report", "open_site", "site_report", "audit_site",
    "coverage_report", "license_report", "metrics_report", "weight_report",
    "glyph_report", "fix_plan", "write_fixed_css", "write_required_chars",
    "compare_css", "compare_fonts", "rule_catalog", "explain_rule", "overview",
}

CSS = ("@font-face { font-family: 'T'; font-weight: 500; src: url('fonts/a.ttf'); }\n"
       "body { font-family: 'T'; }\n")


def _text(result) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content
                     if getattr(block, "text", None))


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


@pytest.fixture(autouse=True)
def fresh_state():
    server._STATE.clear()
    yield
    server._STATE.clear()


@pytest.fixture()
def site(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The 0123")
    build(tmp_path, CSS, fonts={"fonts/a.ttf": font}, text="The 0123 漢",
          html="<h1>The</h1>")
    return tmp_path


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_font_and_report(tmp_path):
    face = make_font(tmp_path / "a.ttf", text=LATIN_TEXT)
    text = _call("open_font", {"path": str(face)})
    assert "열었습니다" in text
    report = _call("font_report", {"text": "The quick 漢"})
    assert "UPM" in report


def test_open_site_and_audit(site):
    text = _call("open_site", {"css": str(site / "fonts.css"), "text": "The 0123 漢",
                               "html": str(site / "index.html")})
    assert "판정 보류" in text
    audit = _call("audit_site", {"limit": 3})
    assert "증거" in audit
    assert "css-no-fallback" in audit or "wt-css-vs-face" in audit


def test_reports(site):
    _call("open_site", {"css": str(site / "fonts.css"), "text": "The 0123 漢"})
    assert "덮음" in _call("coverage_report")
    assert "fsType" in _call("license_report")
    assert "UPM" in _call("metrics_report")
    assert "CSS" in _call("weight_report")
    assert "글리프" in _call("glyph_report")
    assert "쓰는 글자" in _call("site_report")


def test_fix_plan_and_writes(site, tmp_path):
    _call("open_site", {"css": str(site / "fonts.css"), "text": "The 0123 漢"})
    plan = _call("fix_plan")
    assert "CSS" in plan
    out = site / "fixed.css"
    text = _call("write_fixed_css", {"output": str(out)})
    assert out.exists()
    assert "전 " in text and "후 " in text
    chars = _call("write_required_chars", {"output": str(site / "chars.txt")})
    assert "쓰는 글자 목록" in chars


def test_compare_css_and_fonts(site, tmp_path):
    _call("open_site", {"css": str(site / "fonts.css"), "text": "The 0123"})
    other = site / "other.css"
    other.write_text("@font-face { font-family: 'T'; font-weight: 400; font-display: swap; "
                     "src: url('fonts/a.ttf') format('truetype'); }\n"
                     "body { font-family: 'T', system-ui, sans-serif; }\n", encoding="utf-8")
    text = _call("compare_css", {"other_css": str(other)})
    assert "→" in text
    _call("open_font", {"path": str(site / "fonts/a.ttf")})
    second = make_font(tmp_path / "b.ttf", text="The 0123 漢")
    compared = _call("compare_fonts", {"other": str(second)})
    assert "글자" in compared


def test_catalog_and_overview():
    catalog = _call("rule_catalog", {"area": "license"})
    assert "lic-no-embedding" in catalog
    explained = _call("explain_rule", {"rule": "cov-missing-text"})
    assert "왜:" in explained
    assert "font-guard" in _call("overview")


def test_errors_are_words_not_tracebacks():
    assert _call("audit_site").startswith("오류")
    assert _call("open_font", {"path": "/nope/missing.ttf"}).startswith("오류")
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류")


def test_root_escape_is_refused(site, monkeypatch):
    monkeypatch.setenv("FONT_GUARD_DIR", str(site))
    assert _call("open_font", {"path": "/etc/hostname"}).startswith("오류")


def test_stdio_subprocess(site):
    """MCP 클라이언트가 프로세스를 띄워 말을 걸어도 같은 답이 온다."""
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "font_guard.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                result = await session.call_tool(
                    "open_site", {"css": str(site / "fonts.css"), "text": "The 漢"})
                overview = await session.call_tool("overview", {})
                return tools, _text(result), _text(overview)
    tools, text, overview = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "판정" in text
    assert "font-guard" in overview
