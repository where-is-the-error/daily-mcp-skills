"""사람이 읽는 글 — 터미널과 MCP 응답이 같은 문장을 쓴다."""

from __future__ import annotations

from datetime import datetime, timezone

from . import calendar as calendarmod
from . import cron as cronmod
from .audit import Audit, CompareResult
from .collision import CollisionReport
from .model import Entry, Finding, Rule

LIMITS = """이 도구가 하지 않는 것
· cron 을 실제로 돌려 보지 않습니다 — 시각을 계산할 뿐입니다.
· 서버의 시간대·cron 구현체(vixie·busybox·systemd-cron)를 모릅니다. 같은 표현도 DST 에서 다르게 돕니다.
· 작업이 실제로 얼마나 걸리는지는 모릅니다 — `# duration:` 주석이 있을 때만 겹침을 셉니다.
· 다른 서버·다른 crontab 과의 충돌은 이 파일 안에서만 봅니다.
· GitHub Actions 의 실제 실행 지연·비활성 여부는 API 를 부르지 않아 모릅니다."""


def _dt(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%d %H:%M") if moment else "없음"


def header(audit: Audit) -> str:
    facts = audit.facts
    if audit.kind == "crontab":
        return (f"{audit.name} — {'시스템' if facts.get('kind') == 'system' else '사용자'} crontab · "
                f"작업 {facts.get('entries', 0)} · 표현 {facts.get('expressions', 0)} · "
                f"TZ {audit.tz} · 다음 {facts.get('next', '없음')}")
    if audit.kind == "workflow":
        return (f"{audit.name} — GitHub Actions · schedule {facts.get('crons', 0)} · "
                f"concurrency {'있음' if facts.get('concurrency') else '없음'} · UTC")
    return f"{audit.name} — {facts.get('desc', '')} · 다음 {facts.get('next', '없음')}"


def _finding_line(item: Finding) -> str:
    mark = {"block": "■", "warn": "▲", "info": "·"}[item.severity]
    place = f"줄 {item.line} " if item.line else ""
    detail = f" — {item.detail}" if item.detail else ""
    return f"{mark} {item.rule.id} — {item.rule.title} ({place}{item.where}){detail}"


def render_audit(audit: Audit, severity: str = "info") -> str:
    order = {"block": 0, "warn": 1, "info": 2}
    limit = order.get(severity, 2)
    findings = [f for f in audit.findings if order[f.severity] <= limit]
    counts = {"block": 0, "warn": 0, "info": 0}
    for item in audit.findings:
        counts[item.severity] += 1
    from .audit import score, verdict
    lines = [header(audit), ""]
    lines.append(f"점수 {score(audit.findings)}/100 · 판정 {verdict(audit.findings)} · "
                 f"규칙 {audit.rules_checked}종 확인")
    lines.append(f"막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}")
    if findings:
        lines.append("")
        order_ids: dict[str, list[Finding]] = {}
        for item in sorted(findings, key=lambda f: (order[f.severity], f.rule.id)):
            order_ids.setdefault(item.rule.id, []).append(item)
        for items in order_ids.values():
            for item in items[:3]:
                lines.append(_finding_line(item))
            if len(items) > 3:
                lines.append(f"  … 같은 규칙 {len(items) - 3}건 더 ({items[0].rule.title})")
        if len(findings) < len(audit.findings):
            lines.append(f"… {len(audit.findings) - len(findings)}건은 severity={severity} 로 가려졌습니다")
    else:
        lines.append("")
        lines.append("걸린 규칙이 없습니다.")
    return "\n".join(lines)


def render_findings(audit: Audit) -> str:
    if not audit.findings:
        return f"{audit.name} — 걸린 규칙이 없습니다."
    order = {"block": 0, "warn": 1, "info": 2}
    lines = [f"{audit.name} — {len(audit.findings)}건"]
    grouped: dict[str, list[Finding]] = {}
    for item in sorted(audit.findings, key=lambda f: (order[f.severity], f.rule.id)):
        grouped.setdefault(item.rule.id, []).append(item)
    for items in grouped.values():
        for item in items[:4]:
            lines.append(_finding_line(item))
        if len(items) > 4:
            lines.append(f"  … 같은 규칙 {len(items) - 4}건 더")
    return "\n".join(lines)


def entries_of(audit: Audit) -> list[Entry]:
    if audit.crontab is not None:
        return audit.crontab.scheduled()
    if audit.workflow is not None:
        return audit.workflow.entries()
    if audit.schedule is not None:
        from .model import Entry
        return [Entry(schedule=audit.schedule, command=audit.schedule.raw, line=0, tz=audit.tz)]
    return []


def render_next(audit: Audit, count: int = 5, start: datetime | None = None) -> str:
    from zoneinfo import ZoneInfo
    start = start or datetime.now(timezone.utc)
    entries = entries_of(audit)
    if not entries:
        return f"{audit.name} — 주기 작업이 없습니다 (@reboot 뿐이거나 읽지 못함)."
    lines = [f"{audit.name} — 다음 실행 {count}회씩 (기준 {_dt(start.astimezone(timezone.utc))} UTC)"]
    for entry in entries:
        if not entry.schedule.ok:
            lines.append(f"  · {entry.schedule.raw} — 읽지 못함")
            continue
        zone = ZoneInfo(entry.timezone())
        runs = cronmod.next_runs(entry.schedule, start, count, entry.timezone())
        when = " · ".join(f"{run.astimezone(zone).strftime('%m-%d %H:%M')}" for run in runs) or "없음"
        lines.append(f"  · {entry.schedule.normalized():<18} {cronmod.describe(entry.schedule)}")
        lines.append(f"      {when}  ({entry.timezone()})")
    return "\n".join(lines)


def render_calendar(audit: Audit, year: int, job: str = "") -> str:
    entries = entries_of(audit)
    if job:
        entries = [entry for entry in entries if job in entry.schedule.normalized() or job in entry.command]
    if not entries:
        return "해당하는 작업이 없습니다."
    lines = []
    for entry in entries:
        if not entry.schedule.ok:
            continue
        report = calendarmod.year_report(entry.schedule, year, entry.timezone())
        lines.append(f"{entry.schedule.normalized()}  {cronmod.describe(entry.schedule)} — {year}년")
        lines.append(f"  실행 {report.total_runs}회 · 실행하는 날 {len(report.days_with_runs)}일 · "
                     f"도는 달 {12 - len(report.zero_months)}/12")
        lines.append(calendarmod.month_grid(report))
        if report.zero_months:
            names = ", ".join(calendarmod.MONTH_KO[m - 1] for m in report.zero_months)
            lines.append(f"  도는 날이 없는 달: {names}")
        if report.both_days:
            days = ", ".join(day.strftime("%m-%d") for day in report.both_days[:8])
            lines.append(f"  일과 요일이 동시에 맞은 날 {len(report.both_days)}일: {days}")
        gap = report.longest_gap
        if gap:
            lines.append(f"  가장 긴 공백: {gap[2]}일 ({gap[0].strftime('%m-%d')} → {gap[1].strftime('%m-%d')})")
        lines.append("")
    return "\n".join(lines).rstrip()


def render_collisions(report: CollisionReport, tz: str = "Asia/Seoul") -> str:
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(tz)
    lines = [f"{_dt(report.start.astimezone(zone))} ~ {_dt(report.end.astimezone(zone))} "
             f"({report.start.astimezone(zone).strftime('%Z')}) 겹침"]
    lines.append(f"작업 {len(report.total_runs)} · 같은 분에 시작하는 순간 {report.cluster_count} · "
                 f"최대 동시 실행 {report.max_concurrency}")
    if report.clusters:
        lines.append("")
        for cluster in report.clusters[:8]:
            when = cluster.start.astimezone(zone).strftime("%m-%d %H:%M")
            names = ", ".join(entry.command.split()[0] if entry.command else entry.label
                              for entry in cluster.entries)
            lines.append(f"  · {when} — {len(cluster.entries)}개: {names}")
    if report.pair_overlaps:
        lines.append("")
        for left, right, count in report.pair_overlaps[:6]:
            lines.append(f"  ▲ {left} ↔ {right}: {count}회 겹침")
    if report.unmeasured_entries:
        lines.append("")
        lines.append(f"  실행 시간을 몰라 같은 분만 센 작업 {report.unmeasured_entries}개 "
                     f"(주석 `# duration: 30m` 을 붙이면 겹침까지 셉니다)")
    return "\n".join(lines)


def render_compare(result: CompareResult, tz: str = "Asia/Seoul") -> str:
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(tz)
    lines = [f"{result.before.name} → {result.after.name} · 앞으로 {result.window_days}일"]
    lines.append(f"실행 {result.before_runs} → {result.after_runs} · 달라지는 날 {result.changed_days}")
    if result.added:
        lines.append("  늘어난 실행: " + ", ".join(_dt(moment.astimezone(zone)) for moment in result.added[:6]))
    if result.removed:
        lines.append("  줄어든 실행: " + ", ".join(_dt(moment.astimezone(zone)) for moment in result.removed[:6]))
    if not result.added and not result.removed:
        lines.append("  실행 시각은 그대로입니다.")
    return "\n".join(lines)


def render_catalog(area: str = "") -> str:
    from . import rules as rulesmod
    rules = rulesmod.catalog(area)
    lines = [f"규칙 {len(rulesmod.CATALOG)}종" + (f" 중 {area} {len(rules)}종" if area else "")]
    current = None
    for rule in rules:
        if rule.area != current:
            current = rule.area
            lines.append("")
            lines.append(f"[{current}]")
        lines.append(f"  {rule.id:<22} {rule.severity:<5} {rule.title}")
    if not rules:
        lines.append("  (없는 영역입니다 — 문법·의미·시각·실행·파일·GitHub·운영)")
    return "\n".join(lines)


def render_rule(rule: Rule) -> str:
    label = {"block": "막음", "warn": "주의", "info": "참고"}[rule.severity]
    lines = [f"{rule.id} — {rule.title}  [{label} · {rule.area}]", "", f"왜: {rule.why}", f"고치기: {rule.fix}"]
    if rule.source:
        lines.append(f"근거: {rule.source}")
    return "\n".join(lines)
