"""예제 — before→after 0→100, 서머타임·떠 있음·취소/덮어쓰기."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ics_guard import audit_file
from ics_guard.fix import compare_audits
from ics_guard.occurrences import expand_calendar, zone_matrix

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_before_example():
    a = audit_file(EXAMPLES / "before/invite-bad.ics")
    assert a.score == 0 and a.verdict == "hold"
    assert a.counts() == {"block": 3, "warn": 4, "info": 2}


def test_after_example():
    a = audit_file(EXAMPLES / "after/invite-good.ics")
    assert a.score == 100 and a.verdict == "pass" and a.findings == []


def test_before_after_gap_closed():
    before = audit_file(EXAMPLES / "before/invite-bad.ics")
    after = audit_file(EXAMPLES / "after/invite-good.ics")
    result = compare_audits(before, after)
    assert result["preserved"] is True
    assert len(result["resolved"]) == 9 and result["kept"] == [] and result["added"] == []
    # 의미: 같은 시각(06:00Z = 15:00 KST) 의 매주 월요일 6회
    exp = expand_calendar(after.parsed, after.resolver, utc(2026, 12, 1), utc(2027, 1, 31))
    assert len(exp.active) == 6
    assert exp.active[0].utc_iso == "2026-12-14T06:00:00Z"
    assert exp.active[0].local_iso.endswith("+0000")  # UTC 로 정규화됨
    assert all(o.local_iso.endswith("+0000") for o in exp.active if o.utc_iso)


def test_dst_series_example():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    assert a.score == 100 and a.verdict == "pass"
    assert [f.id for f in a.findings] == ["dst-shift-in-series"]
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 3, 1), utc(2026, 3, 25))
    assert exp.active[0].utc_iso == "2026-03-02T14:00:00Z"
    assert exp.active[1].utc_iso == "2026-03-09T13:00:00Z"
    assert exp.active[1].local_iso == "2026-03-09T09:00:00-0400"
    rows = {r["zone"]: r for r in zone_matrix(a.parsed, a.resolver)}
    assert rows["Asia/Seoul"]["local"].startswith("2026-02-16T23:00:00+0900")


def test_floating_example():
    a = audit_file(EXAMPLES / "cases/floating.ics")
    assert a.score == 84 and a.verdict == "warn"
    assert {f.id for f in a.findings} == {"floating-time", "floating-recurring"}
    rows = zone_matrix(a.parsed, a.resolver, zones=["Asia/Seoul", "America/New_York"])
    assert all("벽시계" in r["note"] for r in rows)


def test_cancelled_override_example():
    a = audit_file(EXAMPLES / "cases/cancelled-override.ics")
    assert a.score == 100 and a.verdict == "pass"
    assert [f.id for f in a.findings] == ["recurrence-id-cancelled"]
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 11, 1), utc(2026, 12, 15))
    assert len(exp.active) == 5 and len(exp.cancelled) == 1
    assert exp.cancelled[0].local_iso.startswith("2026-12-01")
    moved = [o for o in exp.active if o.override][0]
    assert moved.utc_iso == "2026-11-24T03:00:00Z"
