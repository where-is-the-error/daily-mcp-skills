"""MCP server — in-memory and stdio subprocess give the same answers."""

from __future__ import annotations

import asyncio
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from graphql_guard import server

from helpers import EXAMPLES

BEFORE = str(EXAMPLES / "before")
AFTER = str(EXAMPLES / "after")

EXPECTED_TOOLS = {
    "reset", "load_bundle", "load_schema", "load_operation", "load_baseline", "set_policy",
    "list_types", "inspect_type", "find_field", "validate_operation", "operation_metrics",
    "audit", "findings", "compare_schemas", "unused_types", "harden_plan", "write_fixed",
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
    for tool, args in [("list_types", {}), ("operation_metrics", {}), ("audit", {}), ("findings", {}),
                       ("harden_plan", {}), ("compare_audits", {}), ("verification_plan", {}),
                       ("write_fixed", {"out_dir": "/tmp/x-never"}), ("unused_types", {}),
                       ("compare_schemas", {}), ("inspect_type", {"name": "User"}),
                       ("find_field", {"query": "User"}), ("validate_operation", {"text": "{ me { id } }"})]:
        assert _call(tool, args).startswith("오류:"), tool


def test_load_bundle_before_and_audit():
    out = _call("load_bundle", {"path": BEFORE})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    audit = _call("audit", {"limit": 30})
    assert "cost-depth-exceeded" in audit and "한계:" in audit
    grouped = _call("audit", {"limit": 2, "grouped": True})
    assert "── 막음" in grouped
    found = _call("findings", {"area": "cost", "severity": "block"})
    assert "cost-depth-exceeded" in found and "diff-type-removed" not in found
    notes = _call("findings", {"area": "diff", "severity": "note"})
    assert "diff-compatible-change" in notes
    assert "걸린 규칙이 없습니다" in _call("findings", {"area": "op", "severity": "hold"})
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")


def test_load_bundle_after_tools():
    _call("load_bundle", {"path": AFTER})
    types = _call("list_types")
    assert "User" in types and "ENUM" in types.upper() or "enum" in types
    enum_types = _call("list_types", {"kind": "ENUM"})
    assert "PostStatus" in enum_types and "User" not in enum_types
    assert _call("list_types", {"kind": "NOPE"}).startswith("오류:")
    user = _call("inspect_type", {"name": "User"})
    assert "implements: Node" in user and "followers" in user
    assert _call("inspect_type", {"name": "NoSuch"}).startswith("오류:")
    assert "User.posts: PostConnection!" in _call("find_field", {"query": "User.posts"})
    valid = _call("validate_operation", {"text": "query Q { me { id name } }"})
    assert "검증 오류가 없습니다" in valid and "지표:" in valid
    invalid = _call("validate_operation", {"text": "query Q { me { nope } }"})
    assert "op-unknown-field" in invalid
    assert _call("validate_operation", {"text": "query {"}).startswith("오류:")
    metrics = _call("operation_metrics")
    assert "GetFeed · query · 깊이 5" in metrics
    diff_text = _call("compare_schemas")
    assert "breaking 0" in diff_text and "compatible 9" in diff_text
    assert "닿지 않는 타입이 없습니다" in _call("unused_types")
    assert "자동 수정 가능 0건" in _call("harden_plan")
    assert "규칙 137종" in _call("rule_catalog")
    assert "cost-depth-exceeded" in _call("rule_catalog", {"area": "cost"})
    assert "막음" in _call("explain_rule", {"rule": "cost-depth-exceeded"})
    assert "하지 않는 것" in _call("overview")
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류:")


def test_loaders_and_policy():
    from helpers import CLEAN_QUERY_SDL
    out = _call("load_schema", {"text": CLEAN_QUERY_SDL})
    assert "열었습니다" in out and "스키마" in out
    out = _call("load_operation", {"text": "query Q { me { id } }", "name": "q.graphql"})
    assert "오프레이션" in out or "오퍼레이션" in out
    out = _call("load_baseline", {"text": CLEAN_QUERY_SDL})
    assert "기준선" in out
    pol = _call("set_policy", {"json_text": '{"max_depth": 3, "max_complexity": 100}'})
    assert "max_depth 3" in pol
    audited = _call("audit")
    assert "100/100" in audited and "판정 통과" in audited
    assert _call("set_policy", {"json_text": "{bad"}).count("policy-parse-error") >= 1
    assert _call("set_policy", {}).startswith("오류:")
    assert "max_depth 7" in _call("set_policy", {"clear": True})


def test_compare_schemas_with_text_argument():
    _call("load_bundle", {"path": AFTER})
    old = (EXAMPLES / "before" / "baseline.graphql").read_text()
    new_broken = old.replace('type Post implements Node {', 'type Post {')
    text = _call("compare_schemas", {"baseline_text": old})
    assert "breaking 0" in text
    _call("load_schema", {"text": new_broken})
    broken = _call("compare_schemas", {"baseline_text": old})
    assert "diff-interface-removed" in broken and "breaking" in broken
    assert _call("compare_schemas", {"baseline_text": "type {"}).startswith("오류:")


def test_write_fixed_flow(tmp_path):
    _call("load_bundle", {"path": BEFORE})
    out_dir = tmp_path / "fixed"
    text = _call("write_fixed", {"out_dir": str(out_dir)})
    assert "새 폴더" in text and "자동 수정 6개" in text and "해결 6종" in text
    assert (out_dir / "schema.graphql").is_file()
    again = _call("write_fixed", {"out_dir": str(out_dir)})
    assert again.startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "전:" in cmp_text and "해결" in cmp_text
    assert _call("write_fixed", {"out_dir": str(tmp_path / "missing-parent" / "x")}).startswith("새 폴더")
    bad = tmp_path / "file.txt"
    bad.write_text("x")
    assert _call("write_fixed", {"out_dir": str(bad)}).startswith("오류:")


def test_load_bundle_confined_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPHQL_GUARD_DIR", str(EXAMPLES / "after"))
    out = _call("load_bundle", {"path": "."})
    assert "100/100" in out
    assert _call("load_bundle", {"path": "/etc"}).startswith("오류:")
    assert _call("write_fixed", {"out_dir": "../escape"}).startswith("오류:")
    fixed = _call("write_fixed", {"out_dir": "fixed-inside"})
    assert "새 폴더" in fixed and (EXAMPLES / "after" / "fixed-inside").is_dir()
    import shutil
    shutil.rmtree(EXAMPLES / "after" / "fixed-inside")
    monkeypatch.delenv("GRAPHQL_GUARD_DIR")


def test_validate_operation_does_not_change_state():
    _call("load_bundle", {"path": AFTER})
    _call("validate_operation", {"text": "query X { me { nope } }"})
    assert "100/100" in _call("audit")


def test_stdio_subprocess_same_answers():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(EXAMPLES.parent)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "graphql_guard.server"],
                                       cwd=str(EXAMPLES.parent), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_bundle", {"path": AFTER}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                metrics = _text(await session.call_tool("operation_metrics", {}))
                return init.server_info.name, tools, loaded, audited, metrics

    name, tools, loaded, audited, metrics = asyncio.run(scenario())
    assert name == "graphql-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
    assert "GetFeed · query · 깊이 5" in metrics
