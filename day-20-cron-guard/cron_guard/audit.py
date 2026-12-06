"""점수·판정 — 걸린 규칙을 세어 하나의 숫자로 만든다.

점수는 '이 일정을 그대로 배포해도 되는가'의 거친 눈금이다.
막음(block)은 판정을 보류로, 주의(warn)는 주의로 만든다.
같은 규칙이 여러 번 걸려도 점수에는 세 번까지만 반영한다 — 한 줄 잘못이 스무 번 반복됐다고 0점이 되지 않게.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import collision as collisionmod
from . import cron as cronmod
from . import rules as rulesmod
from .model import Audit, CronFile, Entry, SEVERITY_ORDER, Schedule, Workflow

WEIGHTS = {"block": 18, "warn": 6, "info": 2}
CAPS = {"block": 3, "warn": 3, "info": 5}


def score(findings) -> int:
    penalty = 0
    seen: dict[str, int] = {}
    for item in sorted(findings, key=lambda f: SEVERITY_ORDER[f.severity]):
        used = seen.get(item.rule.id, 0)
        if used >= CAPS[item.rule.severity]:
            continue
        seen[item.rule.id] = used + 1
        penalty += WEIGHTS[item.rule.severity]
    return max(0, 100 - penalty)


def verdict(findings) -> str:
    worst = min((SEVERITY_ORDER[f.severity] for f in findings), default=2)
    return ["보류", "주의", "통과"][worst]


def _next_of(entries: list[Entry], start: datetime) -> datetime | None:
    best: datetime | None = None
    for entry in entries:
        if not entry.schedule.ok or entry.schedule.special:
            continue
        found = cronmod.first_next(entry.schedule, start, entry.timezone())
        if found and (best is None or found < best):
            best = found
    return best


def audit_crontab(cronfile: CronFile, tz: str | None = None, start: datetime | None = None,
                  days: int = 30, with_collisions: bool = True) -> Audit:
    zone = tz or cronfile.tz or "Asia/Seoul"
    start = start or datetime.now(timezone.utc)
    findings = rulesmod.check_crontab(cronfile, tz)
    scheduled = cronfile.scheduled()

    if with_collisions and scheduled:
        report = collisionmod.analyse(scheduled, start, days=days)
        crowded = [cluster for cluster in report.crowded_minutes if len(cluster.entries) >= 3]
        if crowded:
            worst = max(crowded, key=lambda cluster: len(cluster.entries))
            when = worst.start.astimezone(ZoneInfo(zone)).strftime("%m-%d %H:%M")
            findings.append(rulesmod._finding(
                "crowd-minute", cronfile.name,
                f"같은 분에 3개 이상 시작하는 순간 {len(crowded)}번 · 가장 붐비는 때 {when}에 "
                f"{len(worst.entries)}개", 0, ""))
        for label, duration, gap in report.self_overlaps:
            findings.append(rulesmod._finding(
                "no-lock", cronfile.name, f"실행 {duration:g}분 > 주기 {gap:g}분 — 잠금이 없습니다", 0, label))

    next_run = _next_of(scheduled, start)
    audit = Audit(kind="crontab", name=cronfile.name, findings=findings, crontab=cronfile, tz=zone,
                  rules_checked=len(rulesmod.CATALOG))
    audit.facts.update({
        "entries": len(cronfile.entries),
        "scheduled": len(scheduled),
        "reboot": len(cronfile.reboot_only()),
        "expressions": len({entry.schedule.normalized() for entry in scheduled}),
        "next": next_run.isoformat() if next_run else "없음",
        "env": len(cronfile.env),
        "kind": cronfile.kind,
    })
    audit.notes.append(f"시간대 {zone}" + ("" if cronfile.env.get("CRON_TZ") else " (CRON_TZ 없음)"))
    return audit


def audit_workflow(workflow: Workflow, local_tz: str = "Asia/Seoul") -> Audit:
    findings = rulesmod.check_workflow(workflow, local_tz)
    audit = Audit(kind="workflow", name=workflow.filename, findings=findings, workflow=workflow,
                  rules_checked=len(rulesmod.CATALOG), tz="UTC")
    audit.facts.update({"crons": len(workflow.crons), "concurrency": workflow.has_concurrency,
                        "events": ", ".join(workflow.events) or "—"})
    return audit


def audit_expression(schedule: Schedule, tz: str = "Asia/Seoul") -> Audit:
    findings = rulesmod.expression_findings(schedule, schedule.raw or "expression", 0, tz)
    audit = Audit(kind="expression", name=schedule.raw or "(빈 표현)", findings=findings,
                  schedule=schedule, tz=tz, rules_checked=len(rulesmod.CATALOG))
    start = datetime.now(timezone.utc)
    found = cronmod.first_next(schedule, start, tz)
    audit.facts.update({"next": found.isoformat() if found else "없음",
                        "desc": cronmod.describe(schedule)})
    return audit


@dataclass
class CompareResult:
    before: Audit
    after: Audit
    window_start: datetime
    window_days: int
    before_runs: int = 0
    after_runs: int = 0
    added: list[datetime] = field(default_factory=list)
    removed: list[datetime] = field(default_factory=list)
    changed_days: int = 0

    def render(self) -> str:
        return ""


def _run_times(entries: list[Entry], start: datetime, days: int) -> dict[str, list[datetime]]:
    end = start + timedelta(days=days)
    out: dict[str, list[datetime]] = {}
    for entry in entries:
        if not entry.schedule.ok or entry.schedule.special:
            continue
        key = f"{entry.schedule.normalized()} | {entry.command}"
        out[key] = cronmod.runs_between(entry.schedule, start, end, entry.timezone())
    return out


def compare(before: Audit, after: Audit, start: datetime | None = None, days: int = 30) -> CompareResult:
    start = start or datetime.now(timezone.utc)
    before_entries = before.crontab.entries if before.crontab else (
        before.workflow.entries() if before.workflow else [])
    after_entries = after.crontab.entries if after.crontab else (
        after.workflow.entries() if after.workflow else [])
    left = _run_times(before_entries, start, days)
    right = _run_times(after_entries, start, days)
    left_times = sorted({moment for times in left.values() for moment in times})
    right_times = sorted({moment for times in right.values() for moment in times})
    added = [moment for moment in right_times if moment not in set(left_times)]
    removed = [moment for moment in left_times if moment not in set(right_times)]
    days_before = {moment.date() for moment in left_times}
    days_after = {moment.date() for moment in right_times}
    return CompareResult(before=before, after=after, window_start=start, window_days=days,
                         before_runs=len(left_times), after_runs=len(right_times),
                         added=added, removed=removed,
                         changed_days=len(days_before ^ days_after))
