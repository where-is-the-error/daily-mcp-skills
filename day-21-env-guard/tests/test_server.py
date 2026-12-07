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

from env_guard import server

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
BEFORE = str(EXAMPLES / "before")
AFTER = str(EXAMPLES / "after")
STORE = str(EXAMPLES / "store.json")
SECRET = "sk_live_51H8xQ2abcdef"

EXPECTED_TOOLS = {
    "open_project", "check", "find_findings", "key_matrix", "key_detail", "required_keys",
    "unused_keys", "store_compare", "export_example", "compare_projects", "rule_catalog",
    "explain_rule", "overview",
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


def test_open_project_then_check():
    opened = _call("open_project", {"path": BEFORE, "store": STORE, "env": "production"})
    assert "example" in opened
    text = _call("check", {})
    assert "판정 보류" in text


def test_check_after_passes():
    _call("open_project", {"path": AFTER, "store": STORE, "env": "production"})
    assert "판정 통과" in _call("check", {})


def test_check_without_open_is_error():
    assert _call("check", {}).startswith("오류:")


def test_check_hides_secret():
    _call("open_project", {"path": BEFORE, "store": STORE, "env": "production"})
    text = _call("check", {"limit": 200})
    assert SECRET not in text


def test_check_with_path_argument():
    text = _call("check", {"path": AFTER, "limit": 5})
    assert "env-guard" in text


def test_find_findings_severity():
    text = _call("find_findings", {"path": BEFORE, "severity": "block"})
    assert "■" in text and "▲" not in text


def test_find_findings_none():
    assert "없습니다" in _call("find_findings", {"path": AFTER, "severity": "warn"})


def test_key_matrix():
    text = _call("key_matrix", {"path": AFTER})
    assert "DATABASE_URL" in text and "코드" in text


def test_key_detail():
    text = _call("key_detail", {"path": AFTER, "key": "DATABASE_URL"})
    assert "DATABASE_URL" in text


def test_required_keys():
    text = _call("required_keys", {"path": AFTER})
    assert "DATABASE_URL" in text


def test_unused_keys():
    assert "SMTP_PASSWORD" in _call("unused_keys", {"path": AFTER})


def test_store_compare():
    _call("open_project", {"path": BEFORE, "store": STORE, "env": "production"})
    text = _call("store_compare", {})
    assert "infisical" in text


def test_store_compare_without_store():
    _call("open_project", {"path": AFTER})
    assert "없습니다" in _call("store_compare", {})


def test_export_example_writes_new_file(tmp_path):
    _call("open_project", {"path": AFTER})
    out = tmp_path / "draft.env.example"
    text = _call("export_example", {"out_path": str(out)})
    assert out.exists() and "썼습니다" in text


def test_export_example_refuses_existing(tmp_path):
    _call("open_project", {"path": AFTER})
    out = tmp_path / "exists.env.example"
    out.write_text("keep")
    text = _call("export_example", {"out_path": str(out)})
    assert "덮어쓰지 않았습니다" in text
    assert out.read_text() == "keep"


def test_compare_projects():
    text = _call("compare_projects", {"before": BEFORE, "after": AFTER, "store": STORE, "env": "production"})
    assert "고치기 전 → 후" in text


def test_rule_catalog_and_explain():
    assert "store-key-not-declared" in _call("rule_catalog", {"area": "저장소"})
    assert "왜:" in _call("explain_rule", {"rule_id": "dotenv-duplicate-key"})


def test_explain_unknown():
    assert "없는 규칙" in _call("explain_rule", {"rule_id": "nope"})


def test_overview():
    text = _call("overview", {})
    assert "env-guard" in text
    assert "53" in text
    assert "모르는 것" in text


def test_missing_path_is_error():
    assert _call("open_project", {"path": "/nope/x"}).startswith("오류:")


def test_path_escape_refused(monkeypatch, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / ".env.example").write_text("A=1\n")
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("ENV_GUARD_DIR", str(root))
    text = _call("open_project", {"path": "../outside"})
    assert text.startswith("오류:") and "밖" in text


def test_relative_path_under_root(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / ".env.example").write_text("A=1\n")
    monkeypatch.setenv("ENV_GUARD_DIR", str(root))
    assert "example" in _call("open_project", {"path": "."})


def test_stdio_server_lists_tools():
    params = StdioServerParameters(command=sys.executable, args=["-m", "env_guard.server"],
                                   env=None)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool("overview", {})
                return {t.name for t in tools.tools}, _text(result)

    names, text = asyncio.run(scenario())
    assert names == EXPECTED_TOOLS
    assert "env-guard" in text
