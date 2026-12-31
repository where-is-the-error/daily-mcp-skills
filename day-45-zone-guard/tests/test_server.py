"""MCP server — in-memory 와 stdio 서브프로세스가 같은 답을 준다."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from helpers import EXAMPLES
from zone_guard import server

BEFORE = str(EXAMPLES / "before" / "example.com.zone")
AFTER = str(EXAMPLES / "after" / "example.com.zone")

EXPECTED_TOOLS = {
    "reset", "load_zone", "load_text", "stats", "records_report", "mail_report",
    "dnssec_report", "delegation_report", "ttl_report", "name_report", "audit",
    "release_gate", "findings", "audit_file", "compare_audits", "compare_zones",
    "plan_fixes", "write_fixed", "diff_zones", "check_name", "check_ttl",
    "rule_catalog", "explain_rule", "overview",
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
    assert server.TOOL_COUNT == 24
    assert len(EXPECTED_TOOLS) == 24


def test_reports_need_zone_loaded():
    for tool in ("stats", "records_report", "mail_report", "dnssec_report", "delegation_report",
                 "ttl_report", "name_report", "audit", "release_gate", "findings", "plan_fixes",
                 "compare_audits"):
        assert _call(tool).startswith("오류:"), tool
    assert _call("write_fixed", {"out_path": "/tmp/never-d45.zone"}).startswith("오류:")


def test_load_zone_before_and_reports():
    out = _call("load_zone", {"path": BEFORE})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    st = json.loads(_call("stats"))
    assert st["records"] == 57 and st["owners"] == 28 and st["types"] == 13
    assert st["score"] == 0 and st["verdict"] == "hold"
    recs = _call("records_report", {"type": "A", "limit": 3})
    assert " A " in recs and "나머지 14개" in recs and "SOA" not in recs
    assert "mail-spf-multiple" in _call("mail_report")
    assert "ds-digest-length" in _call("dnssec_report")
    assert "deleg-ns-single" in _call("delegation_report")
    assert "ttl-rrset-mixed" in _call("ttl_report")
    assert "name-doubled-origin" in _call("name_report")
    gate = _call("release_gate")
    assert gate.startswith("RELEASE GATE: FAIL") and "점수 0/100" in gate
    audited = _call("audit", {"limit": 5, "grouped": True})
    assert "0/100" in audited and "×" in audited and "나머지 규칙" in audited
    found = _call("findings", {"area": "caa", "severity": "block", "limit": 2})
    assert "caa-flags-invalid" in found
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")


def test_load_text_and_audit_file():
    clean = ("$ORIGIN example.com.\n$TTL 3600\n"
             "@ IN SOA ns1.example.com. hostmaster.example.com. 2026123001 7200 900 1209600 600\n"
             "@ IN NS ns1.example.com.\n@ IN NS ns2.example.com.\n"
             "ns1 IN A 203.0.113.10\nns2 IN A 203.0.113.11\n")
    out = _call("load_text", {"text": clean, "name": "inline.zone"})
    assert "열었습니다" in out and "100/100" in out and "통과" in out
    assert _call("load_text", {"text": "   "}).startswith("오류:")
    assert _call("release_gate").startswith("RELEASE GATE: PASS")
    single = _call("audit_file", {"path": BEFORE})
    assert "0/100" in single and "판정 보류" in single
    assert _call("audit_file", {"path": "/etc/passwd"}).startswith("오류:")


def test_plan_and_write_fixed_flow(tmp_path):
    _call("load_zone", {"path": BEFORE})
    plan = _call("plan_fixes")
    assert "자동 수정 7건" in plan and "hygiene-dup-record" in plan
    out_path = tmp_path / "fixed.zone"
    text = _call("write_fixed", {"out_path": str(out_path)})
    assert "새 파일에 썼습니다" in text and "자동 적용 7건" in text and "해결 5종(지적 7건)" in text
    assert out_path.is_file()
    assert _call("write_fixed", {"out_path": str(out_path)}).startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "막음 22 → 22" in cmp_text and "해결 5종" in cmp_text


def test_compare_zones_and_diff():
    cmp_text = _call("compare_zones", {"before": BEFORE, "after": AFTER})
    assert "점수 0 → 100" in cmp_text and "해결 55종" in cmp_text
    d = _call("diff_zones", {"base": BEFORE, "current": AFTER})
    assert "추가" in d and "삭제" in d and "SOA serial" in d


def test_check_name_and_ttl():
    out = _call("check_name", {"value": "WWW", "origin": "example.com."})
    assert "www.example.com." in out and "문제 없음" in out
    bad = _call("check_name", {"value": "bad$name.example.com."})
    assert "name-label-illegal-char" in bad
    assert _call("check_name", {"value": "www"}).startswith("오류:")
    assert "5400" in _call("check_ttl", {"value": "1h30m"})
    assert _call("check_ttl", {"value": "abc"}).startswith("오류:")


def test_catalog_explain_overview():
    cat = _call("rule_catalog", {"area": "deleg"})
    assert "deleg-glue-missing" in cat and "caa-flags-invalid" not in cat
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    assert "영역: dnssec" in _call("explain_rule", {"rule": "ds-digest-length"})
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류:")
    ov = _call("overview")
    assert "zone-guard" in ov and "하지 않는 것" in ov


def test_confined_dir(tmp_path, monkeypatch):
    src = tmp_path / "zones"
    src.mkdir()
    shutil.copy(EXAMPLES / "after" / "example.com.zone", src / "example.com.zone")
    monkeypatch.setenv("ZONE_GUARD_DIR", str(tmp_path))
    out = _call("load_zone", {"path": "zones/example.com.zone"})
    assert "100/100" in out
    assert _call("load_zone", {"path": "/etc/passwd"}).startswith("오류:")
    assert _call("audit_file", {"path": "../outside.zone"}).startswith("오류:")
    assert _call("write_fixed", {"out_path": "../escape.zone"}).startswith("오류:")
    fixed = _call("write_fixed", {"out_path": "fixed-inside.zone"})
    assert "새 파일에 썼습니다" in fixed and (tmp_path / "fixed-inside.zone").is_file()
    monkeypatch.delenv("ZONE_GUARD_DIR")


def test_stdio_subprocess_same_answers():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(EXAMPLES.parent)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "zone_guard.server"],
                                       cwd=str(EXAMPLES.parent), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_zone", {"path": AFTER}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                gate = _text(await session.call_tool("release_gate", {}))
                return init.server_info.name, tools, loaded, audited, gate

    name, tools, loaded, audited, gate = asyncio.run(scenario())
    assert name == "zone-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
    assert gate.startswith("RELEASE GATE: PASS")
