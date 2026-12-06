"""한 해 달력 위에 이 표현이 실제로 도는 날을 찍는다.

여기서 드러나는 것:
  · `0 0 31 * *` 는 31일이 없는 달(2·4·6·9·11월)에 **돌지 않는다** — 1년에 7번.
  · `0 0 29 2 *` 는 윤년에만 — 4년에 1번, 2100년에는 없음(세기 규칙).
  · 일과 요일을 둘 다 적으면 OR 라서, 의도한 날보다 **훨씬 많이** 돈다.

계산은 `cron.runs_on_day` 를 그대로 쓴다 — 여기서는 세기만 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from . import cron as cronmod
from .model import Schedule

MONTH_KO = ["1월", "2월", "3월", "4월", "5월", "6월", "7월", "8월", "9월", "10월", "11월", "12월"]


@dataclass
class YearReport:
    year: int
    total_runs: int = 0
    days_with_runs: list[date] = field(default_factory=list)
    runs_per_month: dict[int, int] = field(default_factory=dict)
    both_days: list[date] = field(default_factory=list)   # 일과 요일이 동시에 맞은 날
    weekday_counts: dict[int, int] = field(default_factory=dict)
    gaps: list[tuple[date, date, int]] = field(default_factory=list)

    @property
    def zero_months(self) -> list[int]:
        return [month for month in range(1, 13) if self.runs_per_month.get(month, 0) == 0]

    @property
    def longest_gap(self) -> tuple[date, date, int] | None:
        return max(self.gaps, key=lambda item: item[2]) if self.gaps else None

    def render_months(self) -> str:
        return " ".join(f"{MONTH_KO[m]}:{self.runs_per_month.get(m, 0)}" for m in range(1, 13))


def year_report(schedule: Schedule, year: int, tz: str) -> YearReport:
    report = YearReport(year=year, runs_per_month={m: 0 for m in range(1, 13)},
                        weekday_counts={d: 0 for d in range(7)})
    if not schedule.ok or schedule.special:
        return report
    day = date(year, 1, 1)
    last: date | None = None
    while day.year == year:
        runs = cronmod.runs_on_day(schedule, day, tz)
        if runs:
            report.days_with_runs.append(day)
            report.runs_per_month[day.month] += len(runs)
            report.total_runs += len(runs)
            report.weekday_counts[cronmod.cron_dow(day)] += len(runs)
            if schedule.or_days:
                dom_ok = day.day in schedule.dom.values
                dow_ok = cronmod.cron_dow(day) in schedule.dow.values
                if dom_ok and dow_ok:
                    report.both_days.append(day)
            if last is not None:
                gap = (day - last).days
                report.gaps.append((last, day, gap))
            last = day
        day += timedelta(days=1)
    return report


def next_run_year(schedule: Schedule, start: date, tz: str, max_years: int = 12) -> int | None:
    if not schedule.ok or schedule.special:
        return None
    from datetime import datetime, time
    after = datetime.combine(start, time(0, 0))
    found = cronmod.next_runs(schedule, after, 1, tz, horizon_days=366 * max_years)
    return found[0].year if found else None


def longest_gap(schedule: Schedule, start: date, days: int, tz: str) -> tuple[date, date, int] | None:
    """`days` 동안 가장 긴 '안 도는' 구간 — 달력에서 빈 칸이 얼마나 벌어지는지."""
    if not schedule.ok or schedule.special:
        return None
    from datetime import datetime, time
    end = start + timedelta(days=days)
    moments = cronmod.runs_between(schedule, datetime.combine(start, time(0, 0)),
                                   datetime.combine(end, time(23, 59)), tz)
    if len(moments) < 2:
        return None
    gaps = []
    for before, after in zip(moments, moments[1:]):
        gaps.append((before.date(), after.date(), (after.date() - before.date()).days))
    return max(gaps, key=lambda item: item[2])


def month_grid(report: YearReport) -> str:
    """월별 실행일 수를 한 줄 막대로 (터미널용)."""
    peak = max(report.runs_per_month.values() or [1]) or 1
    out = []
    for month in range(1, 13):
        count = report.runs_per_month.get(month, 0)
        width = int(round(12 * count / peak))
        out.append(f"{MONTH_KO[month - 1]:>4} {'█' * width}{'·' * (12 - width)} {count}")
    return "\n".join(out)
