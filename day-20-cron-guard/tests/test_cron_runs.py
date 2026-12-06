"""실제로 언제 도는가 — 일/요일 OR, 31일, 윤년, 서머타임, 다음 실행."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from cron_guard import calendar as calendarmod
from cron_guard import cron as cronmod
from conftest import expr


def runs(text: str, count: int = 5, start: datetime | None = None, tz: str = "Asia/Seoul"):
    moment = start or datetime(2026, 12, 1, tzinfo=timezone.utc)
    return cronmod.next_runs(expr(text, tz), moment, count, tz)


class TestMatch:
    def test_minute_and_hour(self):
        schedule = expr("30 3 * * *")
        assert cronmod.day_matches(schedule, date(2026, 12, 2))
        assert cronmod.runs_on_day(schedule, date(2026, 12, 2), "Asia/Seoul")[0].strftime("%H:%M") == "03:30"

    def test_dom_or_dow_when_both_restricted(self):
        schedule = expr("0 0 1 * 1")
        assert schedule.or_days
        # 2027-01-01 은 금요일, 2027-01-04 는 월요일 — 둘 다 돈다
        assert cronmod.day_matches(schedule, date(2027, 1, 1))
        assert cronmod.day_matches(schedule, date(2027, 1, 4))
        assert not cronmod.day_matches(schedule, date(2027, 1, 5))

    def test_dom_and_dow_when_one_is_star(self):
        schedule = expr("0 0 1 * *")
        assert not schedule.or_days
        assert cronmod.day_matches(schedule, date(2027, 2, 1))
        assert not cronmod.day_matches(schedule, date(2027, 2, 2))

    def test_dom_step_counts_as_star_for_and(self):
        # Vixie: '*' 로 시작하면 star → 요일과 AND. croniter 와 갈리는 자리 (README 참고)
        schedule = expr("0 0 */2 * 1")
        assert not schedule.or_days
        assert cronmod.day_matches(schedule, date(2027, 1, 11))     # 11일(홀수) + 월요일
        assert not cronmod.day_matches(schedule, date(2027, 1, 4))   # 4일(짝수) + 월요일
        assert not cronmod.day_matches(schedule, date(2027, 1, 1))   # 1일(홀수) + 금요일

    def test_weekday_range(self):
        schedule = expr("0 9 * * 1-5")
        assert cronmod.day_matches(schedule, date(2027, 1, 4))
        assert not cronmod.day_matches(schedule, date(2027, 1, 9))

    def test_31st_skips_short_months(self):
        schedule = expr("0 0 31 * *")
        assert cronmod.day_matches(schedule, date(2027, 1, 31))
        for month in (2, 4, 6, 9, 11):
            assert not cronmod.day_matches(schedule, date(2027, month, 28)), month

    def test_feb_29_leap_only(self):
        schedule = expr("0 0 29 2 *")
        assert cronmod.day_matches(schedule, date(2028, 2, 29))
        assert not cronmod.day_matches(schedule, date(2027, 2, 28))
        assert not cronmod.day_matches(schedule, date(2100, 2, 28))  # 2100 은 윤년 아님

    def test_feb_30_never(self):
        schedule = expr("0 0 30 2 *")
        assert cronmod.next_runs(schedule, datetime(2026, 1, 1, tzinfo=timezone.utc), 1,
                                 "Asia/Seoul", horizon_days=366 * 9) == []


class TestNextRuns:
    def test_daily(self):
        found = runs("0 3 * * *", 3)
        assert [moment.strftime("%Y-%m-%d %H:%M") for moment in found] == [
            "2026-12-02 03:00", "2026-12-03 03:00", "2026-12-04 03:00"]

    def test_strictly_after(self):
        start = datetime(2026, 12, 1, 3, 0, tzinfo=ZoneInfo("Asia/Seoul"))
        found = cronmod.next_runs(expr("0 3 * * *"), start, 1, "Asia/Seoul")
        assert found[0].strftime("%Y-%m-%d") == "2026-12-02"

    def test_every_twenty_minutes(self):
        found = runs("*/20 * * * *", 3, start=datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc))
        assert [moment.strftime("%H:%M") for moment in found] == ["09:20", "09:40", "10:00"]

    def test_hours_across_midnight(self):
        found = runs("0 0 * * *", 2, start=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc))
        assert [moment.strftime("%m-%d %H:%M") for moment in found] == ["12-03 00:00", "12-04 00:00"]

    def test_reboot_has_no_next(self):
        assert cronmod.next_runs(expr("@reboot"), datetime(2026, 1, 1, tzinfo=timezone.utc), 3,
                                 "Asia/Seoul") == []

    def test_broken_has_no_next(self):
        assert runs("60 * * * *", 3) == []

    def test_runs_between(self):
        between = cronmod.runs_between(expr("0 3 * * *"),
                                       datetime(2026, 12, 1, tzinfo=timezone.utc),
                                       datetime(2026, 12, 8, tzinfo=timezone.utc), "Asia/Seoul")
        assert len(between) == 7

    def test_first_next_helper(self):
        assert cronmod.first_next(expr("0 3 * * *"), datetime(2026, 12, 1, tzinfo=timezone.utc),
                                  "Asia/Seoul").day == 2


class TestDST:
    def test_gap_day_is_skipped(self):
        # 2026-03-08 02:00 → 03:00 (미국 동부). 02:30 은 없는 시각이다.
        found = cronmod.next_runs(expr("30 2 * * *", "America/New_York"),
                                  datetime(2026, 3, 7, 12, 0, tzinfo=timezone.utc), 3,
                                  "America/New_York")
        assert [moment.strftime("%Y-%m-%d %H:%M") for moment in found] == [
            "2026-03-09 02:30", "2026-03-10 02:30", "2026-03-11 02:30"]
        assert all(moment.utcoffset().total_seconds() in (-5 * 3600, -4 * 3600) for moment in found)

    def test_gap_actually_skips_the_transition(self):
        schedule = expr("30 2 * * *", "America/New_York")
        assert cronmod.day_matches(schedule, date(2026, 3, 8))
        assert cronmod.runs_on_day(schedule, date(2026, 3, 8), "America/New_York") == []

    def test_fold_is_one_run(self):
        # 2026-11-01 01:00~02:00 은 두 번 있다 — 우리는 한 번만 센다
        schedule = expr("30 1 * * *", "America/New_York")
        found = cronmod.runs_on_day(schedule, date(2026, 11, 1), "America/New_York")
        assert len(found) == 1

    def test_seoul_has_no_dst(self):
        assert not cronmod.has_dst("Asia/Seoul")
        assert cronmod.has_dst("America/New_York")


class TestCalendar:
    def test_or_expression_runs_61_days(self):
        report = calendarmod.year_report(expr("0 0 1 * 1"), 2027, "Asia/Seoul")
        assert report.total_runs == 61
        assert len(report.days_with_runs) == 61
        assert len(report.both_days) == 3
        assert report.zero_months == []

    def test_month_only_runs_12_days(self):
        report = calendarmod.year_report(expr("0 0 1 * *"), 2027, "Asia/Seoul")
        assert report.total_runs == 12

    def test_31st_skips_five_months(self):
        report = calendarmod.year_report(expr("0 0 31 * *"), 2027, "Asia/Seoul")
        assert report.total_runs == 7
        assert report.zero_months == [2, 4, 6, 9, 11]

    def test_feb_29_in_2027_is_empty(self):
        report = calendarmod.year_report(expr("0 0 29 2 *"), 2027, "Asia/Seoul")
        assert report.total_runs == 0
        report = calendarmod.year_report(expr("0 0 29 2 *"), 2028, "Asia/Seoul")
        assert report.total_runs == 1

    def test_longest_gap_daily(self):
        gap = calendarmod.longest_gap(expr("0 0 * * *"), date(2027, 1, 1), 60, "Asia/Seoul")
        assert gap[2] == 1

    def test_next_run_year(self):
        assert calendarmod.next_run_year(expr("0 0 29 2 *"), date(2027, 1, 1), "Asia/Seoul") == 2028

    def test_month_grid_lines(self):
        report = calendarmod.year_report(expr("0 0 1 * *"), 2027, "Asia/Seoul")
        grid = calendarmod.month_grid(report)
        assert len(grid.splitlines()) == 12
        assert "1월" in grid

    def test_weekday_counts(self):
        report = calendarmod.year_report(expr("0 0 * * 1"), 2027, "Asia/Seoul")
        assert report.weekday_counts[1] == 52
        assert sum(report.weekday_counts.values()) == 52
