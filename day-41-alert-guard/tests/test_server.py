"""MCP 서버 — in-memory 와 stdio 서브프로세스 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

import testkit as T
from alert_guard import server

BEFORE = str(T.EXAMPLES / "before")
AFTER = str(T.EXAMPLES / "after")

EXPECTED_TOOLS = {
    "reset", "load_bundle", "load_rules", "load_alertmanager", "load_alerts", "load_silences", "set_policy",
    "list_rules", "expr_report", "rule_report", "audit", "findings", "route_tree", "route_simulate",
    "simulate", "inhibit_report", "silence_report", "harden_plan", "write_fixed", "compare_audits",
    "verification_plan", "rule_catalog", "explain_rule", "overview",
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


def test_reports_need_something_loaded():
    for tool in ("list_rules", "rule_report", "audit", "findings", "harden_plan", "compare_audits",
                 "verification_plan"):
        args = {"name": "GoodAlert"} if tool == "rule_report" else {}
        assert _call(tool, args).startswith("오류:"), tool


def test_load_bundle_before_and_audit():
    out = _call("load_bundle", {"path": BEFORE})
    assert "열었습니다" in out and "0/100" in out and "보류" in out
    audit = _call("audit", {"limit": 30})
    assert "expr-empty-selector" in audit and "한계:" in audit
    grouped = _call("audit", {"limit": 2, "grouped": True})
    assert "── 막음" in grouped
    found = _call("findings", {"area": "expr", "severity": "block"})
    assert "expr-empty-selector" in found and "am-root-route-matchers" not in found
    assert "걸린 규칙이 없습니다" in _call("findings", {"area": "am_route", "severity": "hold"})
    assert _call("findings", {"area": "nope"}).startswith("오류:")
    assert _call("findings", {"severity": "nope"}).startswith("오류:")


def test_load_bundle_after_tools():
    _call("load_bundle", {"path": AFTER})
    rules = _call("list_rules")
    assert "HighLatency" in rules and "job:http_errors:ratio5m" in rules
    assert "alert" in _call("list_rules", {"kind": "alert"})
    expr = _call("expr_report", {"expr": "sum(rate(http_requests_total[5m])) by (job) > 0.05", "scrape_interval": "15s"})
    assert "파싱 성공" in expr and "20.0배" in expr
    bad = _call("expr_report", {"expr": "sum(rate(x_total[5m])"})
    assert "파싱 실패" in bad and "unclosed_paren" in bad
    rule = _call("rule_report", {"name": "HighErrorRate"})
    assert "for=5m" in rule and "severity=warning" in rule
    assert "오류" in _call("rule_report", {"name": "NoSuchRule"})
    tree = _call("route_tree")
    assert "[api-team]" in tree and "inhibit" not in tree.lower() or "억제 규칙" in tree
    sim = _call("simulate")
    assert "HighLatency [firing] → api-team" in sim and "억제 ← #0" in sim
    assert "route `api-team`" in _call("route_simulate", {"labels": "alertname=HighLatency,severity=critical,team=api,job=api"})
    assert "억제" in _call("inhibit_report")
    assert "s-maint-1" in _call("silence_report")
    assert "자동 수정 가능" in _call("harden_plan")
    assert "promtool" in _call("verification_plan")
    assert "expr-" in _call("rule_catalog", {"area": "expr"})
    assert "막음" in _call("explain_rule", {"rule": "expr-empty-selector"})
    assert "하지 않는 것" in _call("overview")
    assert _call("rule_catalog", {"area": "nope"}).startswith("오류:")
    assert _call("explain_rule", {"rule": "nope"}).startswith("오류:")


def test_loaders_and_policy():
    out = _call("load_rules", {"text": T.alert_text(), "name": "r.yml"})
    assert "규칙 1" in out
    assert "Alertmanager" in _call("load_alertmanager", {"text": T.am_text()})
    assert "알림 1개" in _call("load_alerts", {"text": T.alerts_text(T.alert_item(severity="warning"))})
    assert "침묵 1개" in _call("load_silences", {"text": T.silences_text(T.silence_item())})
    pol = _call("set_policy", {"scrape_interval": "30s", "evaluation_interval": "1m",
                               "required_labels": "team", "severity_min_for": "warning=1m"})
    assert "30s" in pol and "team" in pol
    assert "기준" in _call("set_policy", {"now": "2026-12-26T00:00:00Z"})
    assert _call("set_policy", {"severity_min_for": "badformat"}).startswith("오류:")


def test_route_simulate_needs_am():
    _call("load_rules", {"text": T.alert_text()})
    assert _call("route_simulate", {"labels": "alertname=X"}).startswith("오류:")
    assert _call("route_tree").startswith("오류:")
    assert _call("simulate") == "알림 목록이 없다 — load_alerts 로 넣으세요"
    assert _call("inhibit_report") == "Alertmanager 설정이 없다"


def test_route_simulate_bad_labels():
    _call("load_bundle", {"path": AFTER})
    assert _call("route_simulate", {"labels": "bad"}).startswith("오류:")
    assert _call("route_simulate", {}).startswith("오류:")


def test_write_fixed_flow(tmp_path):
    _call("load_bundle", {"path": BEFORE})
    out = tmp_path / "rules-fixed.yml"
    text = _call("write_fixed", {"target": "rules.yml", "out": str(out)})
    assert "새 파일" in text and "자동 수정 4개" in text and "해결" in text
    assert out.exists()
    again = _call("write_fixed", {"target": "rules.yml", "out": str(out)})
    assert again.startswith("오류:")
    refused = _call("write_fixed", {"target": "rules.yml", "out": str(tmp_path / "x.json")})
    assert refused.startswith("오류:")
    cmp_text = _call("compare_audits")
    assert "전:" in cmp_text and "해결" in cmp_text
    am_out = tmp_path / "am-fixed.yml"
    am_text = _call("write_fixed", {"target": "alertmanager", "out": str(am_out)})
    assert "자동 수정 2개" in am_text and am_out.exists()


def test_load_bundle_confined_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ALERT_GUARD_DIR", str(T.EXAMPLES / "after"))
    out = _call("load_bundle", {"path": "."})
    assert "100/100" in out
    assert _call("load_bundle", {"path": "/etc"}).startswith("오류:")
    monkeypatch.delenv("ALERT_GUARD_DIR")


def test_stdio_subprocess_same_answers():
    import os
    env = dict(os.environ)
    env["PYTHONPATH"] = str(T.ROOT)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-m", "alert_guard.server"],
                                       cwd=str(T.ROOT), env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                loaded = _text(await session.call_tool("load_bundle", {"path": AFTER}))
                audited = _text(await session.call_tool("audit", {"limit": 10}))
                return init.server_info.name, tools, loaded, audited

    name, tools, loaded, audited = asyncio.run(scenario())
    assert name == "alert-guard"
    assert tools == EXPECTED_TOOLS
    assert "100/100" in loaded and "판정 통과" in audited
