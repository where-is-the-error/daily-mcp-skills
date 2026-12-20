"""반복 엔진 — RFC 5545 §3.8.5.3 워크드 예제, 서머타임, 상한."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from ics_guard.recurrence import expand_rule, wall_to_utc_naive
from ics_guard.values import parse_rrule


def run(dtstart: str, rule: str, **kw) -> list[str]:
    ds = datetime.strptime(dtstart, "%Y%m%dT%H%M%S")
    exp = expand_rule(ds, parse_rrule(rule), **kw)
    return [d.strftime("%Y-%m-%d %H:%M") if d.hour or d.minute else d.strftime("%Y-%m-%d") for d in exp.occurrences]


def run_dates(dtstart: str, rule: str, **kw) -> list[str]:
    ds = datetime.strptime(dtstart, "%Y%m%dT%H%M%S")
    exp = expand_rule(ds, parse_rrule(rule), **kw)
    return [d.strftime("%Y-%m-%d") for d in exp.occurrences]


# ------------------------------------------------------------------ RFC 5545 3.8.5.3

def test_rfc_daily_count():
    assert run_dates("19970902T090000", "FREQ=DAILY;COUNT=10")[:3] == ["1997-09-02", "1997-09-03", "1997-09-04"]
    assert len(run_dates("19970902T090000", "FREQ=DAILY;COUNT=10")) == 10
    assert run_dates("19970902T090000", "FREQ=DAILY;COUNT=10")[-1] == "1997-09-11"


def test_rfc_daily_until():
    assert run_dates("19970902T090000", "FREQ=DAILY;UNTIL=19970905T090000") == [
        "1997-09-02", "1997-09-03", "1997-09-04", "1997-09-05"]


def test_rfc_every_other_day():
    assert run_dates("19970902T090000", "FREQ=DAILY;INTERVAL=2;UNTIL=19970905T090000") == [
        "1997-09-02", "1997-09-04"]


def test_rfc_every_10_days():
    assert run_dates("19970902T090000", "FREQ=DAILY;INTERVAL=10;COUNT=5") == [
        "1997-09-02", "1997-09-12", "1997-09-22", "1997-10-02", "1997-10-12"]


def test_rfc_weekly_count():
    assert run_dates("19970902T090000", "FREQ=WEEKLY;COUNT=10") == [
        "1997-09-02", "1997-09-09", "1997-09-16", "1997-09-23", "1997-09-30",
        "1997-10-07", "1997-10-14", "1997-10-21", "1997-10-28", "1997-11-04"]


def test_rfc_weekly_until():
    assert run_dates("19970902T090000", "FREQ=WEEKLY;UNTIL=19971007T000000") == [
        "1997-09-02", "1997-09-09", "1997-09-16", "1997-09-23", "1997-09-30"]


def test_rfc_monthly_first_friday():
    assert run_dates("19970905T090000", "FREQ=MONTHLY;COUNT=10;BYDAY=1FR") == [
        "1997-09-05", "1997-10-03", "1997-11-07", "1997-12-05", "1998-01-02",
        "1998-02-06", "1998-03-06", "1998-04-03", "1998-05-01", "1998-06-05"]


def test_rfc_monthly_interval2_first_and_last_sunday():
    assert run_dates("19970907T090000", "FREQ=MONTHLY;INTERVAL=2;COUNT=10;BYDAY=1SU,-1SU") == [
        "1997-09-07", "1997-09-28", "1997-11-02", "1997-11-30", "1998-01-04",
        "1998-01-25", "1998-03-01", "1998-03-29", "1998-05-03", "1998-05-31"]


def test_rfc_monthly_bymonthday_10():
    assert run_dates("19970910T090000", "FREQ=MONTHLY;BYMONTHDAY=10;COUNT=6") == [
        "1997-09-10", "1997-10-10", "1997-11-10", "1997-12-10", "1998-01-10", "1998-02-10"]


def test_rfc_every_18_months():
    assert run_dates("19970910T090000", "FREQ=MONTHLY;INTERVAL=18;COUNT=5") == [
        "1997-09-10", "1999-03-10", "2000-09-10", "2002-03-10", "2003-09-10"]


def test_rfc_yearly_count():
    assert run_dates("19970610T090000", "FREQ=YEARLY;COUNT=3") == ["1997-06-10", "1998-06-10", "1999-06-10"]


def test_rfc_twentieth_monday_of_year():
    assert run_dates("19970519T090000", "FREQ=YEARLY;BYDAY=20MO;COUNT=3") == [
        "1997-05-19", "1998-05-18", "1999-05-17"]


def test_rfc_monday_of_week_20():
    assert run_dates("19970512T090000", "FREQ=YEARLY;BYWEEKNO=20;BYDAY=MO;COUNT=3") == [
        "1997-05-12", "1998-05-11", "1999-05-17"]


def test_rfc_every_thursday_in_march():
    assert run_dates("19970313T090000", "FREQ=YEARLY;BYMONTH=3;BYDAY=TH;COUNT=5") == [
        "1997-03-13", "1997-03-20", "1997-03-27", "1998-03-05", "1998-03-12"]


def test_rfc_thursdays_in_summer_months():
    assert run_dates("19970605T090000", "FREQ=YEARLY;BYDAY=TH;BYMONTH=6,7,8;COUNT=5") == [
        "1997-06-05", "1997-06-12", "1997-06-19", "1997-06-26", "1997-07-03"]


def test_rfc_first_saturday_after_first_sunday():
    assert run_dates("19970913T090000", "FREQ=MONTHLY;BYDAY=SA;BYMONTHDAY=7,8,9,10,11,12,13;COUNT=10") == [
        "1997-09-13", "1997-10-11", "1997-11-08", "1997-12-13", "1998-01-10",
        "1998-02-07", "1998-03-07", "1998-04-11", "1998-05-09", "1998-06-13"]


def test_rfc_us_presidential_election_day():
    assert run_dates("19961105T090000", "FREQ=YEARLY;INTERVAL=4;BYMONTH=11;BYDAY=TU;BYMONTHDAY=2,3,4,5,6,7,8;COUNT=3") == [
        "1996-11-05", "2000-11-07", "2004-11-02"]


def test_rfc_third_tuesday_wednesday_thursday_uses_bysetpos():
    assert run_dates("19970904T090000", "FREQ=MONTHLY;COUNT=3;BYDAY=TU,WE,TH;BYSETPOS=3") == [
        "1997-09-04", "1997-10-07", "1997-11-06"]


def test_rfc_second_to_last_weekday():
    assert run_dates("19970929T090000", "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-2;COUNT=7") == [
        "1997-09-29", "1997-10-30", "1997-11-27", "1997-12-30", "1998-01-29", "1998-02-26", "1998-03-30"]


def test_rfc_hourly_every_3_hours():
    assert run("19970902T090000", "FREQ=HOURLY;INTERVAL=3;UNTIL=19970902T170000") == [
        "1997-09-02 09:00", "1997-09-02 12:00", "1997-09-02 15:00"]


def test_rfc_minutely_every_15_minutes():
    assert run("19970902T090000", "FREQ=MINUTELY;INTERVAL=15;COUNT=6") == [
        "1997-09-02 09:00", "1997-09-02 09:15", "1997-09-02 09:30",
        "1997-09-02 09:45", "1997-09-02 10:00", "1997-09-02 10:15"]


def test_rfc_minutely_90():
    assert run_dates("19970902T090000", "FREQ=MINUTELY;INTERVAL=90;COUNT=4") == ["1997-09-02"] * 4
    exp = expand_rule(datetime(1997, 9, 2, 9, 0), parse_rrule("FREQ=MINUTELY;INTERVAL=90;COUNT=4"))
    assert [d.strftime("%H:%M") for d in exp.occurrences] == ["09:00", "10:30", "12:00", "13:30"]


def test_rfc_daily_with_exdate_via_hand_removal():
    # EXDATE 는 occurrences.py 에서 지운다 — 엔진은 날짜만 만든다
    dates = run_dates("19970902T090000", "FREQ=DAILY;COUNT=3")
    assert dates == ["1997-09-02", "1997-09-03", "1997-09-04"]


# ------------------------------------------------------------------ week start / leap / yearly edge

def test_wkst_changes_weekly_result():
    # 1997-08-05 는 화요일. WKST=MO 주부터 INTERVAL=2 → 8/5, 8/19...; WKST=SU → 주 시작이 달라 범위가 다르다
    a = run_dates("19970805T090000", "FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=TU,SU;WKST=MO")
    b = run_dates("19970805T090000", "FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=TU,SU;WKST=SU")
    assert a == ["1997-08-05", "1997-08-10", "1997-08-19", "1997-08-24"]
    assert b == ["1997-08-05", "1997-08-17", "1997-08-19", "1997-08-31"]


def test_yearly_leap_day_skips_non_leap_years():
    assert run_dates("20240229T090000", "FREQ=YEARLY;COUNT=3") == ["2024-02-29", "2028-02-29", "2032-02-29"]


def test_yearly_bymonthday_without_bymonth_spans_all_months():
    assert run_dates("20240815T090000", "FREQ=YEARLY;BYMONTHDAY=15;COUNT=4") == [
        "2024-08-15", "2024-09-15", "2024-10-15", "2024-11-15"]


def test_monthly_31st_only_months_with_31_days():
    assert run_dates("20260131T090000", "FREQ=MONTHLY;BYMONTHDAY=31;COUNT=4") == [
        "2026-01-31", "2026-03-31", "2026-05-31", "2026-07-31"]


def test_empty_rule_result():
    exp = expand_rule(datetime(2026, 1, 1, 9, 0), parse_rrule("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30"))
    assert exp.occurrences == [] and exp.first_candidate is None


def test_unsynced_dtstart_prepended_and_flagged():
    # 2026-12-15 는 화요일, BYDAY=MO 첫 회차는 12-21
    exp = expand_rule(datetime(2026, 12, 15, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=MO;COUNT=3"))
    assert exp.unsynced
    assert [d.strftime("%m-%d") for d in exp.occurrences] == ["12-15", "12-21", "12-28"]


def test_count_counts_dtstart_when_unsynced():
    exp = expand_rule(datetime(2026, 12, 15, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=MO;COUNT=3"))
    assert len(exp.occurrences) == 3


def test_until_date_inclusive():
    exp = expand_rule(datetime(2026, 12, 14, 9, 0), parse_rrule("FREQ=DAILY;UNTIL=20261216"))
    assert [d.day for d in exp.occurrences] == [14, 15, 16]


# ------------------------------------------------------------------ DST / UTC comparison

def test_wall_clock_repeats_utc_moves():
    tz = ZoneInfo("America/New_York")
    exp = expand_rule(datetime(2026, 3, 2, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=MO;COUNT=2"), tz=tz)
    utcs = [wall_to_utc_naive(d, tz) for d in exp.occurrences]
    assert [u.strftime("%Y-%m-%d %H:%M") for u in utcs] == ["2026-03-02 14:00", "2026-03-09 13:00"]


def test_until_utc_compared_as_instant_across_dst():
    tz = ZoneInfo("America/New_York")
    # 3/30 09:00 EDT = 13:00Z <= 13:00Z 포함
    exp = expand_rule(datetime(2026, 3, 2, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=MO;UNTIL=20260330T130000Z"), tz=tz)
    assert exp.occurrences[-1].strftime("%m-%d") == "03-30"
    # 12:59Z 면 3/30 09:00 EDT(13:00Z) 는 제외
    exp2 = expand_rule(datetime(2026, 3, 2, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=MO;UNTIL=20260330T125900Z"), tz=tz)
    assert exp2.occurrences[-1].strftime("%m-%d") == "03-23"


def test_fall_back_also_shifts_utc():
    tz = ZoneInfo("America/New_York")
    exp = expand_rule(datetime(2026, 10, 26, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=MO;COUNT=2"), tz=tz)
    utcs = [wall_to_utc_naive(d, tz) for d in exp.occurrences]
    assert [u.strftime("%Z") for u in utcs] == ["", ""]
    assert [u.strftime("%H:%M") for u in utcs] == ["13:00", "14:00"]


def test_season_does_not_exist_in_korea_but_off_shift():
    tz = ZoneInfo("Asia/Seoul")
    exp = expand_rule(datetime(2026, 3, 2, 9, 0), parse_rrule("FREQ=WEEKLY;COUNT=2"), tz=tz)
    assert [wall_to_utc_naive(d, tz).strftime("%H:%M") for d in exp.occurrences] == ["00:00", "00:00"]


# ------------------------------------------------------------------ bounds

def test_stop_after_bounds_result():
    exp = expand_rule(datetime(2026, 1, 1, 9, 0), parse_rrule("FREQ=DAILY"), stop_after=datetime(2026, 1, 10, 9, 0))
    assert len(exp.occurrences) == 10
    assert exp.occurrences[-1] == datetime(2026, 1, 10, 9, 0)


def test_max_results_marks_truncated():
    exp = expand_rule(datetime(2026, 1, 1, 9, 0), parse_rrule("FREQ=DAILY"), max_results=5,
                      stop_after=datetime(2026, 2, 1))
    assert len(exp.occurrences) == 5 and exp.truncated


def test_period_cap_marks_hit_cap():
    exp = expand_rule(datetime(2026, 1, 1, 0, 0), parse_rrule("FREQ=SECONDLY"), max_periods=100,
                      max_results=1000)
    assert exp.hit_period_cap and exp.truncated


def test_start_from_fast_forward_matches_full():
    rule = parse_rrule("FREQ=DAILY;INTERVAL=3")
    start = datetime(2000, 1, 1, 9, 0)
    stop = datetime(2026, 1, 10, 9, 0)
    full = expand_rule(start, rule, stop_after=stop)
    fast = expand_rule(start, rule, stop_after=stop, start_from=datetime(2026, 1, 1, 0, 0))
    expected = [d for d in full.occurrences if d >= datetime(2026, 1, 1)]
    assert fast.occurrences[-len(expected):] == expected  # start_from 앞 한두 기간은 여유로 더 볼 수 있다
    assert fast.occurrences[0] <= datetime(2026, 1, 1) + timedelta(days=10)
    assert len(full.occurrences) > 3000


def test_fatal_rule_returns_empty():
    exp = expand_rule(datetime(2026, 1, 1, 9, 0), parse_rrule("FREQ=WEEKLY;BYDAY=2MO"))
    assert exp.occurrences == []


def test_byhour_byminute_expand():
    exp = expand_rule(datetime(2026, 1, 1, 9, 0), parse_rrule("FREQ=DAILY;BYHOUR=9,17;BYMINUTE=0,30;COUNT=4"))
    assert [d.strftime("%H:%M") for d in exp.occurrences] == ["09:00", "09:30", "17:00", "17:30"]


def test_rdate_dtstart_order_and_count():
    # COUNT 는 DTSTART 부터 세고, 규칙 후보만 센다
    exp = expand_rule(datetime(2026, 1, 1, 9, 0), parse_rrule("FREQ=DAILY;COUNT=2"))
    assert [d.day for d in exp.occurrences] == [1, 2]
