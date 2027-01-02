"""MCP server — in-memory 와 stdio 서브프로세스가 같은 답을 준다."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from helpers import AFTER_ACL, AFTER_CONF, AFTER_DIR, BEFORE_ACL, BEFORE_CONF, BEFORE_DIR, ROOT
from redis_guard import server

EXPECTED_TOOLS = {
    "reset", "load_config", "load_text", "stats", "bind_report", "effective_config_report",
    "directives_report", "users_report", "acl_explain", "acl_check", "acl_list", "command_info",
    "command_search", "categories_report", "audit", "release_gate", "findings", "area_report",
    "audit_file", "plan_fixes", "write_fixed", "compare_audits", "compare_bundles", "rule_catalog",
    "explain_rule", "overview",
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
    assert server.TOOL_COUNT == 26 and len(EXPECTED_TOOLS) == 26


def test_reports_need_loaded_config():
    for tool in ("stats", "bind_report", "effective_config_report", "directives_report", "users_report",
                 "acl_explain", "acl_check", "acl_list", "audit", "release_gate", "findings", "area_report",
                 "plan_fixes", "compare_audits"):
        args = {"username": "x", "command": "GET"} if tool in ("acl_explain", "acl_check") else None
        assert _call(tool, args).startswith("오류:"), tool
    assert _call("write_fixed", {"out_dir": "/tmp/never-d47"}).startswith("오류:")


def test_load_after_and_reports():
    out = _call("load_config", {"path": str(AFTER_DIR)})
    assert "열었습니다" in out and "100/100" in out and "판정 통과" in out
    st = json.loads(_call("stats"))
    assert st["score"] == 100 and st["verdict"] == "pass" and st["users_enabled"] == 3
    assert st["commands_known"] == 394 and st["params_known"] == 203
    bind = json.loads(_call("bind_report"))
    assert bind["explicit"] is True and bind["loopback_only"] is True and bind["raw"] == "127.0.0.1"
    eff = _call("effective_config_report", {"filter": "protected"})
    assert "protected-mode = yes" in eff
    direc = _call("directives_report", {"limit": 3})
    assert "지시어 43개" in direc and "나머지 40개" in direc and "Strong" not in direc
    users = _call("users_report")
    assert "사용자 4명" in users and "user app" not in users and "비밀번호 해시 1개" in users
    exp = _call("acl_explain", {"username": "worker", "limit": 6})
    assert "사용자 worker" in exp and "채널: &jobs:queue:*" in exp and "위험 0 · 관리 0" in exp
    assert _call("acl_explain", {"username": "ghost"}).startswith("오류:")
    chk = _call("acl_check", {"username": "app", "command": "GET", "keys": "app:1"})
    assert "허용" in chk and "층: root" in chk and "+@read" in chk
    chk = _call("acl_check", {"username": "app", "command": "GET", "keys": "read:1"})
    assert "거부" in chk and "read:1" in chk
    lst = _call("acl_list")
    assert lst.startswith("user default off") and "user app on #" in lst
    assert "GATE: 통과 (PASS)" in _call("release_gate")
    assert "걸린 규칙이 없습니다" in _call("audit")
    cmds = json.loads(_call("command_info", {"command": "config|get"}))
    assert cmds["known"] is True and "admin" in cmds["categories"] and cmds["dangerous"] is True
    unknown = json.loads(_call("command_info", {"command": "gett"}))
    assert unknown["known"] is False and isinstance(unknown["near"], list)
    found = _call("command_search", {"text": "scan", "limit": 5})
    assert "scan" in found
    assert _call("command_search", {"category": "nope"}).startswith("오류:")
    cats = _call("categories_report")
    assert "@dangerous" in cats and "@admin" in cats and len(cats.splitlines()) == 21


def test_load_before_findings_and_gate():
    out = _call("load_config", {"path": str(BEFORE_DIR)})
    assert "0/100" in out and "판정 보류" in out and "사용자 24명" in out
    assert _call("release_gate").startswith("GATE: 보류 (FAIL)")
    grouped = _call("audit", {"limit": 4, "grouped": True})
    assert "×" in grouped and "나머지 규칙" in grouped
    block = _call("findings", {"severity": "block", "limit": 3})
    assert "file-aclfile-and-user" in block and "나머지 14건" in block
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")
    areas = _call("area_report")
    assert "사용자·권한 (acluser) — 64건" in areas and "TLS (tls) — 0건" in areas
    single = _call("audit_file", {"path": str(AFTER_DIR)})
    assert "100/100" in single and "판정 통과" in single
    missing = _call("audit_file", {"path": "/no/such/file.conf"})
    assert "file-unreadable" in missing and "보류" in missing


def test_load_text_acl_and_audit_file_with_acl():
    conf = "bind 127.0.0.1\nport 6379\naclfile users.acl\n"
    acl = "user default off\nuser app on #" + "a" * 64 + " resetchannels -@all +get ~app:*\n"
    out = _call("load_text", {"text": conf, "acl_text": acl})
    assert "판정 통과" in out or "주의" in out
    chk = _call("acl_check", {"username": "app", "command": "GET", "keys": "app:1"})
    assert "허용" in chk
    # 정리 안 된 텍스트는 보류
    bad = _call("load_text", {"text": "bind 0.0.0.0\nport 6379\n"})
    assert "보류" in bad
    one = _call("audit_file", {"path": str(BEFORE_CONF), "acl_path": str(BEFORE_ACL)})
    assert "0/100" in one and "file-aclfile-and-user" in one


def test_fix_flow_and_compare(tmp_path):
    _call("load_config", {"path": str(BEFORE_DIR)})
    plan = _call("plan_fixes")
    assert "자동 수정 17건" in plan and "protected-mode no → protected-mode yes" in plan
    out_dir = tmp_path / "fixed"
    written = _call("write_fixed", {"out_dir": str(out_dir)})
    assert "새 파일에 썼습니다" in written and "자동 적용 17건" in written
    assert (out_dir / "redis.conf").is_file() and (out_dir / "users.acl").is_file()
    assert _call("write_fixed", {"out_dir": str(out_dir)}).startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "막음 17 → 16" in cmp_text and "해결 17종" in cmp_text
    # 불러온 설정이 고친 파일로 바뀌었다
    assert json.loads(_call("stats"))["users"] == 24
    assert "고칠 것이 없습니다" in _call("plan_fixes") or "자동 수정" in _call("plan_fixes")


def test_compare_bundles_and_rules():
    out = _call("compare_bundles", {"before_path": str(BEFORE_DIR), "after_path": str(AFTER_DIR)})
    assert "유효 설정 변화" in out and "protected-mode" in out and "before 0/100 보류" in out
    assert "after 100/100 통과" in out
    cat = _call("rule_catalog", {"area": "repl"})
    assert "repl-replicaof-no-masterauth" in cat and "net-bind-wildcard" not in cat
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    ex = _call("explain_rule", {"rule_id": "acl-hash-invalid"})
    assert "[acl-hash-invalid]" in ex and "막음" in ex
    assert _call("explain_rule", {"rule_id": "nope"}).startswith("오류:")
    ov = _call("overview")
    assert "redis-guard" in ov and "판정하지 않는 것" in ov and "툴 26개" in ov


def test_confined_dir(tmp_path, monkeypatch):
    src = tmp_path / "cfgs"
    src.mkdir()
    shutil.copy(AFTER_CONF, src / "redis.conf")
    shutil.copy(AFTER_ACL, src / "users.acl")
    monkeypatch.setenv("REDIS_GUARD_DIR", str(tmp_path))
    out = _call("load_config", {"path": "cfgs"})
    assert "100/100" in out
    assert _call("load_config", {"path": "/etc/passwd"}).startswith("오류:")
    assert _call("audit_file", {"path": "../outside.conf"}).startswith("오류:")
    assert _call("write_fixed", {"out_dir": "../escape"}).startswith("오류:")
    monkeypatch.delenv("REDIS_GUARD_DIR")


def test_tool_allowlist_runs_before_import_abort(tmp_path):
    """REDIS_GUARD_ALLOWED_TOOLS — 모르는 이름·빈 값은 시작을 멈춘다 (mcp-redis 와 같은 태도)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env["REDIS_GUARD_ALLOWED_TOOLS"] = "get,nope"
    bad = subprocess.run([sys.executable, "-c", "import redis_guard.server"], cwd=str(ROOT), env=env,
                         capture_output=True, text=True, timeout=60)
    assert bad.returncode != 0 and "모르는 툴 이름" in (bad.stdout + bad.stderr)
    env["REDIS_GUARD_ALLOWED_TOOLS"] = " , "
    empty = subprocess.run([sys.executable, "-c", "import redis_guard.server"], cwd=str(ROOT), env=env,
                           capture_output=True, text=True, timeout=60)
    assert empty.returncode != 0 and "이름이 하나도 없습니다" in (empty.stdout + empty.stderr)
    env["REDIS_GUARD_ALLOWED_TOOLS"] = "audit,release_gate"
    code = ("import asyncio\nfrom mcp.client.client import Client\nfrom redis_guard import server\n"
            "async def m():\n    async with Client(server.mcp) as c:\n"
            "        print(sorted(t.name for t in (await c.list_tools()).tools))\n"
            "asyncio.run(m())\n")
    ok = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
    assert ok.returncode == 0 and "['audit', 'release_gate']" in ok.stdout


def test_stdio_subprocess_same_answers():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "redis_guard.server"],
                                       cwd=str(ROOT), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_config", {"path": str(AFTER_DIR)}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                gate = _text(await session.call_tool("release_gate", {}))
                chk = _text(await session.call_tool("acl_check", {"username": "app", "command": "GET", "keys": "app:1"}))
                return init.server_info.name, tools, loaded, audited, gate, chk

    name, tools, loaded, audited, gate, chk = asyncio.run(scenario())
    assert name == "redis-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
    assert gate.startswith("GATE: 통과 (PASS)")
    assert "허용" in chk
