"""습관 — 언제, 얼마나 자주. 파일 하나에서도 보이고, 여럿을 모으면 더 또렷해진다.

시각은 파일에 적힌 시간대 그대로 읽는다. 대부분의 내보내기는 UTC(Z)라서, 그대로 보면
한국 시각과 9시간 어긋난다. 그래서 `--tz` 를 주면 그 시간대로 옮겨 말하고,
주지 않으면 "파일 시각"이라고 밝힌다. 어느 쪽인지 숨기지 않는다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import rules
from .model import Finding, GpxFile

WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
PATTERN_REPEAT = 3


def local_time(stamp: datetime, tz: str | None) -> datetime:
    if not tz:
        return stamp
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"모르는 시간대: {tz}")
    return stamp.astimezone(zone)


@dataclass
class RoutineReport:
    start: datetime | None = None
    start_local: datetime | None = None
    tz: str = ""
    weekday: str = ""
    hour: int | None = None
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "start": self.start.isoformat() if self.start else None,
            "start_local": self.start_local.isoformat() if self.start_local else None,
            "tz": self.tz or None,
            "weekday": self.weekday or None,
            "hour": self.hour,
        }


def analyze(gpx: GpxFile, tz: str | None = None) -> RoutineReport:
    subject = gpx.name
    report = RoutineReport(tz=tz or "")
    times = gpx.all_times()
    if not times:
        return report
    report.start = min(times)
    report.start_local = local_time(report.start, tz)
    report.weekday = WEEKDAYS[report.start_local.weekday()]
    report.hour = report.start_local.hour

    label = "지역 시각" if tz else "파일 시각"
    offset = report.start_local.utcoffset()
    suffix = label
    if offset is not None:
        minutes = int(offset.total_seconds() // 60)
        sign = "+" if minutes >= 0 else "-"
        suffix = f"{label} UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"
    report.findings.append(rules.finding(
        "rout-start-hour", subject,
        f"시작 {report.start_local:%Y-%m-%d %H:%M} {suffix} · {report.weekday}요일 "
        f"{report.hour}시",
        evidence="시각은 '몇 시에 집을 나서는지'를 말한다"))
    naive = sum(1 for point in gpx.points if point.naive_time)
    if not tz and (naive or offset is None or offset.total_seconds() == 0):
        report.findings.append(rules.finding(
            "rout-tz", subject,
            "시간대 표기가 없어 지역 시각을 모른다" if naive or offset is None
            else "파일 시각이 UTC 라 지역 시각을 모른다",
            evidence="--tz Asia/Seoul 을 주면 지역 시각으로 다시 말한다"))
    return report


@dataclass
class Pattern:
    """여러 파일의 시작 시각을 모아 본 것."""

    entries: list[tuple[str, datetime]] = field(default_factory=list)
    tz: str = ""
    buckets: Counter = field(default_factory=Counter)
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "files_with_time": len(self.entries),
            "tz": self.tz or None,
            "buckets": {key: count for key, count in self.buckets.most_common(8)},
        }


def pattern(entries: list[tuple[str, datetime]], tz: str | None = None) -> Pattern:
    """(파일 이름, 시작 시각) 목록 → 요일·시각이 겹치는지."""
    out = Pattern(tz=tz or "")
    localised: list[tuple[str, datetime]] = []
    for name, stamp in entries:
        try:
            localised.append((name, local_time(stamp, tz)))
        except ValueError:
            localised.append((name, stamp))
    out.entries = localised
    for _, stamp in localised:
        out.buckets[f"{WEEKDAYS[stamp.weekday()]} {stamp.hour:02d}시"] += 1
    if not localised:
        return out
    if len(localised) == 1:
        return out
    bucket, count = out.buckets.most_common(1)[0]
    names = [name for name, stamp in localised
             if f"{WEEKDAYS[stamp.weekday()]} {stamp.hour:02d}시" == bucket]
    if count >= PATTERN_REPEAT:
        out.findings.append(rules.finding(
            "rout-pattern", f"{len(localised)}개 파일",
            f"{bucket} 에 시작한 기록이 {count}개 — 그것은 시간표다",
            evidence=", ".join(names[:4])))
    elif count >= 2:
        out.findings.append(rules.finding(
            "rout-weekday", f"{len(localised)}개 파일",
            f"{bucket} 에 시작한 기록이 {count}개",
            evidence=", ".join(names[:4])))
    days = sorted({stamp.date() for _, stamp in localised})
    span = (days[-1] - days[0]).days + 1
    if span >= 7 and len(localised) >= 3:
        out.findings.append(rules.finding(
            "rout-frequency", f"{len(localised)}개 파일",
            f"{span}일 사이 {len(localised)}회 — 주 {len(localised) / (span / 7):.1f}회",
            evidence=f"{days[0]} ~ {days[-1]}"))
    return out
