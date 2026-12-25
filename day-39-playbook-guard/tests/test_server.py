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

from playbook_guard import server

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before"
AFTER = EXAMPLES / "after"

EXPECTED_TOOLS = {
    "reset", "load_project", "load_playbook_text", "load_file_text", "project_report", "list_plays",
    "list_tasks", "get_task", "yaml_report", "play_report", "become_report", "module_report",
    "secret_report", "idempotency_report", "handler_report", "dependency_report", "config_report",
    "sensitivity_report", "verification_plan", "audit", "findings", "harden_plan",
    "write_hardened_playbook", "compare_audits", "find_in_project", "rule_catalog",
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
    assert server.TOOL_COUNT == 28


def test_reports_need_something_loaded():
    for tool in ("project_report", "list_plays", "audit", "findings", "harden_plan",
                 "compare_audits", "verification_plan", "get_task"):
        args = {"selector": "1"} if tool == "get_task" else ({} if tool != "find_in_project" else {"query": "x"})
        assert _call(tool, args).startswith("오류:"), tool


def test_load_before_and_audit_in_memory():
    out = _call("load_project", {"path": str(BEFORE)})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    audit = _call("audit", {"limit": 40})
    assert "play-remote-user-root" in audit and "한계:" in audit
    grouped = _call("audit", {"limit": 2, "grouped": True})
    assert "── 막음" in grouped
    found = _call("findings", {"area": "yaml11", "severity": "block"})
    assert "yaml11-mode-bare-int" in found and "play-remote-user-root" not in found
    assert "걸린 규칙이 없습니다" in _call("findings", {"area": "handler", "severity": "hold"})
    assert "오류" in _call("findings", {"area": "nope"})
    assert "오류" in _call("findings", {"severity": "nope"})


def test_all_report_tools_after_load():
    _call("load_project", {"path": str(BEFORE)})
    project = _call("project_report")
    assert "플레이북" in project and "webapp" in project
    plays = _call("list_plays")
    assert "deploy webapp" in plays and "hosts: all" in plays
    tasks = _call("list_tasks", {"limit": 40})
    assert "#1" in tasks and "[role:webapp]" in tasks
    first = _call("get_task", {"selector": "1"})
    assert "유효값" in first and "become: True" in first
    by_name = _call("get_task", {"selector": "install packages"})
    assert "ansible.builtin.apt" in by_name or "apt" in by_name
    assert "오류" in _call("get_task", {"selector": "no-such-task"})
    assert "yaml11-mode-bare-int" in _call("yaml_report")
    assert "play-hosts-all" in _call("play_report")
    assert "become_user" in _call("become_report") and "become-play-level" in _call("become_report")
    mod = _call("module_report")
    assert "ansible.builtin" not in mod or "apt" in mod
    sec = _call("secret_report")
    assert "secret-var-plaintext" in sec and "S3cr3t-Pa55!" not in sec
    assert "idem-command-no-creates" in _call("idempotency_report")
    assert "restart webapp" in _call("handler_report") and "handler-unused" in _call("handler_report")
    dep = _call("dependency_report")
    assert "dep-req-unpinned" in dep and "dep-role-meta-no-platforms" in dep
    cfg = _call("config_report")
    assert "host_key_checking = False" in cfg and "inv-root-user" in cfg
    sens = _call("sensitivity_report")
    assert "방화벽" in sens and "SSH 설정" in sens
    ver = _call("verification_plan")
    assert "ansible-playbook --syntax-check" in ver and "이 도구는 실행하지 않음" in ver
    plan = _call("harden_plan")
    assert "고치기 계획" in plan and "자동" in plan and "사람이 정한다" in plan


def test_load_text_clean_project_is_pass():
    _call("load_playbook_text", {"text": "- name: p\n  hosts: web\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n",
                                 "name": "site.yml"})
    _call("load_file_text", {"text": "[web]\nw1 ansible_host=10.0.0.1 ansible_user=deploy\nw2 ansible_host=10.0.0.2 ansible_user=deploy\n",
                             "name": "inventory/hosts.ini"})
    _call("load_file_text", {"text": "[defaults]\ninventory = inventory/hosts.ini\nhost_key_checking = True\nremote_user = deploy\n",
                             "name": "ansible.cfg"})
    _call("load_file_text", {"text": "- name: p\n  hosts: web\n  serial: 1\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n",
                             "name": "site.yml"})
    out = _call("audit", {"limit": 30})
    assert "100/100" in out and "통과" in out
    assert "오류" in _call("load_file_text", {"text": "x: 1", "name": "a.yml", "kind": "bogus"})


def test_load_file_text_kinds_and_roles():
    _call("load_playbook_text", {"text": "- name: p\n  hosts: web\n  roles:\n    - webapp\n  tasks: []\n", "name": "site.yml"})
    _call("load_file_text", {"text": "- name: rt\n  ansible.builtin.debug:\n    msg: hi\n",
                             "name": "roles/webapp/tasks/main.yml"})
    assert "role:webapp" in _call("list_tasks")
    assert "webapp — tasks" in _call("project_report")


def test_audit_refresh_and_compare_audits():
    _call("load_project", {"path": str(BEFORE)})
    first = _call("audit", {"limit": 5})
    assert "0/100" in first
    second = _call("audit", {"limit": 5})
    assert "이전 기준선" not in second  # 두 번째 audit 는 기준선과 비교 가능
    compare = _call("compare_audits")
    assert "before 0/100" in compare and "after 0/100" in compare
    assert "해결 0개" in compare


def test_write_hardened_playbook_in_memory(tmp_path):
    _call("load_project", {"path": str(BEFORE)})
    out_path = tmp_path / "site-fixed.yml"
    written = _call("write_hardened_playbook", {"source": "site.yml", "out": str(out_path)})
    assert out_path.exists()
    assert "새 파일:" in written and "자동 수정" in written
    assert "before 0/100 보류 → after" in written
    assert "ansible.builtin.uri" in out_path.read_text()
    # 이미 있으면 오류
    again = _call("write_hardened_playbook", {"source": "site.yml", "out": str(out_path)})
    assert again.startswith("오류:")
    # 묶음 안에 없는 source
    assert _call("write_hardened_playbook", {"source": "nope.yml", "out": str(tmp_path / "x.yml")}).startswith("오류:")
    # compare_audits 가 방금 전/후를 들고 있다
    cmp_text = _call("compare_audits")
    assert "before 0/100" in cmp_text and "해결" in cmp_text


def test_find_in_project_and_rules_and_overview():
    _call("load_project", {"path": str(BEFORE)})
    hits = _call("find_in_project", {"query": "validate_certs"})
    assert "validation" not in hits and "validate_certs" in hits and ":" in hits
    assert "찾지 못했습니다" in _call("find_in_project", {"query": "zzz-not-here"})
    assert "오류" in _call("find_in_project", {"query": ""})
    cat = _call("rule_catalog")
    assert "합계 133종" in cat and "secret-var-plaintext" in cat
    only = _call("rule_catalog", {"area": "module"})
    assert "module-tls-verify-off" in only and "play-hosts-all" not in only
    assert "오류" in _call("rule_catalog", {"area": "nope"})
    ex = _call("explain_rule", {"rule": "yaml11-mode-bare-int"})
    assert "막음" in ex and "0644" in ex
    assert "오류" in _call("explain_rule", {"rule": "nope"})
    ov = _call("overview")
    assert "툴 28개" in ov and "무엇을 하지 않나" in ov and "0/100" in ov


def test_reset_clears():
    _call("load_project", {"path": str(BEFORE)})
    assert "초기화" in _call("reset")
    assert _call("audit").startswith("오류:")


def test_root_restriction(monkeypatch, tmp_path):
    jail = tmp_path / "jail"
    jail.mkdir()
    (jail / "site.yml").write_text(
        "- name: p\n  hosts: web\n  tasks:\n    - name: t\n      ansible.builtin.debug:\n        msg: hi\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "site.yml").write_text("- name: p\n  hosts: web\n  tasks: []\n")
    monkeypatch.setenv("PLAYBOOK_GUARD_DIR", str(jail))
    assert _call("load_project", {"path": str(outside)}).startswith("오류:")
    ok = _call("load_project", {"path": "jail"}) if False else _call("load_project", {"path": "."})
    assert "열었습니다" in ok
    assert _call("write_hardened_playbook", {"source": "site.yml", "out": str(tmp_path / "escape.yml")}).startswith("오류:")
    inside_out = _call("write_hardened_playbook", {"source": "site.yml", "out": "fixed.yml"})
    assert "새 파일:" in inside_out and (jail / "fixed.yml").exists()


def test_stdio_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "playbook_guard.server"],
                                   cwd=str(ROOT), env={**os.environ, "PYTHONPATH": str(ROOT)})

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("load_project", {"path": str(AFTER)}))
                audit = _text(await session.call_tool("audit", {"limit": 20}))
                plan = _text(await session.call_tool("verification_plan", {}))
                return tools, opened, audit, plan

    tools, opened, audit, plan = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "100/100" in opened and "통과" in opened
    assert "한계:" in audit and "참고" in audit
    assert "--syntax-check" in plan
