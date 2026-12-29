"""MCP server — in-memory 와 stdio 서브프로세스가 같은 답을 준다."""

from __future__ import annotations

import asyncio
import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from helpers import EXAMPLES, p3
from proto_guard import server

BEFORE = str(EXAMPLES / "before")
AFTER = str(EXAMPLES / "after")

EXPECTED_TOOLS = {
    "reset", "load_bundle", "load_proto", "load_baseline", "list_files", "list_messages",
    "inspect_message", "list_services", "inspect_service", "find_symbol", "json_surface",
    "mcp_tools", "compare_baseline", "audit", "findings", "harden_plan", "write_fixed",
    "compare_audits", "verification_plan", "rule_catalog", "explain_rule", "overview",
}


def _text(result) -> str:
    return "\n".join(block.text for block in result.content if getattr(block, "text", None))


def _call(name: str, arguments: dict | None = None) -> str:
    async def scenario():
        async with Client(server.mcp) as client:
            return _text(await client.call_tool(name, arguments or {}))
    return asyncio.run(scenario())


@pytest.fixture(autouse=True)
def fresh_state():
    _call("reset")
    yield
    _call("reset")


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS
    assert server.TOOL_COUNT == 22


def test_reports_need_something_loaded():
    for tool, args in [("list_files", {}), ("list_messages", {}), ("inspect_message", {"name": "Book"}),
                       ("list_services", {}), ("inspect_service", {"name": "S"}), ("find_symbol", {"query": "x"}),
                       ("json_surface", {}), ("mcp_tools", {}), ("compare_baseline", {}), ("audit", {}),
                       ("findings", {}), ("harden_plan", {}), ("compare_audits", {}),
                       ("verification_plan", {}), ("write_fixed", {"out_dir": "/tmp/never-d43"})]:
        assert _call(tool, args).startswith("오류:"), tool


def test_load_bundle_before_tools():
    out = _call("load_bundle", {"path": BEFORE})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    files = _call("list_files")
    assert "protos/acme/library/v1/library.proto" in files and "proto3" in files
    msgs = _call("list_messages")
    assert "acme.library.v1.Book" in msgs and "[리소스 후보]" in msgs
    book = _call("inspect_message", {"name": "Book"})
    assert "reserved: 50 to 60" in book and "api_key" in book and "oneof level" in book
    assert _call("inspect_message", {"name": "Nope"}).startswith("오류:")
    svcs = _call("list_services")
    assert "acme.library.v1.LibraryService" in svcs and "server-stream" in svcs
    svc = _call("inspect_service", {"name": "LibraryService"})
    assert "GET /v1/{name=publishers/*/books/*}" in svc and "body=\"*\"" in svc
    assert _call("inspect_service", {"name": "Nope"}).startswith("오류:")
    found = _call("find_symbol", {"query": "book"})
    assert "field acme.library.v1.Book.book_name" in found or "book_name" in found
    assert "없습니다" in _call("find_symbol", {"query": "zzzz-nope"})

    audited = _call("audit", {"limit": 5, "grouped": True})
    assert "0/100" in audited and "보류" in audited and "규칙별" not in audited
    blocks = _call("findings", {"area": "diff", "severity": "block"})
    assert "diff-field-number-reused" in blocks and "diff-field-added" not in blocks
    notes = _call("findings", {"area": "diff", "severity": "note"})
    assert "diff-symbol-added" in notes
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")

    diff = _call("compare_baseline", {"limit": 200})
    assert "breaking 20 · dangerous 8 · compatible 19" in diff
    plan = _call("harden_plan")
    assert "자동 7건" in plan and "[사람]" in plan
    assert "protoc" in _call("verification_plan")
    assert "규칙 157종" in _call("rule_catalog")
    assert "diff-field-number-reused" in _call("rule_catalog", {"area": "diff"})
    assert "block" in _call("explain_rule", {"rule": "diff-field-number-reused"})
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류:")
    assert "하지 않는 것" in _call("overview")


def test_after_bundle_surface_and_tools():
    _call("load_bundle", {"path": AFTER})
    audited = _call("audit")
    assert "100/100" in audited and "판정 통과" in audited
    surface = _call("json_surface", {"message": "Book"})
    schema = json.loads(surface)
    assert schema["title"] == "acme.library.v1.Book"
    assert schema["properties"]["sizeBytes"]["type"] == "string"
    assert schema["x-proto-oneof"] == {"level": ["grade", "lexile"]}
    listing = _call("json_surface")
    assert "메시지" in listing and "Book" in listing
    assert _call("json_surface", {"message": "Nope"}).startswith("오류:")
    tools = _call("mcp_tools")
    assert "MCP 툴 8개" in tools and "get_book" in tools and "readOnlyHint" in tools
    assert "자동 0건" in _call("harden_plan")


def test_load_proto_and_baseline_text():
    clean = p3("// M.\nmessage M {\n  // f.\n  string a = 1;\n}")
    out = _call("load_proto", {"text": clean, "name": "clean.proto"})
    assert "열었습니다" in out and "보류" in out  # 기준선 없음 → hold
    out = _call("load_baseline", {"text": clean, "name": "clean.proto"})
    assert "기준선" in out
    audited = _call("audit")
    assert "100/100" in audited and "판정 통과" in audited
    bad = _call("load_proto", {"text": "message M { string a = ; }", "name": "bad.proto"})
    assert "parse-error" in bad


def test_write_fixed_flow_and_compare_audits(tmp_path):
    _call("load_bundle", {"path": BEFORE})
    out_dir = tmp_path / "fixed"
    text = _call("write_fixed", {"out_dir": str(out_dir)})
    assert "새 폴더" in text and "자동 적용 7건" in text and "해결 규칙 5종" in text
    assert (out_dir / "protos/acme/library/v1/library.proto").is_file()
    again = _call("write_fixed", {"out_dir": str(out_dir)})
    assert again.startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "점수 0 → 0" in cmp_text and "해결 규칙 5종" in cmp_text


def test_load_bundle_confined_dir(tmp_path, monkeypatch):
    import shutil
    src = tmp_path / "bundle"
    shutil.copytree(EXAMPLES / "after", src)
    monkeypatch.setenv("PROTO_GUARD_DIR", str(tmp_path))
    out = _call("load_bundle", {"path": "bundle"})
    assert "100/100" in out
    assert _call("load_bundle", {"path": "/etc"}).startswith("오류:")
    assert _call("write_fixed", {"out_dir": "../escape"}).startswith("오류:")
    fixed = _call("write_fixed", {"out_dir": "fixed-inside"})
    assert "새 폴더" in fixed and (tmp_path / "fixed-inside").is_dir()
    monkeypatch.delenv("PROTO_GUARD_DIR")


def test_stdio_subprocess_same_answers():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(EXAMPLES.parent)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "proto_guard.server"],
                                       cwd=str(EXAMPLES.parent), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_bundle", {"path": AFTER}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                surface = _text(await session.call_tool("mcp_tools", {}))
                return init.server_info.name, tools, loaded, audited, surface

    name, tools, loaded, audited, surface = asyncio.run(scenario())
    assert name == "proto-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
    assert "get_book" in surface
