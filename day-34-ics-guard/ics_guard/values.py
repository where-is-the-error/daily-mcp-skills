"""RFC 5545 값 읽기 — DATE / DATE-TIME / DURATION / RRULE.

값이 규격에 맞는지 보고, 안 맞으면 예외 대신 이슈 코드로 돌려준다.
규칙(RRULE)은 문법과 조합 제약(BYDAY 숫자 접두사·UNTIL UTC 등)을 여기서 검사한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time

WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
WEEKDAY_INDEX = {w: i for i, w in enumerate(WEEKDAYS)}
FREQS = ("SECONDLY", "MINUTELY", "HOURLY", "DAILY", "WEEKLY", "MONTHLY", "YEARLY")

_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_DATETIME_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z?)$")
_DURATION_RE = re.compile(
    r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")
_BYDAY_RE = re.compile(r"^([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)$")


# ------------------------------------------------------------------ date/time

@dataclass(frozen=True)
class CalTime:
    """날짜(DATE) 또는 벽시계 DATE-TIME. aware 변환은 시간대 해석기가 한다."""

    value: datetime | date
    is_date: bool
    is_utc: bool = False
    tzid: str | None = None
    raw: str = ""

    @property
    def naive(self) -> datetime:
        if self.is_date:
            d = self.value  # type: ignore[assignment]
            return datetime(d.year, d.month, d.day)
        return self.value  # type: ignore[return-value]

    @property
    def aware(self) -> bool:
        return (not self.is_date) and (self.is_utc or self.tzid is not None)

    def iso(self) -> str:
        if self.is_date:
            return self.value.isoformat()  # type: ignore[union-attr]
        base = self.value.strftime("%Y-%m-%dT%H:%M:%S")  # type: ignore[union-attr]
        if self.is_utc:
            return base + "Z"
        return base

    def with_tz_suffix(self) -> str:
        base = self.iso()
        if self.tzid and not self.is_utc:
            return f"{base} [{self.tzid}]"
        return base


def parse_cal_time(value: str, tzid: str | None = None,
                   param_names: set[str] | None = None) -> tuple[CalTime | None, list[tuple[str, str]]]:
    """DATE/DATE-TIME 하나와 파라미터(TZID·VALUE)를 읽는다. (결과, 이슈 목록)."""
    issues: list[tuple[str, str]] = []
    v = value.strip()
    tzid = tzid or None
    m_date = _DATE_RE.match(v)
    if m_date:
        if tzid:
            issues.append(("tzid-on-date", f"TZID={tzid}"))
        try:
            y, mo, d = (int(x) for x in m_date.groups())
            day = date(y, mo, d)
        except ValueError as exc:
            issues.append(("datetime-value-invalid", f"{v}: {exc}"))
            return None, issues
        return CalTime(value=day, is_date=True, is_utc=False, tzid=None, raw=v), issues
    m_dt = _DATETIME_RE.match(v)
    if m_dt:
        y, mo, d, hh, mm, ss, z = m_dt.groups()
        try:
            second = int(ss)
            if second == 60:  # 윤초 — 계산은 59초로
                second = 59
            dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), second)
        except ValueError as exc:
            issues.append(("datetime-value-invalid", f"{v}: {exc}"))
            return None, issues
        is_utc = z == "Z"
        if is_utc and tzid:
            issues.append(("tzid-with-z", f"TZID={tzid} + {v}"))
        return CalTime(value=dt, is_date=False, is_utc=is_utc, tzid=tzid, raw=v), issues
    issues.append(("datetime-format-invalid", v[:40]))
    return None, issues


# ------------------------------------------------------------------ duration

@dataclass(frozen=True)
class Duration:
    sign: int = 1
    weeks: int = 0
    days: int = 0
    hours: int = 0
    minutes: int = 0
    seconds: int = 0
    raw: str = ""

    def total_seconds(self) -> int:
        total = (self.weeks * 7 + self.days) * 86400 + self.hours * 3600 + self.minutes * 60 + self.seconds
        return self.sign * total

    @property
    def is_nominal_days(self) -> bool:
        """주/일 단위가 있으면 현지 달력 기준 '명목' 길이 — DST 를 넘으면 실제 초가 달라진다."""
        return (self.weeks > 0 or self.days > 0)

    @property
    def day_part(self) -> int:
        return self.sign * (self.weeks * 7 + self.days)

    @property
    def clock_seconds(self) -> int:
        return self.sign * (self.hours * 3600 + self.minutes * 60 + self.seconds)

    def iso(self) -> str:
        prefix = "-" if self.sign < 0 else ""
        out = prefix + "P"
        if self.weeks:
            out += f"{self.weeks}W"
        if self.days:
            out += f"{self.days}D"
        clock = ""
        if self.hours:
            clock += f"{self.hours}H"
        if self.minutes:
            clock += f"{self.minutes}M"
        if self.seconds:
            clock += f"{self.seconds}S"
        if clock:
            out += "T" + clock
        return out


def parse_duration(value: str) -> tuple[Duration | None, list[tuple[str, str]]]:
    v = value.strip()
    m = _DURATION_RE.match(v)
    if not m or v.endswith("P") or "T" in v and v.endswith("T"):
        return None, [("duration-format-invalid", v[:40])]
    sign, w, d, h, mi, s = m.groups()
    if all(x is None for x in (w, d, h, mi, s)):
        return None, [("duration-format-invalid", v[:40])]
    values = [int(x) if x else 0 for x in (w, d, h, mi, s)]
    dur = Duration(sign=-1 if sign == "-" else 1, weeks=values[0], days=values[1],
                   hours=values[2], minutes=values[3], seconds=values[4], raw=v)
    issues: list[tuple[str, str]] = []
    if "-" in v and dur.total_seconds() < 0:
        issues.append(("duration-negative", v))
    return dur, issues


# ------------------------------------------------------------------ RRULE

@dataclass
class RRuleIssue:
    code: str
    detail: str = ""


@dataclass
class RRule:
    raw: str = ""
    freq: str | None = None
    interval: int = 1
    count: int | None = None
    until: CalTime | None = None
    bysecond: list[int] = field(default_factory=list)
    byminute: list[int] = field(default_factory=list)
    byhour: list[int] = field(default_factory=list)
    byday: list[tuple[int | None, str]] = field(default_factory=list)
    bymonthday: list[int] = field(default_factory=list)
    byyearday: list[int] = field(default_factory=list)
    byweekno: list[int] = field(default_factory=list)
    bymonth: list[int] = field(default_factory=list)
    bysetpos: list[int] = field(default_factory=list)
    wkst: str = "MO"
    issues: list[RRuleIssue] = field(default_factory=list)

    @property
    def fatal(self) -> bool:
        """엔진이 이 규칙을 돌릴 수 있는가 — 문법·조합 제약 위반이 있으면 멈춘다."""
        return any(not i.code.startswith(("rrule-unknown-part", "rrule-duplicate-part")) for i in self.issues)

    @property
    def has_any_by(self) -> bool:
        return bool(self.bysecond or self.byminute or self.byhour or self.byday or self.bymonthday
                    or self.byyearday or self.byweekno or self.bymonth or self.bysetpos)

    def codes(self) -> list[str]:
        return [i.code for i in self.issues]

    def has(self, code: str) -> bool:
        return any(i.code == code for i in self.issues)


def _int_list(raw: str, key: str, lo: int, hi: int, allow_zero: bool, issues: list[RRuleIssue],
              code: str) -> list[int]:
    out: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not re.match(r"^[+-]?\d+$", part):
            issues.append(RRuleIssue(code, f"{key}={raw}"))
            return []
        n = int(part)
        if n == 0 and not allow_zero:
            issues.append(RRuleIssue(code, f"{key}=0"))
            return []
        if abs(n) < lo or abs(n) > hi:
            issues.append(RRuleIssue(code, f"{key}={n}"))
            return []
        out.append(n)
    if not out:
        issues.append(RRuleIssue(code, f"{key} 비어 있음"))
    return out


def parse_rrule(value: str) -> RRule:
    rule = RRule(raw=value.strip())
    issues: list[RRuleIssue] = []
    rule.issues = issues
    seen: set[str] = set()
    parts: dict[str, str] = {}
    for chunk in value.strip().split(";"):
        if not chunk:
            continue
        if "=" not in chunk:
            issues.append(RRuleIssue("rrule-syntax-invalid", chunk[:30]))
            continue
        key, val = chunk.split("=", 1)
        key = key.strip().upper()
        val = val.strip()
        if not key or not val:
            issues.append(RRuleIssue("rrule-syntax-invalid", chunk[:30]))
            continue
        if key in seen:
            issues.append(RRuleIssue("rrule-duplicate-part", key))
        seen.add(key)
        parts[key] = val

    freq_raw = parts.pop("FREQ", None)
    if not freq_raw:
        issues.append(RRuleIssue("rrule-freq-missing", "FREQ 없음"))
    elif freq_raw.upper() not in FREQS:
        issues.append(RRuleIssue("rrule-freq-invalid", freq_raw[:20]))
    else:
        rule.freq = freq_raw.upper()

    if "INTERVAL" in parts:
        raw = parts.pop("INTERVAL")
        if not re.match(r"^\d+$", raw) or int(raw) < 1:
            issues.append(RRuleIssue("rrule-interval-invalid", raw[:20]))
        else:
            rule.interval = int(raw)

    if "COUNT" in parts:
        raw = parts.pop("COUNT")
        if not re.match(r"^\d+$", raw) or int(raw) < 1:
            issues.append(RRuleIssue("rrule-count-invalid", raw[:20]))
        else:
            rule.count = int(raw)

    if "UNTIL" in parts:
        raw = parts.pop("UNTIL")
        until, until_issues = parse_cal_time(raw)
        for code, detail in until_issues:
            issues.append(RRuleIssue("rrule-until-invalid", f"{code}: {detail}"))
        if until is not None:
            rule.until = until

    if "COUNT" in seen and "UNTIL" in seen:
        issues.append(RRuleIssue("rrule-count-and-until", "COUNT 와 UNTIL 을 함께 쓸 수 없다"))

    if "BYSECOND" in parts:
        rule.bysecond = _int_list(parts.pop("BYSECOND"), "BYSECOND", 0, 60, True, issues, "rrule-bytime-invalid")
    if "BYMINUTE" in parts:
        rule.byminute = _int_list(parts.pop("BYMINUTE"), "BYMINUTE", 0, 59, True, issues, "rrule-bytime-invalid")
    if "BYHOUR" in parts:
        rule.byhour = _int_list(parts.pop("BYHOUR"), "BYHOUR", 0, 23, True, issues, "rrule-bytime-invalid")

    if "BYDAY" in parts:
        raw = parts.pop("BYDAY")
        days: list[tuple[int | None, str]] = []
        ok = True
        for token in raw.split(","):
            token = token.strip().upper()
            m = _BYDAY_RE.match(token)
            if not m or (m.group(1) and int(m.group(1)) == 0):
                issues.append(RRuleIssue("rrule-byday-invalid", token[:20]))
                ok = False
                break
            days.append((int(m.group(1)) if m.group(1) else None, m.group(2)))
        if ok and days:
            rule.byday = days
        elif not raw.strip():
            issues.append(RRuleIssue("rrule-byday-invalid", "비어 있음"))

    if "BYMONTHDAY" in parts:
        rule.bymonthday = _int_list(parts.pop("BYMONTHDAY"), "BYMONTHDAY", 1, 31, False, issues,
                                    "rrule-bymonthday-invalid")
    if "BYYEARDAY" in parts:
        rule.byyearday = _int_list(parts.pop("BYYEARDAY"), "BYYEARDAY", 1, 366, False, issues,
                                   "rrule-byyearday-invalid")
    if "BYWEEKNO" in parts:
        rule.byweekno = _int_list(parts.pop("BYWEEKNO"), "BYWEEKNO", 1, 53, False, issues,
                                  "rrule-byweekno-invalid")
    if "BYMONTH" in parts:
        rule.bymonth = _int_list(parts.pop("BYMONTH"), "BYMONTH", 1, 12, False, issues, "rrule-bymonth-invalid")
    if "BYSETPOS" in parts:
        rule.bysetpos = _int_list(parts.pop("BYSETPOS"), "BYSETPOS", 1, 366, False, issues,
                                  "rrule-bysetpos-invalid")
    if "WKST" in parts:
        raw = parts.pop("WKST").upper()
        if raw not in WEEKDAY_INDEX:
            issues.append(RRuleIssue("rrule-wkst-invalid", raw[:10]))
        else:
            rule.wkst = raw

    for key in parts:
        issues.append(RRuleIssue("rrule-unknown-part", key))

    _placement_checks(rule)
    return rule


def _placement_checks(rule: RRule) -> None:
    """FREQ 와 BY* 조합 제약."""
    freq = rule.freq
    issues = rule.issues
    if any(n is not None for n, _ in rule.byday):
        if freq and freq not in ("MONTHLY", "YEARLY"):
            issues.append(RRuleIssue("rrule-byday-number-invalid", f"{freq} 에 숫자 BYDAY"))
        elif freq == "YEARLY" and rule.byweekno:
            issues.append(RRuleIssue("rrule-byday-number-invalid", "YEARLY+BYWEEKNO 에 숫자 BYDAY"))
    if rule.bymonthday and freq == "WEEKLY":
        issues.append(RRuleIssue("rrule-bymonthday-with-weekly", "WEEKLY 에 BYMONTHDAY"))
    if rule.byyearday and freq in ("DAILY", "WEEKLY", "MONTHLY"):
        issues.append(RRuleIssue("rrule-byyearday-placement", f"{freq} 에 BYYEARDAY"))
    if rule.byweekno and freq and freq != "YEARLY":
        issues.append(RRuleIssue("rrule-byweekno-placement", f"{freq} 에 BYWEEKNO"))
    if rule.bysetpos and not any((rule.bysecond, rule.byminute, rule.byhour, rule.byday, rule.bymonthday,
                                  rule.byyearday, rule.byweekno, rule.bymonth)):
        issues.append(RRuleIssue("rrule-bysetpos-without-by", "BYSETPOS 만 있음"))


def check_until_against_dtstart(rule: RRule, dtstart: CalTime | None) -> list[RRuleIssue]:
    """UNTIL 이 DTSTART 의 값 종류·시간대와 맞는지."""
    out: list[RRuleIssue] = []
    if rule.until is None or dtstart is None:
        return out
    if rule.until.is_date != dtstart.is_date:
        out.append(RRuleIssue("rrule-until-type-mismatch",
                              f"DTSTART {'DATE' if dtstart.is_date else 'DATE-TIME'} vs UNTIL "
                              f"{'DATE' if rule.until.is_date else 'DATE-TIME'}"))
        return out
    if not rule.until.is_date and dtstart.aware and not rule.until.is_utc:
        out.append(RRuleIssue("rrule-until-not-utc", f"UNTIL {rule.until.raw} 에 Z 없음"))
    if not rule.until.is_date and not dtstart.aware and rule.until.is_utc:
        out.append(RRuleIssue("rrule-until-type-mismatch", "floating DTSTART 에 UTC UNTIL"))
    return out


def rule_with_until_issues(rule: RRule, dtstart: CalTime | None) -> RRule:
    """규칙에 DTSTART 대비 UNTIL 이슈를 합친 사본."""
    extra = check_until_against_dtstart(rule, dtstart)
    if not extra:
        return rule
    return RRule(**{**rule.__dict__, "issues": [*rule.issues, *extra]})


def make_time(h: int, m: int, s: int) -> time:
    return time(h, m, min(s, 59))
