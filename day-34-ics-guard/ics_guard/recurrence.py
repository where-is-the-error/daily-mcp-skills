"""RFC 5545 RRULE 반복 엔진 — 직접 구현.

반복은 **현지 벽시계**에서 센다: DTSTART 가 09:00 (America/New_York) 이면 서머타임이
끼어도 매회 09:00 현지 시각이고, UTC 순간은 13:00Z ↔ 14:00Z 로 움직인다.
FREQ(YEARLY…SECONDLY)·INTERVAL·COUNT·UNTIL·BY*(MONTH·WEEKNO·YEARDAY·MONTHDAY·DAY·
HOUR·MINUTE·SECOND·SETPOS)·WKST 를 다루고, 기간 순회 횟수를 상한으로 묶는다.
"""

from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from .values import RRule, WEEKDAY_INDEX

MAX_PERIODS_DEFAULT = 200_000


@dataclass
class RuleExpansion:
    occurrences: list[datetime] = field(default_factory=list)
    truncated: bool = False
    hit_period_cap: bool = False
    unsynced: bool = False
    first_candidate: datetime | None = None
    periods: int = 0


def wall_to_utc_naive(naive: datetime, tz) -> datetime:
    return naive.replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)


def _days_in_month(y: int, m: int) -> int:
    return _cal.monthrange(y, m)[1]


def _resolve_monthday(y: int, m: int, n: int) -> int | None:
    dim = _days_in_month(y, m)
    d = n if n > 0 else dim + n + 1
    return d if 1 <= d <= dim else None


def _resolve_yearday(y: int, n: int) -> date | None:
    diy = 366 if _cal.isleap(y) else 365
    d = n if n > 0 else diy + n + 1
    if not 1 <= d <= diy:
        return None
    return date(y, 1, 1) + timedelta(days=d - 1)


def _weekday_dates_in_month(y: int, m: int, wd: int) -> list[date]:
    out: list[date] = []
    for d in range(1, _days_in_month(y, m) + 1):
        day = date(y, m, d)
        if day.weekday() == wd:
            out.append(day)
    return out


def _nth_matching(days: list[date], n: int) -> date | None:
    if not days:
        return None
    try:
        return days[n - 1] if n > 0 else days[n]
    except IndexError:
        return None


def _week_map(year: int, wkst: int) -> dict[int, date]:
    """RFC 5545 주 번호: 한 해의 첫 주는 4일 이상을 포함하는 첫 주(시작 요일 WKST)."""
    jan1 = date(year, 1, 1)
    offset = (jan1.weekday() - wkst) % 7
    start = jan1 - timedelta(days=offset)
    if 7 - offset < 4:
        start += timedelta(days=7)
    weeks: dict[int, date] = {}
    n = 1
    while True:
        s = start + timedelta(days=7 * (n - 1))
        if (s + timedelta(days=3)).year != year:
            break
        weeks[n] = s
        n += 1
        if n > 60:
            break
    return weeks


def _resolve_week(year: int, wn: int, wkst: int) -> date | None:
    weeks = _week_map(year, wkst)
    total = len(weeks)
    if total == 0:
        return None
    idx = wn if wn > 0 else total + wn + 1
    return weeks.get(idx)


def _expand_times(dates: list[date], rule: RRule, dtstart: datetime) -> list[datetime]:
    hours = sorted(set(rule.byhour)) if rule.byhour else [dtstart.hour]
    minutes = sorted(set(rule.byminute)) if rule.byminute else [dtstart.minute]
    seconds = sorted({min(s, 59) for s in rule.bysecond}) if rule.bysecond else [dtstart.second]
    out: list[datetime] = []
    for d in dates:
        for h in hours:
            for mi in minutes:
                for s in seconds:
                    out.append(datetime(d.year, d.month, d.day, h, mi, s))
    return out


def _apply_setpos(cands: list[datetime], rule: RRule) -> list[datetime]:
    cands = sorted(set(cands))
    if not rule.bysetpos:
        return cands
    picked: list[datetime] = []
    n = len(cands)
    for pos in rule.bysetpos:
        idx = pos - 1 if pos > 0 else n + pos
        if 0 <= idx < n:
            picked.append(cands[idx])
    return sorted(set(picked))


