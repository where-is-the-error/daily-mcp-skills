"""측정 → 점수·판정, 증거, 파일 입출력."""

from __future__ import annotations

import pytest

from conftest import build, calendar, event_with, ics
from ics_guard.audit import audit_bytes, audit_file, audit_text, evaluate


def test_clean_score_and_verdict():
    a = audit_bytes(ics())
    assert (a.score, a.verdict, a.counts()) == (100, "pass", {"block": 0, "warn": 0, "info": 0})


def test_one_warn_costs_8():
    a = audit_bytes(ics(omit_prodid=True))
    assert a.counts()["warn"] == 1 and a.score == 92 and a.verdict == "warn"


def test_block_holds_even_with_high_score():
    # 막음 1(−25) + 주의 없음 → 75 점 · 보류
    a = audit_bytes(ics(header=["VERSION:2.0", "PRODID:-//x//KO", "METHOD:REQUESTBLABLA"]))
    assert a.counts()["warn"] >= 1
    blocks = audit_bytes(ics(header=["VERSION:2.0", "PRODID:-//x//KO", "METHOD:REQUEST"]))
    assert blocks.verdict in ("warn", "pass")
    a2 = audit_bytes(ics(event_with(dtstart="DTSTART;TZID=Asia/Seoul:20261214T060000Z")))
    assert a2.has("tzid-with-z") and a2.verdict == "hold"


def test_info_only_stays_pass():
    lines = calendar()
    lines.insert(4, "")
    a = audit_bytes(build(lines))
    assert a.verdict == "pass" and a.score == 100 and a.counts()["info"] >= 1


def test_score_floor_zero():
    a = audit_bytes(ics(header=["VERSION:2.0", "PRODID:-//x//KO", "METHOD:FOO"]))
    assert a.score >= 0


def test_group_counts_add_up():
    a = audit_bytes(ics(event_with(dtstart="DTSTART;TZID=Asia/Seoul:20261214T060000Z")))
    total = sum(len(a.by_group(g)) for g in ("container", "fold", "component", "time", "timezone",
                                              "recurrence", "alarm", "attendee", "content"))
    assert total == len(a.findings)


def test_evidence_for_fold():
    a = audit_bytes(ics(event_with(summary="SUMMARY:" + "가" * 40)))
    f = [x for x in a.findings if x.id == "line-over-75-octets"][0]
    assert "옥텟" in f.evidence and "1줄" in f.evidence


def test_evidence_for_dst_shift():
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260302T090000",
        dtend="DTEND;TZID=America/New_York:20260302T093000",
        summary=["RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4", "SUMMARY:스탠드업"]), extra=[
        "BEGIN:VTIMEZONE", "TZID:America/New_York",
        "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "DTSTART:19700308T020000",
        "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
        "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "DTSTART:19701101T020000",
        "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD", "END:VTIMEZONE"])
    a = audit_bytes(build(lines))
    f = [x for x in a.findings if x.id == "dst-shift-in-series"][0]
    assert "-0500" in f.evidence and "-0400" in f.evidence and "09:00" in f.evidence
    assert a.score == 100 and a.verdict == "pass"


def test_issue_index_has_rrule_codes():
    a = audit_bytes(ics(event_with(summary=["RRULE:FREQ=DAILY;COUNT=2;UNTIL=20261220T000000Z", "SUMMARY:x"])))
    assert a.codes("rrule-count-and-until")


def test_audit_text_equals_bytes():
    text = ics().decode()
    assert audit_text(text).score == audit_bytes(text.encode()).score


def test_audit_file_and_errors(tmp_path):
    path = tmp_path / "x.ics"
    path.write_bytes(ics())
    a = audit_file(path)
    assert a.path == str(path) and a.score == 100
    with pytest.raises(FileNotFoundError):
        audit_file(tmp_path / "nope.ics")
    with pytest.raises(ValueError):
        audit_file(tmp_path)


def test_probe_records_offsets_for_series():
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260302T090000",
        dtend="DTEND;TZID=America/New_York:20260302T093000",
        summary=["RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=6", "SUMMARY:x"]))
    a = audit_bytes(build(lines))
    pr = a.probes[0]
    assert pr.offsets == [-18000, -14400]
    assert pr.count == 6
    assert pr.first_utc == "2026-03-02T14:00:00Z"


def test_evaluate_is_idempotent():
    a = audit_bytes(ics())
    again = evaluate(a)
    assert again.score == a.score and [f.id for f in again.findings] == [f.id for f in a.findings]


def test_x_wr_timezone_invalid_and_valid():
    bad = audit_bytes(ics(header=["VERSION:2.0", "PRODID:-//x//KO", "X-WR-TIMEZONE:Mars/Olympus"]))
    assert bad.has("x-wr-timezone-invalid")
    good = audit_bytes(ics(header=["VERSION:2.0", "PRODID:-//x//KO", "X-WR-TIMEZONE:Asia/Seoul"]))
    assert not good.has("x-wr-timezone-invalid")


def test_empty_calendar_flagged():
    a = audit_bytes(build(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//x//KO", "END:VCALENDAR"]))
    assert a.has("empty-calendar") and a.has("empty-calendar")
