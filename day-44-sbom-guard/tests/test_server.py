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

from helpers import EXAMPLES
from sbom_guard import server

BEFORE = str(EXAMPLES / "before")
AFTER = str(EXAMPLES / "after")

EXPECTED_TOOLS = {
    "reset", "load_bundle", "load_document", "list_documents", "stats", "audit", "release_gate",
    "findings", "components_report", "dependency_graph", "license_report",
    "completeness_report", "vex_report", "hash_report", "doc_report", "audit_file",
    "compare_audits", "compare_bundles", "write_fixed", "plan_fixes", "diff_sboms",
    "check_purl", "check_spdx_expression", "rule_catalog", "explain_rule", "overview",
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
    assert server.TOOL_COUNT == 26


def test_reports_need_something_loaded():
    for tool, args in [("list_documents", {}), ("stats", {}), ("audit", {}), ("release_gate", {}),
                       ("findings", {}), ("components_report", {}), ("dependency_graph", {}),
                       ("license_report", {}), ("completeness_report", {}), ("vex_report", {}),
                       ("hash_report", {}), ("doc_report", {}), ("plan_fixes", {}),
                       ("compare_audits", {}), ("write_fixed", {"out_dir": "/tmp/never-d44"})]:
        assert _call(tool, args).startswith("오류:"), tool


def test_load_bundle_before_tools():
    out = _call("load_bundle", {"path": BEFORE})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    docs = _call("list_documents")
    assert "cyclonedx/bom.json" in docs and "spdx/sbom.spdx.json" in docs
    st = json.loads(_call("stats"))
    assert st["components"] == 11 and st["vulnerabilities"] == 3 and st["spdx"] == 1
    gate = _call("release_gate")
    assert gate.startswith("RELEASE GATE: FAIL") and "점수 0/100" in gate
    audited = _call("audit", {"limit": 5, "grouped": True})
    assert "0/100" in audited and "나머지" in audited
    comps = _call("components_report", {"limit": 2})
    assert "express" in comps and "외 9개" in comps
    graph = _call("dependency_graph")
    assert "순환:" in graph and "ghost" in graph
    lic = _call("license_report")
    assert "AGPL-3.0-only" in lic and "카피레프트" in lic
    comp = _call("completeness_report")
    assert "컴포넌트 11" in comp and "hash" in comp
    vex = _call("vex_report")
    assert "CVE-2024-0001" in vex and "vex 규칙 걸림" in vex
    hs = _call("hash_report")
    assert "해시 없음" in hs and "hash 규칙 걸림" in hs
    dr = _call("doc_report")
    assert "doc·meta 규칙 걸림" in dr
    f = _call("findings", {"area": "spdx", "severity": "block", "limit": 3})
    assert "spdx-created-invalid" in f and "나머지" in f
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")


def test_load_document_and_audit_file():
    clean = json.dumps({
        "bomFormat": "CycloneDX", "specVersion": "1.6",
        "serialNumber": "urn:uuid:3e671687-395b-41f5-a30f-a58921a69b79", "version": 1,
        "metadata": {"timestamp": "2026-12-30T00:00:00Z",
                     "tools": [{"name": "t", "version": "1"}]},
        "components": []})
    out = _call("load_document", {"text": clean, "name": "inline/bom.json"})
    assert "열었습니다" in out and "주의" in out
    assert _call("load_document", {"text": "  "}).startswith("오류:")
    single = _call("audit_file", {"path": AFTER + "/cyclonedx/bom.json"})
    assert "100/100" in single and "판정 통과" in single
    assert _call("audit_file", {"path": "/etc/passwd"}).startswith("오류:")


def test_plan_and_write_fixed_flow(tmp_path):
    _call("load_bundle", {"path": BEFORE})
    plan = _call("plan_fixes")
    assert "자동 수정 17건" in plan and "comp-bomref-missing" in plan
    out_dir = tmp_path / "fixed"
    text = _call("write_fixed", {"out_dir": str(out_dir)})
    assert "새 폴더에 썼습니다" in text and "자동 적용 17건" in text and "해결 17종" in text
    assert (out_dir / "cyclonedx/bom.json").is_file()
    again = _call("write_fixed", {"out_dir": str(out_dir)})
    assert again.startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "점수 0 → 0" in cmp_text and "해결 17종" in cmp_text and "새로 생김 1종" in cmp_text


def test_compare_bundles_and_diff():
    cmp_text = _call("compare_bundles", {"before": BEFORE, "after": AFTER})
    assert "점수 0 → 100" in cmp_text and "해결 90종" in cmp_text
    d = _call("diff_sboms", {"base": BEFORE, "current": AFTER})
    assert "판정" in d and "삭제" in d


def test_purl_and_expression_tools():
    out = _call("check_purl", {"value": "pkg:npm/demo@1.0.0?a=1"})
    assert "type npm" in out and "canonical pkg:npm/demo@1.0.0?a=1" in out
    assert _call("check_purl", {"value": "pkg:npm/x%ZZ@1"}).startswith("문법 오류(encoding)")
    ex = _call("check_spdx_expression", {"value": "GPL-2.0-only OR MIT"})
    assert "의무 갈래(모든 OR 가지 공통) []" in ex
    ex2 = _call("check_spdx_expression", {"value": "GPL-2.0-only AND MIT"})
    assert "strong-copyleft" in ex2
    assert _call("check_spdx_expression", {"value": "MIT/Apache-2.0"}).startswith("문법 오류")


def test_catalog_explain_overview():
    cat = _call("rule_catalog", {"area": "vex"})
    assert "vex-id-missing" in cat and "comp-type-unknown" not in cat
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    assert "영역: hash" in _call("explain_rule", {"rule": "hash-alg-weak"})
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류:")
    ov = _call("overview")
    assert "sbom-guard" in ov and "하지 않는 일" in ov


def test_load_bundle_confined_dir(tmp_path, monkeypatch):
    import shutil
    src = tmp_path / "bundle"
    shutil.copytree(EXAMPLES / "after", src)
    monkeypatch.setenv("SBOM_GUARD_DIR", str(tmp_path))
    out = _call("load_bundle", {"path": "bundle"})
    assert "100/100" in out
    assert _call("load_bundle", {"path": "/etc"}).startswith("오류:")
    assert _call("audit_file", {"path": "../outside.json"}).startswith("오류:")
    assert _call("write_fixed", {"out_dir": "../escape"}).startswith("오류:")
    fixed = _call("write_fixed", {"out_dir": "fixed-inside"})
    assert "새 폴더에 썼습니다" in fixed and (tmp_path / "fixed-inside").is_dir()
    monkeypatch.delenv("SBOM_GUARD_DIR")


def test_stdio_subprocess_same_answers():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(EXAMPLES.parent)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "sbom_guard.server"],
                                       cwd=str(EXAMPLES.parent), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_bundle", {"path": AFTER}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                gate = _text(await session.call_tool("release_gate", {}))
                return init.server_info.name, tools, loaded, audited, gate

    name, tools, loaded, audited, gate = asyncio.run(scenario())
    assert name == "sbom-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
    assert gate.startswith("RELEASE GATE: PASS")