def _day_ok(d: date, rule: RRule) -> bool:
    if rule.bymonth and d.month not in rule.bymonth:
        return False
    if rule.bymonthday:
        dim = _days_in_month(d.year, d.month)
        resolved = {(_resolve_monthday(d.year, d.month, n) or 0) for n in rule.bymonthday}
        if d.day not in resolved:
            return False
    if rule.byday:
        wds = {WEEKDAY_INDEX[wd] for n, wd in rule.byday if n is None}
        if wds and d.weekday() not in wds:
            return False
    if rule.byyearday:
        days = {_resolve_yearday(d.year, n) for n in rule.byyearday}
        if d not in days:
            return False
    return True


def _yearly_dates(y: int, rule: RRule, dtstart: datetime) -> list[date]:
    months_filter = set(rule.bymonth) if rule.bymonth else None
    out: set[date] = set()
    wkst = WEEKDAY_INDEX[rule.wkst]
    if rule.byyearday:
        for n in rule.byyearday:
            d = _resolve_yearday(y, n)
            if d and (not months_filter or d.month in months_filter):
                out.add(d)
    elif rule.byweekno:
        wds = [WEEKDAY_INDEX[wd] for n, wd in rule.byday if n is None] or [dtstart.weekday()]
        for wn in rule.byweekno:
            ws = _resolve_week(y, wn, wkst)
            if ws is None:
                continue
            for wd in wds:
                d = ws + timedelta(days=(wd - wkst) % 7)
                if months_filter and d.month not in months_filter:
                    continue
                out.add(d)
    else:
        if rule.bymonthday:
            # YEARLY 에 BYMONTH 없이 BYMONTHDAY — 해 전체의 그 날(1~12월)로 펼쳐진다
            months = sorted(months_filter) if months_filter else list(range(1, 13))
            for m in months:
                days = [d for d in (_resolve_monthday(y, m, n) for n in rule.bymonthday) if d]
                if rule.byday:
                    wds = {WEEKDAY_INDEX[wd] for n, wd in rule.byday if n is None}
                    days = [d for d in days if date(y, m, d).weekday() in wds]
                for d in days:
                    out.add(date(y, m, d))
        elif rule.byday:
            for n, wd in rule.byday:
                wd_idx = WEEKDAY_INDEX[wd]
                if months_filter:
                    for m in sorted(months_filter):
                        matching = _weekday_dates_in_month(y, m, wd_idx)
                        if n is None:
                            out.update(matching)
                        else:
                            d = _nth_matching(matching, n)
                            if d:
                                out.add(d)
                else:  # 연 단위 숫자/요일
                    matching = [date(y, 1, 1) + timedelta(days=i) for i in range(366)
                                if (date(y, 1, 1) + timedelta(days=i)).year == y
                                and (date(y, 1, 1) + timedelta(days=i)).weekday() == wd_idx]
                    if n is None:
                        out.update(matching)
                    else:
                        d = _nth_matching(matching, n)
                        if d:
                            out.add(d)
        else:
            months = sorted(months_filter) if months_filter else [dtstart.month]
            for m in months:
                d = _resolve_monthday(y, m, dtstart.day)
                if d:
                    out.add(date(y, m, d))
    return sorted(out)


def _monthly_dates(y: int, m: int, rule: RRule, dtstart: datetime) -> list[date]:
    if rule.bymonth and m not in rule.bymonth:
        return []
    out: set[date] = set()
    if rule.bymonthday:
        days = [d for d in (_resolve_monthday(y, m, n) for n in rule.bymonthday) if d]
        if rule.byday:
            wds = {WEEKDAY_INDEX[wd] for n, wd in rule.byday if n is None}
            days = [d for d in days if date(y, m, d).weekday() in wds]
        for d in days:
            out.add(date(y, m, d))
    elif rule.byday:
        for n, wd in rule.byday:
            matching = _weekday_dates_in_month(y, m, WEEKDAY_INDEX[wd])
            if n is None:
                out.update(matching)
            else:
                d = _nth_matching(matching, n)
                if d:
                    out.add(d)
    else:
        d = _resolve_monthday(y, m, dtstart.day)
        if d:
            out.add(date(y, m, d))
    return sorted(out)


