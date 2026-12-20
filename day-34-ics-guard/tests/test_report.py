"""보고서 — 글·JSON, 한계 문구, 창 파서."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from conftest import ics
from ics_guard import report
from ics_guard.audit import audit_bytes, audit_file
from ics_guard.fix import write_fixed_calendar
from ics_guard.occurrences import expand_calendar

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BEFORE = EXAMPLES / "before/invite-bad.ics"


def test_header_summary_for_before():
    a = audit_file(BEFORE)
    h = report.header(a)
    assert "invite-bad.ics" in h and "VEVENT 1" in h and "반복 1" in h
    s = report.summary(a)
    assert "0/100" in s and "보류" in s and "막음 3" in s


def test_group_table_has_all_groups():
    a = audit_bytes(ics())
    table = report.group_table(a)
    for ko in ("컨테이너", "줄·인코딩", "컴포넌트", "시각·종료", "시간대·서머타임", "반복 규칙", "알림", "초대·참석자", "내용·첨부"):
        assert ko in table


def test_findings_text_and_groups_filter():
    a = audit_file(BEFORE)
    text = report.findings(a, limit=20)
    assert "[missing-version]" in text and "측정" in text and "할 일" in text
    tz_only = report.findings(a, groups=["timezone"])
    assert "[tzid-with-z]" in tz_only and "[bare-lf]" not in tz_only
    none = report.findings(audit_bytes(ics()))
    assert none == "걸린 것이 없습니다."


def test_findings_limit_hides_extra():
    a = audit_file(BEFORE)
    text = report.findings(a, limit=1)
    assert "건 더" in text


def test_structure_text_lists_event():
    a = audit_file(BEFORE)
    text = report.structure_text(a)
    assert "VERSION" in text and "디자인 리뷰" in text


def test_fold_text_counts():
    a = audit_file(BEFORE)
    t = report.fold_text(a)
    assert "CRLF 0" in t and "BOM 있음" in t and "75옥텟 초과 1줄" in t


def test_time_text_dst_example():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    t = report.time_text(a)
    assert "시각" in t and "RRULE FREQ=WEEKLY;BYDAY=MO;UNTIL=20260406T130000Z" in t


def test_timezone_text_shows_shifts():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    t = report.timezone_text(a)
    assert "America/New_York" in t and "전환" in t and "서머타임을 넘는 반복" in t
    assert "-0500" in t and "-0400" in t


def test_recurrence_text_for_dst_and_cancelled():
    a = audit_file(EXAMPLES / "cases/cancelled-override.ics")
    t = report.recurrence_text(a)
    assert "EXDATE 1개 · RDATE 1개" in t
    b = audit_file(EXAMPLES / "cases/floating.ics")
    assert "400일 안 회차 10개" in report.recurrence_text(b)


def test_alarm_text_and_attendee_text():
    a = audit_file(EXAMPLES / "before/invite-bad.ics")
    assert report.alarm_text(a) == "VALARM 이 없습니다."
    att = report.attendee_text(a)
    assert "ORGANIZER" in att and "ATTENDEE 2명" in att and "박서연" in att


def test_occurrences_text_and_json():
    a = audit_file(EXAMPLES / "cases/cancelled-override.ics")
    exp = expand_calendar(a.parsed, a.resolver, datetime(2026, 11, 1, tzinfo=timezone.utc),
                          datetime(2026, 12, 15, tzinfo=timezone.utc))
    text = report.occurrences_text(exp)
    assert "활성 5 · 취소 1" in text and "[취소됨]" in text and "덮어쓰기" in text
    data = json.loads(report.expansion_json(exp))
    assert len(data["active"]) == 5 and len(data["cancelled"]) == 1 and data["truncated"] is False


def test_occurrences_text_truncated_note():
    a = audit_bytes(ics())
    exp = expand_calendar(a.parsed, a.resolver, datetime(2026, 12, 1, tzinfo=timezone.utc),
                          datetime(2027, 1, 1, tzinfo=timezone.utc))
    exp.truncated = True
    assert "truncated" in report.occurrences_text(exp)


def test_zone_matrix_text():
    a = audit_file(EXAMPLES / "cases/dst-series.ics")
    rows = [{"zone": "UTC", "kind": "timed", "local": "2026-02-16T14:00:00+0000", "weekday": "Mon"},
            {"zone": "Mars/Olympus", "error": "알 수 없는 시간대"}]
    text = report.zone_matrix_text(rows)
    assert "UTC" in text and "모름" in text
    assert report.zone_matrix_text([]) == "그런 일정이 없습니다."


def test_fix_actions_and_result_text(tmp_path):
    a = audit_file(BEFORE)
    plan = report.fix_actions_text(a)
    assert "[자동]" in plan and "사람" not in plan
    out = tmp_path / "o.ics"
    res = write_fixed_calendar(a, out)
    text = report.fix_result_text(res)
    assert "점수 0 → 100" in text and "의미 보존(회차 지문): O" in text


def test_compare_text():
    a = audit_file(BEFORE)
    b = audit_file(EXAMPLES / "after/invite-good.ics")
    from ics_guard.fix import compare_audits
    text = report.compare_text(compare_audits(a, b))
    assert "점수 0 → 100" in text and "의미 보존(회차 지문): O" in text


def test_to_json_fields():
    a = audit_file(BEFORE)
    data = json.loads(report.to_json(a))
    assert data["score"] == 0 and data["verdict"] == "hold" and len(data["findings"]) == 9
    assert "한계" in data["limits"]


def test_limits_mentions_key_limits():
    assert "한계" in report.LIMITS and "VTIMEZONE" in report.LIMITS and "통과가 아닙니다" in report.LIMITS


def test_parse_window_formats():
    assert report.parse_window("2026-03-01") == datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert report.parse_window("2026-03-01T09:00Z") == datetime(2026, 3, 1, 9, tzinfo=timezone.utc)
    assert report.parse_window("2026-03-01T09:00") == datetime(2026, 3, 1, 9, tzinfo=timezone.utc)
    assert report.parse_window("2026-03-01T18:00+09:00") == datetime(2026, 3, 1, 9, tzinfo=timezone.utc)


def test_severity_and_verdict_maps():
    assert report.VERDICT_KO == {"pass": "통과", "warn": "주의", "hold": "보류"}
    assert report.SEVERITY_MARK["block"] == "■"
