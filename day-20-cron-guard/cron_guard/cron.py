"""cron 표현 하나를 읽고, 언제 도는지 센다.

읽는 규칙은 Vixie cron(`man 5 crontab`)과 POSIX 를 따른다.
  1. 다섯 칸: 분·시·일·월·요일. 이름(MON, JAN)과 범위·목록·간격을 받는다.
  2. 일(day-of-month)과 요일(day-of-week)이 **둘 다** 제한되면 AND 가 아니라 **OR** 다.
     (`0 0 1 * 1` = 매월 1일 **또는** 매주 월요일)
  3. 한 칸이 `*` 로 시작하면 '제한되지 않음'으로 본다 — `*/2` 도 여기에 든다.
  4. `7` 은 일요일(0)과 같다. 초 칸(6번째)은 cron 이 아니라 Quartz 다.

시간대는 zoneinfo 로 계산한다. 서머타임으로 **없는 시각**(봄에 2:30)은 건너뛰고,
**겹치는 시각**(가을에 1:30)은 한 번만 센다. 이 선택은 cron 구현체마다 다르므로
`dst-gap`·`dst-fold` 규칙이 그 사실을 따로 알린다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .model import Field, Issue, Schedule

MINUTE = ("minute", 0, 59)
HOUR = ("hour", 0, 23)
DOM = ("dom", 1, 31)
MONTH = ("month", 1, 12)
DOW = ("dow", 0, 7)

FIELD_NAMES = {
    "minute": "분", "hour": "시", "dom": "일", "month": "월", "dow": "요일",
}

MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
DOW_NAMES = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
DOW_KO = ["일", "월", "화", "수", "목", "금", "토"]

MACROS = {
    "yearly": "0 0 1 1 *",
    "annually": "0 0 1 1 *",
    "monthly": "0 0 1 * *",
    "weekly": "0 0 * * 0",
    "daily": "0 0 * * *",
    "midnight": "0 0 * * *",
    "hourly": "0 * * * *",
}
MACRO_KO = {
    "yearly": "매년 1월 1일 00:00", "annually": "매년 1월 1일 00:00",
    "monthly": "매월 1일 00:00", "weekly": "매주 일요일 00:00",
    "daily": "매일 00:00", "midnight": "매일 00:00", "hourly": "매시 정각",
}


def _bound(spec: tuple[str, int, int]) -> tuple[str, int, int]:
    return spec


def _names(name: str) -> dict[str, int]:
    if name == "month":
        return MONTH_NAMES
    if name == "dow":
        return DOW_NAMES
    return {}


def _number(token: str, name: str) -> int | None:
    token = token.strip().lower()
    if token.isdigit():
        return int(token)
    return _names(name).get(token)


def parse_field(text: str, spec: tuple[str, int, int]) -> tuple[Field | None, list[Issue]]:
    name, low, high = spec
    issues: list[Issue] = []
    raw = text.strip()
    if not raw:
        issues.append(Issue("empty-field", f"{FIELD_NAMES[name]} 칸이 비어 있습니다", name))
        return None, issues
    star = raw.startswith("*")
    values: set[int] = set()

    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            issues.append(Issue("empty-item", f"{FIELD_NAMES[name]} 칸에 빈 항목이 있습니다 ({raw})", name, raw))
            continue
        if piece in {"?", "L", "W"} or "#" in piece or piece.upper().startswith("L"):
            issues.append(Issue("quartz-token",
                                f"{FIELD_NAMES[name]} 칸의 `{piece}` 는 Quartz 문법입니다 — cron 은 모릅니다",
                                name, piece))
            continue
        base, slash, step_text = piece.partition("/")
        step: int | None = None
        if slash:
            if not step_text.strip().isdigit() or int(step_text) <= 0:
                issues.append(Issue("bad-step", f"{FIELD_NAMES[name]} 칸의 간격 `{piece}` 이 올바르지 않습니다",
                                    name, piece))
                continue
            step = int(step_text)

        base = base.strip()
        if base == "*":
            start, end = low, high
        elif "-" in base:
            left, _, right = base.partition("-")
            start, end = _number(left, name), _number(right, name)
            if start is None or end is None:
                issues.append(Issue("bad-value", f"{FIELD_NAMES[name]} 칸의 `{piece}` 에서 값을 읽지 못했습니다",
                                    name, piece))
                continue
            if start > end:
                issues.append(Issue("reversed-range",
                                    f"{FIELD_NAMES[name]} 칸의 범위 `{base}` 가 거꾸로입니다 ({start}>{end})",
                                    name, piece))
                continue
        else:
            single = _number(base, name)
            if single is None:
                issues.append(Issue("bad-value", f"{FIELD_NAMES[name]} 칸의 `{base}` 는 값이 아닙니다",
                                    name, piece))
                continue
            start = end = single
            if step is not None:
                end = high

        if start < low or end > high:
            shown_high = 7 if name == "dow" else high
            issues.append(Issue("bad-value",
                                f"{FIELD_NAMES[name]} 칸의 `{piece}` 가 범위를 벗어났습니다 "
                                f"({low}~{shown_high})", name, piece))
            continue

        stride = step or 1
        for value in range(start, end + 1, stride):
            if name == "dow" and value == 7:
                values.add(0)
            else:
                values.add(value)

    if not values and not issues:
        issues.append(Issue("empty-field", f"{FIELD_NAMES[name]} 칸에 쓸 수 있는 값이 없습니다", name, raw))
    effective_high = 6 if name == "dow" else high
    return Field(name=name, raw=raw, values=frozenset(values), star=star, low=low if name != "dow" else 0,
                 high=effective_high), issues


def parse_expression(text: str, tz: str = "Asia/Seoul") -> Schedule:
    """표현 하나를 읽는다. 오류가 있어도 읽을 수 있는 데까지 읽어 둔다."""
    raw = (text or "").strip()
    schedule = Schedule(raw=raw, tz=tz)
    if not raw:
        schedule.issues.append(Issue("empty-expression", "표현이 비어 있습니다"))
        return schedule

    tokens = raw.split()
    head = tokens[0].lower()
    if head.startswith("@"):
        name = head[1:]
        if name == "reboot":
            schedule.special = "@reboot"
            return schedule
        if name in MACROS:
            expanded = parse_expression(MACROS[name], tz=tz)
            expanded.raw = raw
            expanded.macro = name
            return expanded
        schedule.issues.append(Issue("unknown-macro", f"`@{name}` 는 cron 의 매크로가 아닙니다",
                                     "macro", raw))
        return schedule

    if len(tokens) == 6:
        schedule.issues.append(Issue(
            "six-fields", "칸이 6개입니다 — cron 은 5칸이고, 6칸(초)은 Quartz 문법입니다", "fields", raw))
    elif len(tokens) == 7:
        schedule.issues.append(Issue(
            "six-fields", "칸이 7개입니다 — 초·연도까지 쓰는 Quartz 문법입니다 (cron 은 5칸)",
            "fields", raw))
    elif len(tokens) < 5:
        schedule.issues.append(Issue("too-few-fields",
                                     f"칸이 {len(tokens)}개뿐입니다 — 분·시·일·월·요일 5칸이 필요합니다",
                                     "fields", raw))
        return schedule
    elif len(tokens) > 5:
        schedule.issues.append(Issue("too-many-fields",
                                     f"칸이 {len(tokens)}개입니다 — 표현은 5칸이어야 합니다", "fields", raw))

    specs = [MINUTE, HOUR, DOM, MONTH, DOW]
    parsed: list[Field | None] = []
    for token, spec in zip(tokens[:5], specs):
        field, issues = parse_field(token, spec)
        parsed.append(field)
        schedule.issues.extend(issues)
    schedule.minute, schedule.hour, schedule.dom, schedule.month, schedule.dow = parsed
    return schedule


def times_of_day(schedule: Schedule) -> list[tuple[int, int]]:
    if not schedule.ok or schedule.special:
        return []
    hours = schedule.hour.sorted() if schedule.hour else []
    minutes = schedule.minute.sorted() if schedule.minute else []
    return [(hour, minute) for hour in hours for minute in minutes]


def cron_dow(day: date) -> int:
    """파이썬 weekday(월=0) → cron 요일(일=0)."""
    return (day.weekday() + 1) % 7


def day_matches(schedule: Schedule, day: date) -> bool:
    if not schedule.ok or schedule.special:
        return False
    if schedule.month and day.month not in schedule.month.values:
        return False
    dom_ok = day.day in (schedule.dom.values if schedule.dom else set())
    dow_ok = cron_dow(day) in (schedule.dow.values if schedule.dow else set())
    if schedule.or_days:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def has_dst(tz: str) -> bool:
    """이 시간대에 서머타임이 있나."""
    try:
        zone = ZoneInfo(tz)
    except Exception:
        return False
    return datetime(2027, 1, 15, tzinfo=zone).utcoffset() != datetime(2027, 7, 15, tzinfo=zone).utcoffset()


def _exists_local(naive: datetime, zone: ZoneInfo) -> bool:
    """서머타임으로 사라진 시각인가 (벽시계 → UTC → 벽시계 왕복이 다르면 없는 시각)."""
    aware = naive.replace(tzinfo=zone, fold=0)
    roundtrip = aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    return roundtrip == naive


def _is_fold(naive: datetime, zone: ZoneInfo) -> bool:
    first = naive.replace(tzinfo=zone, fold=0).utcoffset()
    second = naive.replace(tzinfo=zone, fold=1).utcoffset()
    return first != second


def runs_on_day(schedule: Schedule, day: date, tz: str) -> list[datetime]:
    if not day_matches(schedule, day):
        return []
    zone = ZoneInfo(tz)
    out = []
    for hour, minute in times_of_day(schedule):
        naive = datetime(day.year, day.month, day.day, hour, minute)
        if not _exists_local(naive, zone):
            continue
        out.append(naive.replace(tzinfo=zone, fold=0))
    return out


def runs_between(schedule: Schedule, start: datetime, end: datetime, tz: str) -> list[datetime]:
    zone = ZoneInfo(tz)
    start = start.astimezone(zone) if start.tzinfo else start.replace(tzinfo=zone)
    end = end.astimezone(zone) if end.tzinfo else end.replace(tzinfo=zone)
    out: list[datetime] = []
    day = start.date()
    while day <= end.date():
        for moment in runs_on_day(schedule, day, tz):
            if start <= moment <= end:
                out.append(moment)
        day += timedelta(days=1)
    return out


def next_runs(schedule: Schedule, after: datetime | None, count: int, tz: str,
              horizon_days: int = 366 * 9) -> list[datetime]:
    """`after` 다음부터 `count` 번. `horizon_days` 안에 없으면 있는 만큼만 돌려준다."""
    if not schedule.ok or schedule.special:
        return []
    zone = ZoneInfo(tz)
    if after is None:
        after = datetime.now(zone)
    after = after.astimezone(zone) if after.tzinfo else after.replace(tzinfo=zone)
    out: list[datetime] = []
    day = after.date()
    limit = day + timedelta(days=horizon_days)
    while day <= limit and len(out) < count:
        for moment in runs_on_day(schedule, day, tz):
            if moment > after:
                out.append(moment)
                if len(out) >= count:
                    break
        day += timedelta(days=1)
    return out


def first_next(schedule: Schedule, after: datetime, tz: str) -> datetime | None:
    found = next_runs(schedule, after, 1, tz)
    return found[0] if found else None


def year_days(schedule: Schedule, year: int) -> dict[int, int]:
    """그 해의 {월: 실행일 수}."""
    counts: dict[int, int] = {}
    day = date(year, 1, 1)
    while day.year == year:
        if day_matches(schedule, day):
            counts[day.month] = counts.get(day.month, 0) + 1
        day += timedelta(days=1)
    return counts


def year_run_count(schedule: Schedule, year: int, tz: str) -> int:
    total = 0
    day = date(year, 1, 1)
    while day.year == year:
        total += len(runs_on_day(schedule, day, tz))
        day += timedelta(days=1)
    return total


def years_until_next(schedule: Schedule, start: datetime, tz: str, max_years: int = 12) -> int | None:
    """다음 실행까지 몇 년인가 (연 단위). 없으면 None. 4년·8년 주기를 구분하려고 쓴다."""
    if not schedule.ok or schedule.special:
        return None
    found = next_runs(schedule, start, 1, tz, horizon_days=366 * max_years)
    if not found:
        return None
    return found[0].year - start.year


# ------------------------------------------------------------------ 사람의 말로
def _compress(values: list[int], names: dict[int, str] | None = None) -> str:
    names = names or {}
    parts: list[str] = []
    index = 0
    while index < len(values):
        end = index
        while end + 1 < len(values) and values[end + 1] == values[end] + 1:
            end += 1
        if end - index >= 2:
            parts.append(f"{names.get(values[index], values[index])}~{names.get(values[end], values[end])}")
        else:
            parts.extend(str(names.get(value, value)) for value in values[index:end + 1])
        index = end + 1
    return "·".join(parts)


def _step(values: list[int]) -> int | None:
    """0 에서 시작해 같은 간격으로 끝까지 가면 그 간격 (예: */20 → 20)."""
    if len(values) < 3 or values[0] != 0:
        return None
    diffs = {b - a for a, b in zip(values, values[1:])}
    if len(diffs) == 1:
        step = diffs.pop()
        return step if step > 1 else None
    return None


def _time_text(schedule: Schedule) -> str:
    assert schedule.minute and schedule.hour
    minutes, hours = schedule.minute.sorted(), schedule.hour.sorted()
    if len(minutes) == 60 and len(hours) == 24:
        return "매분"
    if minutes == [0] and len(hours) == 24:
        return "매시 정각"
    if minutes == [0]:
        step = _step(hours)
        if step and len(hours) * step == 24:
            return f"매 {step}시간 정각"
    if len(hours) == 24:
        if len(minutes) == 1:
            return f"매시 {minutes[0]:02d}분"
        step = _step(minutes)
        if step and len(minutes) * step == 60:
            return f"매 {step}분"
        if len(minutes) <= 12:
            return "매시 " + _compress(minutes) + "분"
        return f"매시 {len(minutes)}개 분"
    if len(minutes) == 60 and len(hours) == 1:
        return f"{hours[0]:02d}시 매분"
    if minutes == [0]:
        if len(hours) == 1:
            return f"{hours[0]:02d}:00"
        if len(hours) <= 6:
            return ", ".join(f"{h:02d}:00" for h in hours)
        return f"{len(hours)}개 시각(정각)"
    pairs = [(h, m) for h in hours for m in minutes]
    if len(pairs) <= 6:
        return ", ".join(f"{h:02d}:{m:02d}" for h, m in pairs)
    return f"{len(pairs)}개 시각"


def _day_text(schedule: Schedule) -> str:
    month = schedule.month
    dom, dow = schedule.dom, schedule.dow
    assert month and dom and dow
    month_part = ""
    if not month.is_full:
        month_part = _compress(month.sorted(), {i: i for i in range(1, 13)}) + "월"
    dom_part = ""
    if not dom.star:
        dom_part = "매월 " + _compress(dom.sorted()) + "일"
    dow_part = ""
    if not dow.star:
        dow_part = "매주 " + _compress(dow.sorted(), {i: DOW_KO[i] + "요일" for i in range(7)})
    if schedule.or_days:
        body = f"{dom_part} 또는 {dow_part}"
    elif dom_part:
        body = dom_part
    elif dow_part:
        body = dow_part
    else:
        body = "매일"
    if month_part:
        body = f"{month_part} {body.replace('매월 ', '')}"
    return body


def describe(schedule: Schedule) -> str:
    if schedule.special:
        return "@reboot — 부팅할 때 한 번 (주기가 아님)"
    if schedule.issues and not schedule.ok:
        first = schedule.issues[0]
        return f"읽지 못함 — {first.message}"
    if schedule.macro:
        return MACRO_KO.get(schedule.macro, schedule.macro)
    return f"{_day_text(schedule)} {_time_text(schedule)}"


def field_text(schedule: Schedule) -> str:
    return schedule.normalized()


def to_utc_expression(schedule: Schedule, tz: str) -> str | None:
    """같은 순간을 UTC 로 적은 표현 (표현이 매일 같은 시각일 때만 뜻이 있다)."""
    if not schedule.ok or schedule.special:
        return None
    minutes, hours = schedule.minute.sorted(), schedule.hour.sorted()
    if not (len(minutes) == 1 and len(hours) == 1):
        return None
    if not (schedule.dom.star and schedule.dow.star):
        return None
    zone = ZoneInfo(tz)
    probe = datetime(2026, 1, 15, hours[0], minutes[0], tzinfo=zone)
    utc = probe.astimezone(timezone.utc)
    return f"{utc.minute} {utc.hour} * * *"


def local_time_of(expression: str, tz: str, day: date | None = None) -> str:
    """UTC 표현이 그 지역에서 몇 시인지 (대표 하루로)."""
    schedule = parse_expression(expression, tz="UTC")
    if not schedule.ok:
        return "—"
    day = day or date(2026, 1, 15)
    zone = ZoneInfo(tz)
    moments = []
    for hour, minute in times_of_day(schedule)[:4]:
        moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
        moments.append(moment.astimezone(zone).strftime("%H:%M"))
    return "·".join(moments)


@dataclass
class DaySpan:
    day: date
    count: int

    @property
    def label(self) -> str:
        return self.day.isoformat()