def _weekly_dates(week_start: date, rule: RRule, dtstart: datetime) -> list[date]:
    wkst = WEEKDAY_INDEX[rule.wkst]
    wds = sorted({WEEKDAY_INDEX[wd] for n, wd in rule.byday}) if rule.byday else [dtstart.weekday()]
    out: list[date] = []
    for wd in wds:
        d = week_start + timedelta(days=(wd - wkst) % 7)
        if _day_ok(d, rule):
            out.append(d)
    return sorted(set(out))


def _period_anchor(freq: str, dtstart: datetime, k: int, interval: int) -> datetime:
    if freq == "YEARLY":
        return datetime(dtstart.year + k * interval, dtstart.month, 1)
    if freq == "MONTHLY":
        idx = (dtstart.year * 12 + dtstart.month - 1) + k * interval
        return datetime(idx // 12, idx % 12 + 1, 1)
    if freq == "WEEKLY":
        wkst = WEEKDAY_INDEX["MO"]
        return dtstart - timedelta(days=(dtstart.weekday() - wkst) % 7) + timedelta(weeks=k * interval)
    if freq == "DAILY":
        return dtstart + timedelta(days=k * interval)
    if freq == "HOURLY":
        return dtstart + timedelta(hours=k * interval)
    if freq == "MINUTELY":
        return dtstart + timedelta(minutes=k * interval)
    return dtstart + timedelta(seconds=k * interval)


def _period_candidates(freq: str, dtstart: datetime, k: int, rule: RRule) -> list[datetime]:
    interval = rule.interval
    if freq == "YEARLY":
        y = dtstart.year + k * interval
        return _expand_times(_yearly_dates(y, rule, dtstart), rule, dtstart)
    if freq == "MONTHLY":
        idx = (dtstart.year * 12 + dtstart.month - 1) + k * interval
        y, m = idx // 12, idx % 12 + 1
        return _expand_times(_monthly_dates(y, m, rule, dtstart), rule, dtstart)
    if freq == "WEEKLY":
        wkst = WEEKDAY_INDEX[rule.wkst]
        ws = dtstart.date() - timedelta(days=(dtstart.weekday() - wkst) % 7) + timedelta(weeks=k * interval)
        return _expand_times(_weekly_dates(ws, rule, dtstart), rule, dtstart)
    if freq == "DAILY":
        d = dtstart.date() + timedelta(days=k * interval)
        if not _day_ok(d, rule):
            return []
        return _expand_times([d], rule, dtstart)
    if freq == "HOURLY":
        base = dtstart + timedelta(hours=k * interval)
        if not _day_ok(base.date(), rule):
            return []
        if rule.byhour and base.hour not in rule.byhour:
            return []
        minutes = sorted(set(rule.byminute)) if rule.byminute else [dtstart.minute]
        seconds = sorted({min(s, 59) for s in rule.bysecond}) if rule.bysecond else [dtstart.second]
        hour_base = base.replace(minute=0, second=0)
        return [hour_base.replace(minute=mi, second=s) for mi in minutes for s in seconds]
    if freq == "MINUTELY":
        base = dtstart + timedelta(minutes=k * interval)
        if not _day_ok(base.date(), rule):
            return []
        if rule.byhour and base.hour not in rule.byhour:
            return []
        if rule.byminute and base.minute not in rule.byminute:
            return []
        seconds = sorted({min(s, 59) for s in rule.bysecond}) if rule.bysecond else [dtstart.second]
        minute_base = base.replace(second=0)
        return [minute_base.replace(second=s) for s in seconds]
    # SECONDLY
    base = dtstart + timedelta(seconds=k * interval)
    if not _day_ok(base.date(), rule):
        return []
    if rule.byhour and base.hour not in rule.byhour:
        return []
    if rule.byminute and base.minute not in rule.byminute:
        return []
    if rule.bysecond and base.second not in {min(s, 59) for s in rule.bysecond}:
        return []
    return [base]


def _first_period(freq: str, dtstart: datetime, interval: int, start_from: datetime | None) -> int:
    """COUNT 가 없을 때 start_from 이전 기간을 건너뛰기 위한 k (근사 아님 — 하한 계산)."""
    if start_from is None or start_from <= dtstart:
        return 0
    delta = start_from - dtstart
    if freq == "YEARLY":
        return max(0, (start_from.year - dtstart.year) // interval - 1)
    if freq == "MONTHLY":
        months = (start_from.year * 12 + start_from.month) - (dtstart.year * 12 + dtstart.month)
        return max(0, months // interval - 1)
    if freq == "WEEKLY":
        return max(0, (delta.days // 7) // interval - 1)
    if freq == "DAILY":
        return max(0, (delta.days // interval) - 1)
    if freq == "HOURLY":
        return max(0, int(delta.total_seconds() // 3600) // interval - 1)
    if freq == "MINUTELY":
        return max(0, int(delta.total_seconds() // 60) // interval - 1)
    return max(0, int(delta.total_seconds()) // interval - 1)


def expand_rule(dtstart: datetime, rule: RRule, *, tz=None,
                stop_after: datetime | None = None, max_results: int | None = None,
                max_periods: int = MAX_PERIODS_DEFAULT,
                start_from: datetime | None = None) -> RuleExpansion:
    """RRULE 하나를 펼친다. 반환하는 occurrences 는 현지 벽시계 naive 오름차순.

    start_from 을 주면(COUNT 가 없을 때) 그 앞 기간은 건너뛴다 — 긴 창 펼침을 빠르게.
    """
    out = RuleExpansion()
    if rule.freq is None or rule.fatal:
        return out
    freq = rule.freq
    until = rule.until
    until_utc: datetime | None = None
    until_naive: datetime | None = None
    if until is not None:
        if until.is_date:
            d = until.value
            until_naive = datetime(d.year, d.month, d.day, 23, 59, 59)  # type: ignore[union-attr]
        elif until.is_utc:
            if tz is not None:
                until_utc = until.naive
            else:
                until_naive = until.naive
        else:
            until_naive = until.naive

    count = rule.count
    collected: list[datetime] = []
    first_candidate: datetime | None = None
    bound = stop_after if stop_after is not None else until_naive
    stop_flag = False
    k = 0
    fast_forwarded = count is None and start_from is not None and start_from > dtstart
    if fast_forwarded:
        k = _first_period(freq, dtstart, rule.interval, start_from)
    while k < max_periods and not stop_flag:
        try:
            anchor = _period_anchor(freq, dtstart, k, rule.interval)
        except (ValueError, OverflowError):
            break
        # 종료 상한: 기간 시작이 상한을 넘으면 더 볼 필요 없다
        if bound is not None and anchor > bound + timedelta(days=2):
            break
        if until_utc is not None and anchor > until_utc + timedelta(days=2):
            break
        cands = _apply_setpos(_period_candidates(freq, dtstart, k, rule), rule)
        out.periods = k + 1
        for cand in cands:
            if cand < dtstart:
                continue
            if first_candidate is None:
                first_candidate = cand
            if until_naive is not None and cand > until_naive:
                stop_flag = True
                break
            if until_utc is not None and tz is not None and wall_to_utc_naive(cand, tz) > until_utc:
                stop_flag = True
                break
            if stop_after is not None and cand > stop_after:
                stop_flag = True
                break
            collected.append(cand)
            if count is not None and len(collected) >= count:
                stop_flag = True
                break
            if max_results is not None and len(collected) >= max_results:
                out.truncated = True
                stop_flag = True
                break
        k += 1
    else:
        if k >= max_periods and not stop_flag:
            out.hit_period_cap = True
            out.truncated = True

    out.first_candidate = first_candidate
    if first_candidate is None:
        out.occurrences = []
        return out
    if first_candidate != dtstart and first_candidate > dtstart and not fast_forwarded:
        # 규칙과 DTSTART 가 안 맞음 — RFC 상 DTSTART 가 첫 인스턴스
        out.unsynced = True
        occurrences = [dtstart, *collected]
    else:
        occurrences = collected
    if rule.count is not None:
        occurrences = occurrences[: rule.count]
    if stop_after is not None:
        occurrences = [c for c in occurrences if c <= stop_after]
    out.occurrences = occurrences
    return out
