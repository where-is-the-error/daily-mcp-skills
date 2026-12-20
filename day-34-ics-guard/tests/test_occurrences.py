"""회차 펼치기 — RRULE·EXDATE·RDATE·덮어쓰기·취소·창 경계·서머타임."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from conftest import build, calendar, event_with, ics
from ics_guard.audit import audit_bytes, audit_file
from ics_guard.occurrences import expand_calendar, overlaps, zone_matrix

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def expand(lines, ws, we, max_occ=500):
    a = audit_bytes(build(lines))
    return a, expand_calendar(a.parsed, a.resolver, ws, we, max_occurrences=max_occ)


def test_example_cancelled_override():
    a = audit_file(EXAMPLES / "cases/cancelled-override.ics")
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 11, 1), utc(2026, 12, 15))
    assert [o.local_iso[:10] for o in exp.active] == [
        "2026-11-03", "2026-11-10", "2026-11-19", "2026-11-24", "2026-12-08"]
    assert len(exp.cancelled) == 1 and exp.cancelled[0].local_iso.startswith("2026-12-01")
    ov = [o for o in exp.active if o.override][0]
    assert ov.local_iso.startswith("2026-11-24T03:00") and ov.summary and "12시" in ov.summary
    assert all(o.utc_iso for o in exp.active)
    assert exp.truncated is False


def test_example_dst_series_utc_moves():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 3, 1), utc(2026, 3, 25))
    assert [o.utc_iso for o in exp.active] == [
        "2026-03-02T14:00:00Z", "2026-03-09T13:00:00Z", "2026-03-16T13:00:00Z", "2026-03-23T13:00:00Z"]
    assert [o.offset_seconds for o in exp.active] == [-18000, -14400, -14400, -14400]
    assert all(o.local_iso.startswith("2026-03-") and "T09:00:00" in o.local_iso for o in exp.active)


def test_example_floating_has_no_utc():
    a = audit_file(EXAMPLES / "cases/floating.ics")
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 12, 1), utc(2027, 1, 1))
    assert len(exp.active) == 3
    assert all(o.kind == "floating" and o.utc_iso is None for o in exp.active)
    assert exp.active[0].local_iso == "2026-12-15T09:00:00"


def test_all_day_end_is_exclusive():
    lines = calendar(event_with(dtstart="DTSTART;VALUE=DATE:20261214", dtend="DTEND;VALUE=DATE:20261216"))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    o = exp.active[0]
    assert o.kind == "all_day" and o.local_iso == "2026-12-14"
    assert o.end_local.strftime("%Y-%m-%d") == "2026-12-16"
    assert o.utc_iso is None


def test_all_day_without_dtend_is_one_day():
    lines = calendar(event_with(dtstart="DTSTART;VALUE=DATE:20261214", dtend=None))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    o = exp.active[0]
    assert (o.end_local - o.start_local).days == 1


def test_window_half_open():
    # 매일 06:00Z. 창 [12-15 06:00Z, 12-17 06:00Z) → 12-15, 12-16 두 회차
    lines = calendar(event_with(summary=["RRULE:FREQ=DAILY;COUNT=10", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 12, 15, 6), utc(2026, 12, 17, 6))
    assert [o.utc_iso[:10] for o in exp.active] == ["2026-12-15", "2026-12-16"]


def test_zero_length_event_at_window_start_included():
    lines = calendar(event_with(dtend="DTEND:20261214T060000Z"))
    _, exp = expand(lines, utc(2026, 12, 14, 6), utc(2026, 12, 15))
    assert len(exp.active) == 1


def test_event_ending_at_window_start_excluded():
    lines = calendar(event_with(dtend="DTEND:20261214T070000Z"))
    _, exp = expand(lines, utc(2026, 12, 14, 7), utc(2026, 12, 15))
    assert exp.active == []


def test_max_occurrences_truncates():
    lines = calendar(event_with(summary=["RRULE:FREQ=DAILY;COUNT=20", "SUMMARY:x"]))
    a = audit_bytes(build(lines))
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 12, 1), utc(2027, 3, 1), max_occurrences=5)
    assert len(exp.active) == 5 and exp.truncated is True


def test_window_invalid():
    a = audit_bytes(ics())
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 12, 2), utc(2026, 12, 1))
    assert exp.errors and exp.active == []


def test_exdate_removes_occurrence():
    lines = calendar(event_with(summary=[
        "RRULE:FREQ=DAILY;COUNT=4", "EXDATE:20261216T060000Z", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    assert [o.utc_iso[:10] for o in exp.active] == ["2026-12-14", "2026-12-15", "2026-12-17"]


def test_date_valued_exdate_excludes_local_date():
    lines = calendar(event_with(dtstart="DTSTART:20240609T030000Z", dtend="DTEND:20240609T040000Z", summary=[
        "RRULE:FREQ=DAILY;COUNT=4", "EXDATE;VALUE=DATE:20240611", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2024, 6, 1), utc(2024, 7, 1))
    assert [o.utc_iso[:10] for o in exp.active] == ["2024-06-09", "2024-06-10", "2024-06-12"]


def test_rdate_adds_occurrence():
    lines = calendar(event_with(summary=[
        "RRULE:FREQ=DAILY;COUNT=2", "RDATE:20261220T060000Z", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    assert [o.utc_iso[:10] for o in exp.active] == ["2026-12-14", "2026-12-15", "2026-12-20"]


def test_rdate_period_uses_start():
    lines = calendar(event_with(summary=[
        "RRULE:FREQ=DAILY;COUNT=2", "RDATE;VALUE=PERIOD:20261220T060000Z/20261220T090000Z", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    assert "2026-12-20" in [o.utc_iso[:10] for o in exp.active]


def test_override_moves_occurrence():
    lines = calendar(event_with(summary=["RRULE:FREQ=DAILY;COUNT=3", "SUMMARY:원래"]) + [
        "BEGIN:VEVENT", "UID:evt-1@example.com", "DTSTAMP:20261201T000000Z",
        "RECURRENCE-ID:20261215T060000Z", "DTSTART:20261215T100000Z", "DTEND:20261215T110000Z",
        "SUMMARY:옮김", "END:VEVENT"])
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    starts = [(o.utc_iso, o.override) for o in exp.active]
    assert ("2026-12-15T10:00:00Z", True) in starts
    assert "2026-12-15T06:00:00Z" not in [s for s, _ in starts]
    assert len(starts) == 3


def test_override_cancelled_moves_to_cancelled():
    lines = calendar(event_with(summary=["RRULE:FREQ=DAILY;COUNT=3", "SUMMARY:원래"]) + [
        "BEGIN:VEVENT", "UID:evt-1@example.com", "DTSTAMP:20261201T000000Z",
        "RECURRENCE-ID:20261215T060000Z", "DTSTART:20261215T060000Z", "DTEND:20261215T070000Z",
        "STATUS:CANCELLED", "SUMMARY:원래", "END:VEVENT"])
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    assert len(exp.active) == 2 and len(exp.cancelled) == 1
    assert exp.cancelled[0].override and exp.cancelled[0].cancelled


def test_master_cancelled_cancels_all():
    lines = calendar(event_with(summary=["RRULE:FREQ=DAILY;COUNT=3", "STATUS:CANCELLED", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    assert exp.active == [] and len(exp.cancelled) == 3


def test_orphan_override_still_listed():
    lines = calendar(event_with(uid="UID:orphan@example.com", summary=[
        "RECURRENCE-ID:20261214T060000Z", "SUMMARY:혼자"]))
    _, exp = expand(lines, utc(2026, 12, 1), utc(2027, 1, 1))
    assert len(exp.active) == 1 and exp.active[0].override


def test_duration_nominal_day_across_dst_is_23_hours():
    # 뉴욕 3/7 09:00 → P1D → 3/8 09:00 EDT — 실제 경과 23시간
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260307T090000", dtend=None,
        summary=["DURATION:P1D", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 3, 1), utc(2026, 3, 20))
    o = exp.active[0]
    assert (o.end_utc - o.start_utc).total_seconds() == 23 * 3600
    assert o.local_iso.endswith("-0500")


def test_clock_duration_exact_across_dst():
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260307T090000", dtend="DTEND;TZID=America/New_York:20260307T100000",
        summary=["RRULE:FREQ=DAILY;COUNT=3", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 3, 1), utc(2026, 3, 20))
    for o in exp.active:
        assert (o.end_utc - o.start_utc).total_seconds() == 3600


def test_dtend_elapsed_preserved_when_series_crosses_dst():
    # DTSTART 3/7 09:00, DTEND 3/7 17:00 (8h) → 다음날 3/8 09:00 EDT 도 길이 8h
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260307T090000",
        dtend="DTEND;TZID=America/New_York:20260307T170000",
        summary=["RRULE:FREQ=DAILY;COUNT=3", "SUMMARY:x"]))
    _, exp = expand(lines, utc(2026, 3, 1), utc(2026, 3, 20))
    for o in exp.active:
        assert (o.end_utc - o.start_utc).total_seconds() == 8 * 3600


def test_gap_start_reports_state():
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260308T023000", dtend="DTEND;TZID=America/New_York:20260308T033000"))
    _, exp = expand(lines, utc(2026, 3, 1), utc(2026, 3, 20))
    assert exp.active[0].state == "gap"


def test_zone_matrix_for_dst_example():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    rows = zone_matrix(a.parsed, a.resolver, zones=["UTC", "Asia/Seoul", "America/New_York", "Europe/Berlin"])
    by = {r["zone"]: r for r in rows}
    assert by["UTC"]["local"].startswith("2026-02-16T14:00:00")
    assert by["Asia/Seoul"]["local"].startswith("2026-02-16T23:00:00+0900")
    assert by["America/New_York"]["local"].startswith("2026-02-16T09:00:00-0500")
    assert by["Europe/Berlin"]["local"].startswith("2026-02-16T15:00:00+0100")


def test_zone_matrix_floating_notes():
    a = audit_file(EXAMPLES / "cases/floating.ics")
    rows = zone_matrix(a.parsed, a.resolver, zones=["UTC", "Asia/Seoul"])
    assert all("벽시계" in r["note"] for r in rows)


def test_zone_matrix_unknown_zone():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    rows = zone_matrix(a.parsed, a.resolver, zones=["Mars/Olympus"])
    assert rows[0]["error"] == "알 수 없는 시간대"


def test_zone_matrix_empty_when_no_event():
    a = audit_bytes(ics())
    assert zone_matrix(a.parsed, a.resolver, index=99) == []


def test_occurrence_as_dict_fields():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    exp = expand_calendar(a.parsed, a.resolver, utc(2026, 3, 1), utc(2026, 3, 10))
    d = exp.active[0].as_dict()
    assert d["uid"] == "standup-ny-2026@example.com" and d["cancelled"] is False
    assert d["offset_seconds"] == -18000 and d["state"] == "ok"
