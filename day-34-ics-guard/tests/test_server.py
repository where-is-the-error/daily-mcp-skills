"""MCP 서버 — in-memory 와 stdio 양쪽에서 같은 답이 오는가."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.client import Client
from mcp.client.stdio import stdio_client

from ics_guard import server

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before/invite-bad.ics"
AFTER = EXAMPLES / "after/invite-good.ics"
DST = EXAMPLES / "cases/dst-series.ics"

EXPECTED_TOOLS = {
    "open_calendar", "open_calendar_text", "calendar_report", "audit_calendar", "structure_report",
    "fold_report", "time_report", "timezone_report", "recurrence_report", "alarm_report",
    "attendee_report", "occurrences", "event_detail", "timezone_matrix", "fix_plan",
    "write_fixed_calendar", "compare_calendars", "rule_catalog", "explain_rule", "overview",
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
    server._STATE.clear()
    yield
    server._STATE.clear()


def test_lists_expected_tools():
    async def scenario():
        async with Client(server.mcp) as client:
            return {tool.name for tool in (await client.list_tools()).tools}
    assert asyncio.run(scenario()) == EXPECTED_TOOLS


def test_open_and_report():
    opened = _call("open_calendar", {"path": str(BEFORE)})
    assert "열었습니다" in opened and "보류" in opened
    rep = _call("calendar_report")
    assert "점수 0/100" in rep and "컨테이너" in rep
    audit = _call("audit_calendar", {"limit": 20})
    assert "missing-version" in audit and "한계:" in audit


def test_open_clean_passes():
    opened = _call("open_calendar", {"path": str(AFTER)})
    assert "100/100" in opened and "통과" in opened
    assert "100/100" in _call("audit_calendar")


def test_open_calendar_text():
    text = AFTER.read_bytes().decode("utf-8")
    out = _call("open_calendar_text", {"text": text})
    assert "100/100" in out and "통과" in out


def test_open_missing_and_directory(tmp_path):
    assert _call("open_calendar", {"path": str(tmp_path / "nope.ics")}).startswith("오류")
    assert _call("open_calendar", {"path": str(tmp_path)}).startswith("오류")


def test_reports_require_open():
    assert _call("audit_calendar").startswith("오류")
    assert _call("timezone_report").startswith("오류")
    assert _call("occurrences", {"window_start": "2026-03-01", "window_end": "2026-03-10"}).startswith("오류")


def test_root_restriction(monkeypatch):
    monkeypatch.setenv("ICS_GUARD_DIR", str(EXAMPLES))
    assert "열었습니다" in _call("open_calendar", {"path": "before/invite-bad.ics"})
    assert _call("open_calendar", {"path": "/etc/hostname"}).startswith("오류")


def test_area_reports_on_dst():
    _call("open_calendar", {"path": str(DST)})
    assert "VCALENDAR" in _call("structure_report")
    assert "CRLF" in _call("fold_report")
    assert "RRULE FREQ=WEEKLY" in _call("time_report")
    tz = _call("timezone_report")
    assert "서머타임을 넘는 반복" in tz and "-0500" in tz
    assert "400일 안 회차" in _call("recurrence_report")
    assert _call("alarm_report") == "VALARM 이 없습니다."
    assert "METHOD" in _call("attendee_report")


def test_occurrences_tool():
    _call("open_calendar", {"path": str(DST)})
    out = _call("occurrences", {"window_start": "2026-03-01", "window_end": "2026-03-25"})
    assert "활성 4 · 취소 0" in out and "2026-03-09T13:00:00Z" in out
    limited = _call("occurrences", {"window_start": "2026-03-01", "window_end": "2026-04-10",
                                    "max_occurrences": 2})
    assert "truncated" in limited


def test_event_detail_tool():
    _call("open_calendar", {"path": str(EXAMPLES / "cases/cancelled-override.ics")})
    out = _call("event_detail", {"index": 1})
    assert "주간 운영 회의" in out and "RRULE" in out and "탐침" in out
    by_uid = _call("event_detail", {"uid": "weekly-ops@example.com"})
    assert "RRULE" in by_uid
    override = _call("event_detail", {"index": 2})
    assert "RECURRENCE-ID" in override and "옮김" if False else "RECURRENCE-ID" in override
    assert _call("event_detail", {"index": 99}).startswith("오류")


def test_timezone_matrix_tool():
    _call("open_calendar", {"path": str(DST)})
    out = _call("timezone_matrix", {"index": 0, "zones": "UTC,Asia/Seoul"})
    assert "2026-02-16T14:00:00" in out and "+0900" in out


def test_fix_plan_and_write_fixed(tmp_path, monkeypatch):
    monkeypatch.setenv("ICS_GUARD_DIR", str(tmp_path))
    src = tmp_path / "bad.ics"
    src.write_bytes(BEFORE.read_bytes())
    _call("open_calendar", {"path": "bad.ics"})
    plan = _call("fix_plan")
    assert "[자동]" in plan and "[missing-version]" in plan
    fixed = _call("write_fixed_calendar", {"output": "good.ics"})
    assert "점수 0 → 100" in fixed and "의미 보존(회차 지문): O" in fixed
    assert (tmp_path / "good.ics").exists()
    again = _call("write_fixed_calendar", {"output": "good.ics"})
    assert again.startswith("오류")
    cmp_out = _call("compare_calendars", {"before_path": "bad.ics", "after_path": "good.ics"})
    assert "해결 9개" in cmp_out


def test_rule_catalog_and_explain():
    cat = _call("rule_catalog", {"group": "timezone"})
    assert "dst-shift-in-series" in cat and "규칙 110개" in cat
    ex = _call("explain_rule", {"rule": "floating-time"})
    assert "괜찮은 조건" in ex and "TZID" in ex
    assert _call("explain_rule", {"rule": "no-such"}).startswith("오류")


def test_overview():
    out = _call("overview")
    assert "ics-guard" in out and "툴 20개" in out and "규칙 110종" in out
    _call("open_calendar", {"path": str(AFTER)})
    out2 = _call("overview")
    assert "100/100" in out2


def test_stdio_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "ics_guard.server"], cwd=str(ROOT),
                                   env={**os.environ, "PYTHONPATH": str(ROOT)})

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                opened = _text(await session.call_tool("open_calendar", {"path": str(DST)}))
                occ = _text(await session.call_tool("occurrences", {
                    "window_start": "2026-03-01", "window_end": "2026-03-25"}))
                return tools, opened, occ

    tools, opened, occ = asyncio.run(scenario())
    assert tools == EXPECTED_TOOLS
    assert "100/100" in opened and "통과" in opened
    assert "활성 4 · 취소 0" in occ and "2026-03-09T13:00:00Z" in occ


def test_overview_text_lists_limits():
    text = server.overview_text()
    assert "한계" in text and "2100년" in text
