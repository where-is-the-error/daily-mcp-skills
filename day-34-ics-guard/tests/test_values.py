"""값 읽기 — DATE/DATE-TIME · DURATION · RRULE 문법과 제약."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from ics_guard.values import (CalTime, Duration, check_until_against_dtstart, parse_cal_time,
                              parse_duration, parse_rrule, rule_with_until_issues)


# ------------------------------------------------------------------ date/time

def test_parse_date():
    ct, issues = parse_cal_time("20261214")
    assert ct is not None and ct.is_date and ct.value == date(2026, 12, 14)
    assert issues == []


def test_parse_datetime_utc():
    ct, issues = parse_cal_time("20261214T060000Z")
    assert ct.is_utc and ct.value == datetime(2026, 12, 14, 6, 0, 0)
    assert ct.iso() == "2026-12-14T06:00:00Z"
    assert issues == []


def test_parse_datetime_local_with_tzid():
    ct, issues = parse_cal_time("20261214T150000", "Asia/Seoul")
    assert ct.tzid == "Asia/Seoul" and not ct.is_utc and ct.aware
    assert ct.with_tz_suffix() == "2026-12-14T15:00:00 [Asia/Seoul]"


def test_tzid_with_z_flagged():
    ct, issues = parse_cal_time("20261214T060000Z", "Asia/Seoul")
    assert ("tzid-with-z", "TZID=Asia/Seoul + 20261214T060000Z") in issues
    assert ct.is_utc


def test_tzid_on_date_flagged():
    ct, issues = parse_cal_time("20261214", "Asia/Seoul")
    assert ct.is_date
    assert issues and issues[0][0] == "tzid-on-date"


@pytest.mark.parametrize("raw", ["20260230", "20261301", "20261232", "20260229"])
def test_invalid_calendar_dates(raw):
    ct, issues = parse_cal_time(raw)
    assert ct is None and issues and issues[0][0] == "datetime-value-invalid"


def test_leap_day_valid():
    ct, issues = parse_cal_time("20240229")
    assert ct is not None and ct.value == date(2024, 2, 29) and issues == []


@pytest.mark.parametrize("raw", ["20261214T250000Z", "20261214T066000Z", "20261214 060000", "2026-12-14T06:00:00Z"])
def test_invalid_datetime_format(raw):
    ct, issues = parse_cal_time(raw)
    assert ct is None
    assert issues


def test_leap_second_clamped():
    ct, issues = parse_cal_time("20261231T235960Z")
    assert ct is not None and ct.value.second == 59 and issues == []


# ------------------------------------------------------------------ duration

def test_duration_variants():
    assert parse_duration("P1D")[0].total_seconds() == 86400
    assert parse_duration("PT1H30M")[0].total_seconds() == 5400
    assert parse_duration("P2W")[0].total_seconds() == 2 * 7 * 86400
    assert parse_duration("P1DT2H3M4S")[0].total_seconds() == 86400 + 2 * 3600 + 180 + 4


def test_duration_zero_valid():
    d, issues = parse_duration("PT0S")
    assert d is not None and d.total_seconds() == 0 and not issues


def test_duration_negative_flagged():
    d, issues = parse_duration("-PT15M")
    assert d.sign == -1 and d.total_seconds() == -900
    assert ("duration-negative", "-PT15M") in issues


@pytest.mark.parametrize("raw", ["P1H", "P", "PT", "15M", "P1Y", "PT1H2", ""])
def test_duration_invalid(raw):
    d, issues = parse_duration(raw)
    assert d is None and issues and issues[0][0] == "duration-format-invalid"


def test_duration_nominal_and_clock_parts():
    d = parse_duration("P1DT2H")[0]
    assert d.is_nominal_days and d.day_part == 1 and d.clock_seconds == 7200
    assert d.iso() == "P1DT2H"


# ------------------------------------------------------------------ RRULE

def test_rrule_basic_fields():
    r = parse_rrule("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;COUNT=10;WKST=SU")
    assert r.freq == "WEEKLY" and r.interval == 2 and r.count == 10 and r.wkst == "SU"
    assert r.byday == [(None, "MO"), (None, "WE")]
    assert not r.fatal


def test_rrule_count_and_until_conflict():
    r = parse_rrule("FREQ=DAILY;COUNT=2;UNTIL=20261220T000000Z")
    assert r.has("rrule-count-and-until") and r.fatal


def test_rrule_freq_missing_and_invalid():
    assert parse_rrule("BYDAY=MO").has("rrule-freq-missing")
    assert parse_rrule("FREQ=SOMETIMES").has("rrule-freq-invalid")


def test_rrule_until_utc_required_for_aware_dtstart():
    aware = parse_cal_time("20261214T060000Z")[0]
    rule = parse_rrule("FREQ=DAILY;UNTIL=20261220T060000")
    issues = check_until_against_dtstart(rule, aware)
    assert [i.code for i in issues] == ["rrule-until-not-utc"]
    ok = parse_rrule("FREQ=DAILY;UNTIL=20261220T060000Z")
    assert check_until_against_dtstart(ok, aware) == []


def test_rrule_until_utc_ok_for_floating_and_date():
    floating = parse_cal_time("20261214T060000")[0]
    rule = parse_rrule("FREQ=DAILY;UNTIL=20261220T060000")
    assert check_until_against_dtstart(rule, floating) == []
    date_start = parse_cal_time("20261214")[0]
    date_rule = parse_rrule("FREQ=DAILY;UNTIL=20261220")
    assert check_until_against_dtstart(date_rule, date_start) == []


def test_rrule_until_type_mismatch():
    date_start = parse_cal_time("20261214")[0]
    dt_rule = parse_rrule("FREQ=DAILY;UNTIL=20261220T060000Z")
    assert [i.code for i in check_until_against_dtstart(dt_rule, date_start)] == ["rrule-until-type-mismatch"]


def test_rule_with_until_issues_copy():
    aware = parse_cal_time("20261214T060000Z")[0]
    rule = parse_rrule("FREQ=DAILY;UNTIL=20261220T060000")
    merged = rule_with_until_issues(rule, aware)
    assert merged.fatal and merged.has("rrule-until-not-utc")
    assert not rule.fatal  # 원본은 그대로


@pytest.mark.parametrize("text,code", [
    ("FREQ=WEEKLY;BYDAY=2MO", "rrule-byday-number-invalid"),
    ("FREQ=DAILY;BYDAY=-1FR", "rrule-byday-number-invalid"),
    ("FREQ=WEEKLY;BYMONTHDAY=1", "rrule-bymonthday-with-weekly"),
    ("FREQ=MONTHLY;BYYEARDAY=100", "rrule-byyearday-placement"),
    ("FREQ=WEEKLY;BYYEARDAY=100", "rrule-byyearday-placement"),
    ("FREQ=MONTHLY;BYWEEKNO=1", "rrule-byweekno-placement"),
    ("FREQ=DAILY;BYSETPOS=1", "rrule-bysetpos-without-by"),
    ("FREQ=DAILY;INTERVAL=0", "rrule-interval-invalid"),
    ("FREQ=DAILY;COUNT=0", "rrule-count-invalid"),
    ("FREQ=YEARLY;BYMONTH=13", "rrule-bymonth-invalid"),
    ("FREQ=YEARLY;BYDAY=XX", "rrule-byday-invalid"),
    ("FREQ=YEARLY;BYWEEKNO=54", "rrule-byweekno-invalid"),
    ("FREQ=YEARLY;BYYEARDAY=367", "rrule-byyearday-invalid"),
    ("FREQ=MONTHLY;BYMONTHDAY=32", "rrule-bymonthday-invalid"),
    ("FREQ=DAILY;BYHOUR=25", "rrule-bytime-invalid"),
    ("FREQ=DAILY;BYSETPOS=0", "rrule-bysetpos-invalid"),
    ("FREQ=DAILY;WKST=XX", "rrule-wkst-invalid"),
    ("FREQ=DAILY;UNTIL=garbage", "rrule-until-invalid"),
    ("FREQ=DAILY;COUNT=2;UNTIL=20261220", "rrule-count-and-until"),
])
def test_rrule_rule_violations(text, code):
    rule = parse_rrule(text)
    assert rule.has(code), f"{text}: {rule.codes()}"
    assert rule.fatal


def test_rrule_numbered_byday_allowed_monthly():
    r = parse_rrule("FREQ=MONTHLY;BYDAY=-1SU;COUNT=3")
    assert not r.fatal and r.byday == [(-1, "SU")]


def test_rrule_yearly_byweekno_numbered_byday_invalid():
    r = parse_rrule("FREQ=YEARLY;BYWEEKNO=20;BYDAY=2MO")
    assert r.has("rrule-byday-number-invalid") and r.fatal


def test_rrule_unknown_part_warn_not_fatal():
    r = parse_rrule("FREQ=DAILY;FOO=1")
    assert r.has("rrule-unknown-part") and not r.fatal


def test_rrule_duplicate_part():
    r = parse_rrule("FREQ=DAILY;COUNT=2;COUNT=3")
    assert r.has("rrule-duplicate-part")
    assert r.count == 3


def test_rrule_until_parsed_as_date():
    r = parse_rrule("FREQ=DAILY;UNTIL=20261220")
    assert r.until is not None and r.until.is_date and r.until.value == date(2026, 12, 20)


def test_rrule_bydays_with_numeric_year():
    r = parse_rrule("FREQ=YEARLY;BYDAY=1MO,-1FR")
    assert r.byday == [(1, "MO"), (-1, "FR")] and not r.fatal


def test_rrule_empty_chunk_ignored():
    r = parse_rrule("FREQ=DAILY;;COUNT=3")
    assert not r.issues and r.count == 3
