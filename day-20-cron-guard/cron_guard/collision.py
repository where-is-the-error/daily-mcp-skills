"""같은 분에 몰리는가, 오래 걸리는 작업이 겹치는가.

`0 3 * * *` 이 다섯 개면 새벽 3시에 다섯 개가 동시에 시작한다 — 서버가 가장 싫어하는 모양이다.
그리고 5분마다 도는 작업이 20분 걸리면, 앞 실행이 끝나기 전에 다음이 시작해 **동시에 4개**가 돈다.
cron 은 앞 실행이 끝나기를 기다리지 않는다(flock 같은 잠금을 직접 걸지 않는 한).

실행 시간은 crontab 의 `# duration: 45m` 주석에서만 읽는다. 없으면 '모른다'로 두고
같은 분에 시작하는 것만 센다 — 모르는 것을 0분으로 단정하지 않는다.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import cron as cronmod
from .model import Collision, Entry


@dataclass
class CollisionReport:
    start: datetime
    end: datetime
    total_runs: dict[str, int] = field(default_factory=dict)
    clusters: list[Collision] = field(default_factory=list)
    max_concurrency: int = 0
    self_overlaps: list[tuple[str, float, float]] = field(default_factory=list)
    pair_overlaps: list[tuple[str, str, int]] = field(default_factory=list)
    measured_entries: int = 0
    unmeasured_entries: int = 0

    @property
    def cluster_count(self) -> int:
        return len(self.clusters)

    @property
    def crowded_minutes(self) -> list[Collision]:
        return [item for item in self.clusters if len(item.entries) >= 2]


def _runs(entry: Entry, start: datetime, end: datetime) -> list[datetime]:
    return cronmod.runs_between(entry.schedule, start, end, entry.timezone())


def analyse(entries: list[Entry], start: datetime, days: int = 30) -> CollisionReport:
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    end = start + timedelta(days=days)
    report = CollisionReport(start=start, end=end)

    by_minute: dict[int, list[Entry]] = defaultdict(list)
    minute_time: dict[int, datetime] = {}
    intervals: list[tuple[datetime, datetime, Entry]] = []

    for entry in entries:
        if not entry.schedule.ok or entry.schedule.special:
            continue
        moments = _runs(entry, start, end)
        report.total_runs[entry.label] = len(moments)
        if entry.duration_min is None:
            report.unmeasured_entries += 1
        else:
            report.measured_entries += 1
        for moment in moments:
            moment = moment.astimezone(timezone.utc)
            minute = int(moment.timestamp() // 60)
            by_minute[minute].append(entry)
            minute_time.setdefault(minute, moment)
            length = entry.duration_min or 0.0
            intervals.append((moment, moment + timedelta(minutes=length), entry))

    for minute, items in sorted(by_minute.items()):
        unique: list[Entry] = []
        for item in items:
            if all(item is not seen for seen in unique):
                unique.append(item)
        if len(unique) >= 2:
            report.clusters.append(Collision(start=minute_time[minute], entries=unique,
                                             kind="same-minute", concurrency=len(unique)))

    timed = [item for item in intervals if item[2].duration_min is not None]
    timed.sort(key=lambda item: item[0])
    current = 0
    for moment, delta in sorted([(begin, 1) for begin, _finish, _e in timed] +
                                [(finish, -1) for _begin, finish, _e in timed]):
        current += delta
        report.max_concurrency = max(report.max_concurrency, current)

    for entry in entries:
        if entry.duration_min is None or not entry.schedule.ok or entry.schedule.special:
            continue
        runs = _runs(entry, start, end)
        for before, after in zip(runs, runs[1:]):
            gap = (after - before).total_seconds() / 60
            if entry.duration_min > gap:
                report.self_overlaps.append((entry.label, entry.duration_min, gap))
                break

    pair_counts: dict[tuple[str, str], int] = defaultdict(int)
    for index, (begin_a, end_a, entry_a) in enumerate(timed):
        for begin_b, end_b, entry_b in timed[index + 1:]:
            if begin_b >= end_a:
                break
            if entry_a is entry_b:
                continue
            if begin_a < end_b and begin_b < end_a:
                pair_counts[tuple(sorted((entry_a.label, entry_b.label)))] += 1
    report.pair_overlaps = sorted(((a, b, count) for (a, b), count in pair_counts.items()),
                                  key=lambda item: -item[2])
    return report


def concurrency_at(entries: list[Entry], moment: datetime) -> list[Entry]:
    """그 순간에 돌고 있는 작업 (실행 시간을 아는 것만)."""
    active = []
    for entry in entries:
        if entry.duration_min is None or not entry.schedule.ok:
            continue
        zone = entry.timezone()
        for begin in cronmod.runs_between(entry.schedule, moment - timedelta(minutes=entry.duration_min),
                                          moment, zone):
            if begin <= moment < begin + timedelta(minutes=entry.duration_min):
                active.append(entry)
                break
    return active
