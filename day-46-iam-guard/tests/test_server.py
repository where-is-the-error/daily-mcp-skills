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

from helpers import AFTER_ID, AFTER_TRUST, BEFORE_ID, BEFORE_TRUST, EXAMPLES
from iam_guard import server

EXPECTED_TOOLS = {
    "reset", "load_policy", "load_text", "stats", "statements_report", "actions_report",
    "wildcards_report", "resources_report", "principals_report", "conditions_report",
    "trust_report", "size_report", "audit", "release_gate", "findings", "area_report",
    "audit_file", "explain_action", "check_actions", "expand_action", "plan_fixes",
    "write_fixed", "compare_audits", "diff_policies", "rule_catalog", "explain_rule", "overview",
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
    assert server.TOOL_COUNT == 27
    assert len(EXPECTED_TOOLS) == 27


def test_reports_need_policy_loaded():
    for tool in ("stats", "statements_report", "actions_report", "wildcards_report",
                 "resources_report", "principals_report", "conditions_report", "trust_report",
                 "size_report", "audit", "release_gate", "findings", "area_report",
                 "plan_fixes", "compare_audits"):
        assert _call(tool).startswith("오류:"), tool
    assert _call("write_fixed", {"out_path": "/tmp/never-d46.json"}).startswith("오류:")


def test_load_before_and_reports():
    out = _call("load_policy", {"path": BEFORE_ID})
    assert "열었습니다" in out and "0/100" in out and "판정 보류" in out
    st = json.loads(_call("stats"))
    assert st["statements"] == 10 and st["kind"] == "mixed"
    assert st["score"] == 0 and st["verdict"] == "hold"
    assert st["counts"]["block"] == 13
    assert "s3" in st["services"] or "iam" in st["services"]
    assert st["access_levels"].get("P", 0) > 0
    stmts = _call("statements_report", {"limit": 3})
    assert "#1" in stmts and "나머지 7문장" in stmts
    acts = _call("actions_report", {"limit": 5})
    assert "s3:GetObjct" in acts and "모르는" in acts
    wild = _call("wildcards_report")
    assert "iam:*" in wild and "권한 관리" in wild and "와일드카드" in wild
    res = _call("resources_report", {"limit": 4})
    assert "arn:aws:s3:::example-app-bucket" in res and "리소스" in res
    princi = _call("principals_report")
    assert "Principal" in princi
    cond = _call("conditions_report")
    assert "aws:SecureTransprot" in cond or "StringLike" in cond
    sized = _call("size_report")
    assert "6,144" in sized and "현재" in sized
    sized_ctx = _call("size_report", {"context": "user-inline"})
    assert "2,048" in sized_ctx
    assert _call("size_report", {"context": "nope"}).startswith("오류:")


def test_audit_gate_findings():
    _call("load_policy", {"path": BEFORE_ID})
    audited = _call("audit", {"limit": 5, "grouped": True})
    assert "0/100" in audited and "×" in audited and "나머지 규칙" in audited
    gate = _call("release_gate")
    assert gate.startswith("GATE: 보류 (FAIL)") and "점수 0/100" in gate
    found = _call("findings", {"area": "cond", "severity": "block", "limit": 2})
    assert "cond-operator-unknown" in found or "cond-bool-invalid" in found
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")
    areas = _call("area_report")
    assert "위험 조합" in areas and "리소스" in areas
    single = _call("audit_file", {"path": AFTER_ID})
    assert "100/100" in single and "판정 통과" in single
    assert _call("audit_file", {"path": "/etc/passwd"}).startswith("오류:")


def test_load_text_and_clean_trust():
    clean = ('{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:GetObject",'
             '"Resource":"arn:aws:s3:::b/app/*"}]}')
    out = _call("load_text", {"text": clean, "name": "inline.json"})
    assert "100/100" in out and "판정 통과" in out
    assert _call("release_gate").startswith("GATE: 통과 (PASS)")
    out2 = _call("load_policy", {"path": AFTER_TRUST, "context": "trust"})
    assert "100/100" in out2 and "신뢰 정책" in out2
    tr = _call("trust_report")
    assert "token.actions.githubusercontent.com" in tr and "aws:SourceAccount" in tr
    assert _call("load_policy", {"path": BEFORE_TRUST, "context": "trust"}).count("0/100") >= 1
    gate = _call("release_gate")
    assert gate.startswith("GATE: 보류 (FAIL)")


def test_explain_check_expand():
    out = _call("explain_action", {"value": "s3:GetObject"})
    assert "s3:GetObject" in out and "읽기" in out
    typo = _call("explain_action", {"value": "s3:GetObjct"})
    assert "혹시" in typo and "s3:GetObject" in typo
    multi = _call("check_actions", {"values": "s3:GetObject, iam:AttachRolePolicy, nope:X"})
    assert "액션 3개" in multi and "권한 관리" in multi and "모른다" in multi
    assert _call("check_actions", {"values": "  "}).startswith("오류:")
    exp = _call("expand_action", {"pattern": "iam:*"})
    assert "개 액션" in exp and "권한 관리" in exp
    star = _call("explain_action", {"value": "*"})
    assert "전체 액션" in star


def test_plan_write_compare_flow(tmp_path):
    _call("load_policy", {"path": BEFORE_ID})
    plan = _call("plan_fixes")
    assert "자동 수정 9건" in plan and "stmt-effect-case" in plan
    out_path = tmp_path / "fixed.json"
    text = _call("write_fixed", {"out_path": str(out_path)})
    assert "새 파일에 썼습니다" in text and "자동 적용 9건" in text
    assert "해결 7종(지적 9건)" in text and out_path.is_file()
    assert _call("write_fixed", {"out_path": str(out_path)}).startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "막음 13 → 13" in cmp_text and "해결 7종" in cmp_text
    # 불러온 정책이 고친 파일로 바뀌었다
    assert json.loads(_call("stats"))["statements"] == 10
    clean = _call("plan_fixes")
    assert "고칠 것이 없습니다" in clean or "자동 수정" in clean


def test_diff_policies_and_rules():
    diff = _call("diff_policies", {"base": BEFORE_ID, "current": AFTER_ID})
    assert "추가" in diff and "삭제" in diff and "Version 2008-10-17 → 2012-10-17" in diff
    cat = _call("rule_catalog", {"area": "trust"})
    assert "trust-federated-no-condition" in cat and "risk-admin-star" not in cat
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    assert "영역: res" in _call("explain_rule", {"rule": "res-arn-s3-shaped"})
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류:")
    ov = _call("overview")
    assert "iam-guard" in ov and "하지 않는 것" in ov


def test_confined_dir(tmp_path, monkeypatch):
    src = tmp_path / "policies"
    src.mkdir()
    shutil.copy(BEFORE_ID, src / "policy.json")
    monkeypatch.setenv("IAM_GUARD_DIR", str(tmp_path))
    out = _call("load_policy", {"path": "policies/policy.json"})
    assert "0/100" in out
    assert _call("load_policy", {"path": "/etc/passwd"}).startswith("오류:")
    assert _call("audit_file", {"path": "../outside.json"}).startswith("오류:")
    assert _call("write_fixed", {"out_path": "../escape.json"}).startswith("오류:")
    fixed = _call("write_fixed", {"out_path": "fixed-inside.json"})
    assert "새 파일에 썼습니다" in fixed and (tmp_path / "fixed-inside.json").is_file()
    monkeypatch.delenv("IAM_GUARD_DIR")


def test_stdio_subprocess_same_answers():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(EXAMPLES.parent)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "iam_guard.server"],
                                       cwd=str(EXAMPLES.parent), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_policy", {"path": AFTER_ID}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                gate = _text(await session.call_tool("release_gate", {}))
                explain = _text(await session.call_tool("explain_action", {"value": "iam:*"}))
                return init.server_info.name, tools, loaded, audited, gate, explain

    name, tools, loaded, audited, gate, explain = asyncio.run(scenario())
    assert name == "iam-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
    assert gate.startswith("GATE: 통과 (PASS)")
    assert "개 액션" in explain
