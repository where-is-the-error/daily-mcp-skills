"""습관 — 파일 시각과 지역 시각을 구분하는가."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from gpx_guard import routine
from gpx_guard.gpx import parse_bytes

from conftest import gpx_text, straight


def run(tz=None, **kwargs):
    parsed = parse_bytes(gpx_text(straight(3), **kwargs).encode())
    return routine.analyze(parsed, tz)


def test_start_time_and_weekday():
    report = run()
    assert report.start is not None
    assert report.weekday in routine.WEEKDAYS
    assert report.hour == 0


def test_start_finding_mentions_file_time():
    report = run()
    message = [f for f in report.findings if f.rule == "rout-start-hour"][0].message
    assert "파일 시각" in message
    assert "UTC+00:00" in message


def test_tz_conversion():
    report = run(tz="Asia/Seoul")
    assert report.hour == 9
    assert "지역 시각" in [f for f in report.findings if f.rule == "rout-start-hour"][0].message


def test_tz_removes_tz_rule():
    assert "rout-tz" not in [f.rule for f in run(tz="Asia/Seoul").findings]


def test_utc_without_tz_asks_for_zone():
    assert "rout-tz" in [f.rule for f in run().findings]


def test_offset_file_does_not_need_tz():
    points = [(37.5, 127.0, 10, "2026-12-01T07:05:00+09:00")] * 3
    report = routine.analyze(parse_bytes(gpx_text(points).encode()))
    assert "rout-tz" not in [f.rule for f in report.findings]


def test_no_time_means_no_findings():
    report = run(time=False)
    assert report.start is None
    assert report.findings == []


def test_unknown_tz_raises():
    with pytest.raises(ValueError):
        run(tz="Mars/Olympus")


def test_to_dict():
    data = run(tz="Asia/Seoul").to_dict()
    assert data["tz"] == "Asia/Seoul"
    assert data["hour"] == 9


# ------------------------------------------------------------------ 여러 파일
def stamp(day: int, hour: int = 7, minute: int = 5) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def test_pattern_three_same_weekday():
    entries = [("a.gpx", stamp(1)), ("b.gpx", stamp(8)), ("c.gpx", stamp(15))]
    report = routine.pattern(entries)
    assert "rout-pattern" in [f.rule for f in report.findings]


def test_pattern_two_is_weekday_not_pattern():
    entries = [("a.gpx", stamp(1)), ("b.gpx", stamp(8))]
    report = routine.pattern(entries)
    rules = [f.rule for f in report.findings]
    assert "rout-weekday" in rules and "rout-pattern" not in rules


def test_pattern_different_days_no_pattern():
    entries = [("a.gpx", stamp(1)), ("b.gpx", stamp(2)), ("c.gpx", stamp(3))]
    assert not [f for f in routine.pattern(entries).findings if f.rule.startswith("rout-")]


def test_pattern_frequency():
    entries = [("a.gpx", stamp(1)), ("b.gpx", stamp(8)), ("c.gpx", stamp(15))]
    assert "rout-frequency" in [f.rule for f in routine.pattern(entries).findings]


def test_pattern_single_file():
    entries = [("a.gpx", stamp(1))]
    assert routine.pattern(entries).findings == []


def test_pattern_empty():
    assert routine.pattern([]).findings == []


def test_pattern_tz_shifts_bucket():
    entries = [("a.gpx", stamp(1, 22)), ("b.gpx", stamp(8, 22)), ("c.gpx", stamp(15, 22))]
    report = routine.pattern(entries, "Asia/Seoul")
    assert any("07시" in bucket for bucket in report.buckets)


def test_pattern_buckets_counts():
    entries = [("a.gpx", stamp(1)), ("b.gpx", stamp(8))]
    report = routine.pattern(entries)
    assert sum(report.buckets.values()) == 2


def test_local_time_without_tz_is_identity():
    value = stamp(1)
    assert routine.local_time(value, None) == value
