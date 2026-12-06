"""MCP 배선 — 열네 툴. 읽기는 파일에서, 내보내기는 새 파일에만.

    python -m cron_guard.server

    {"mcpServers": {"cron-guard": {
      "command": "python", "args": ["-m", "cron_guard.server"],
      "env": {"CRON_GUARD_DIR": "/path/to/repo"}}}}

`CRON_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import collision as collisionmod
from . import cron as cronmod
from . import ics as icsmod
from . import report as reportmod
from . import rules as rulesmod
from .audit import audit_crontab, audit_expression, audit_workflow, compare
from .model import CronFile, GuardError, Workflow
from .store import Store

OVERVIEW_TEXT = """cron-guard — 캘린더에 넣기 전에, 이 cron 이 '실제로 언제 도는지' 센다.

1. open_crontab 으로 crontab 하나를, open_workflow 로 GitHub Actions 워크플로를,
   open_expression 으로 표현 하나를 엽니다. ref 가 나옵니다.
2. check 는 규칙 %d종으로 점수·판정(통과/주의/보류)을 냅니다. find_problems 는 걸린 것만 보여 줍니다.
   next_runs 는 다음 실행을, calendar_report 는 한 해 달력에서 도는 날을,
   collision_report 는 같은 분에 몰리는 것과 실행 시간이 겹치는 것을 셉니다.
3. compare_refs 로 고치기 전/후의 앞으로 30일을 나란히 봅니다.
   export_ics 는 다음 실행을 .ics 새 파일로 내보냅니다.
4. explain_expression 은 표현 하나를 사람의 말로 풀고, rule_catalog·explain_rule 이 근거를 꺼냅니다.

이 도구가 서는 자리
· cron 은 '적힌 시각'과 '도는 날'이 다를 수 있습니다. 일과 요일을 둘 다 적으면 AND 가 아니라 OR 이고,
  31일은 다섯 달에 없고, 2월 29일은 4년에 한 번이며, GitHub 의 cron 은 언제나 UTC 입니다.
· 그래서 세는 것: 문법·의미·시각(시간대·서머타임)·실행(잠금·출력·비밀)·파일(주석·중복)·GitHub 제약.
· 실제로 돌려 보지는 않습니다. 시각을 계산하고, 모르는 것은 '모른다'고 적습니다.

""" % len(rulesmod.CATALOG) + reportmod.LIMITS

mcp = MCPServer(
    name="cron-guard",
    title="cron-guard",
    version="0.1.0",
    instructions=(
        "cron 표현·crontab·GitHub Actions schedule 을 읽어 실제 실행 시각을 계산하고, "
        "규칙으로 점수·판정을 냅니다. open_crontab/open_workflow/open_expression → check → "
        "next_runs/calendar_report/collision_report → compare_refs/export_ics 순서로 씁니다. "
        "cron 을 실행하거나 서버에 접속하지 않고, 비밀값은 출력하지 않습니다."
    ),
)

STORE = Store()


def _root() -> Path | None:
    root = os.environ.get("CRON_GUARD_DIR")
    return Path(root).expanduser() if root else None


def _path(value: str) -> str:
    root = _root()
    p = Path(value).expanduser()
    if root is not None and not p.is_absolute():
        p = root / p
        resolved = p.resolve()
        if root.resolve() not in resolved.parents and resolved != root.resolve():
            raise GuardError(f"{value} 는 CRON_GUARD_DIR 밖입니다")
    return str(p)


def _fail(exc: Exception) -> str:
    return f"오류: {exc}"


def _audit(ref: str):
    item = STORE.get(ref)
    if isinstance(item, CronFile):
        return audit_crontab(item)
    if isinstance(item, Workflow):
        return audit_workflow(item)
    from .model import Schedule
    if isinstance(item, Schedule):
        return audit_expression(item, item.tz or "Asia/Seoul")
    raise KeyError(f"{ref} 를 검사할 수 없습니다")


@mcp.tool()
def open_crontab(path: str, tz: str = "", system: str = "") -> str:
    """crontab 파일 하나를 읽고 ref 를 돌려줍니다. system=auto|yes|no (기본: 경로로 판단)."""
    mode = {"": None, "auto": None, "yes": True, "no": False, "true": True, "false": False}.get(
        system.strip().lower(), None)
    try:
        ref, cronfile = STORE.open_crontab(_path(path), tz=tz, system=mode)
    except (GuardError, OSError) as exc:
        return _fail(exc)
    return f"ref {ref} — {reportmod.header(audit_crontab(cronfile))}"


@mcp.tool()
def open_workflow(path: str) -> str:
    """GitHub Actions 워크플로(.yml)에서 on.schedule 의 cron 을 읽고 ref 를 돌려줍니다."""
    try:
        ref, workflow = STORE.open_workflow(_path(path))
    except (GuardError, OSError) as exc:
        return _fail(exc)
    return f"ref {ref} — {reportmod.header(audit_workflow(workflow))}"


@mcp.tool()
def open_expression(expression: str, tz: str = "Asia/Seoul") -> str:
    """cron 표현 하나를 읽고 ref 를 돌려줍니다 (예: '0 3 * * 1')."""
    ref, schedule = STORE.open_expression(expression, tz=tz)
    return f"ref {ref} — {reportmod.header(audit_expression(schedule, tz))}"


@mcp.tool()
def check(ref: str, severity: str = "info") -> str:
    """규칙 58종으로 점수·판정(통과/주의/보류)을 냅니다. severity=block|warn|info."""
    try:
        return reportmod.render_audit(_audit(ref), severity=severity)
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def find_problems(ref: str) -> str:
    """걸린 규칙만 보여 줍니다."""
    try:
        return reportmod.render_findings(_audit(ref))
    except KeyError as exc:
        return _fail(exc)


@mcp.tool()
def next_runs(ref: str, count: int = 5) -> str:
    """작업마다 다음 실행 시각을 count 회씩 보여 줍니다 (작업 시간대 기준)."""
    try:
        audit = _audit(ref)
    except KeyError as exc:
        return _fail(exc)
    return reportmod.render_next(audit, count=max(1, min(count, 50)))


@mcp.tool()
def calendar_report(ref: str, year: int = 0, job: str = "") -> str:
    """한 해 달력에서 이 표현이 도는 날·달을 셉니다. job 으로 작업을 고를 수 있습니다."""
    try:
        audit = _audit(ref)
    except KeyError as exc:
        return _fail(exc)
    year = year or datetime.now(timezone.utc).year
    return reportmod.render_calendar(audit, year, job=job)


@mcp.tool()
def collision_report(ref: str, days: int = 30) -> str:
    """앞으로 days 일 동안 같은 분에 몰리는 작업과, 실행 시간이 겹치는 작업을 셉니다."""
    try:
        audit = _audit(ref)
    except KeyError as exc:
        return _fail(exc)
    if not audit.crontab:
        return "이 대상은 겹침을 셀 수 없습니다 — crontab 을 여세요."
    report = collisionmod.analyse(audit.crontab.scheduled(), datetime.now(timezone.utc),
                                  days=max(1, min(days, 366)))
    return reportmod.render_collisions(report, tz=audit.tz)


@mcp.tool()
def compare_refs(before_ref: str, after_ref: str, days: int = 30) -> str:
    """고치기 전/후의 앞으로 days 일 실행을 나란히 비교합니다."""
    try:
        left, right = _audit(before_ref), _audit(after_ref)
    except KeyError as exc:
        return _fail(exc)
    result = compare(left, right, days=max(1, min(days, 366)))
    return reportmod.render_compare(result, tz=left.tz)


@mcp.tool()
def export_ics(ref: str, out_path: str, days: int = 30, job: str = "") -> str:
    """다음 실행을 .ics 달력 파일(새 파일)로 내보냅니다."""
    try:
        audit = _audit(ref)
    except KeyError as exc:
        return _fail(exc)
    entries = reportmod.entries_of(audit)
    if job:
        entries = [entry for entry in entries if job in entry.schedule.normalized() or job in entry.command]
    if not entries:
        return "내보낼 주기 작업이 없습니다."
    try:
        path, count = icsmod.write_ics(entries, _path(out_path), datetime.now(timezone.utc),
                                       days=days, tz=audit.tz)
    except (GuardError, OSError) as exc:
        return _fail(exc)
    return f"{path} — VEVENT {count}개 (앞으로 {days}일)"


@mcp.tool()
def explain_expression(expression: str, tz: str = "Asia/Seoul") -> str:
    """표현 하나를 사람의 말로 풀고, 다음 실행과 걸리는 규칙을 보여 줍니다."""
    schedule = cronmod.parse_expression(expression, tz=tz)
    audit = audit_expression(schedule, tz)
    lines = [f"{schedule.normalized()}  →  {cronmod.describe(schedule)}",
             f"다음 실행: {audit.facts.get('next')} ({tz})"]
    if schedule.issues:
        lines.append("읽지 못한 자리:")
        lines += [f"  ■ {issue.message}" for issue in schedule.issues]
    findings = [item for item in audit.findings if item.rule.severity != "info"]
    if findings:
        lines.append("주의할 것:")
        lines += [f"  ▲ {item.rule.id} — {item.detail}" for item in findings]
    utc = cronmod.to_utc_expression(schedule, tz)
    if utc and tz != "UTC":
        lines.append(f"같은 순간을 UTC 로 적으면: `{utc}` (GitHub Actions 용)")
    return "\n".join(lines)


@mcp.tool()
def rule_catalog(area: str = "") -> str:
    """규칙 58종의 목록 (area: 문법·의미·시각·실행·파일·GitHub)."""
    return reportmod.render_catalog(area=area)


@mcp.tool()
def explain_rule(rule_id: str) -> str:
    """규칙 하나의 뜻·왜 문제인지·고치는 방법·근거."""
    rule = rulesmod.BY_ID.get(rule_id)
    if rule is None:
        return f"오류: {rule_id} 라는 규칙이 없습니다"
    return reportmod.render_rule(rule)


@mcp.tool()
def overview() -> str:
    """이 서버가 무엇을 하고 무엇을 못 하는지, 툴 목록."""
    tools = ("open_crontab · open_workflow · open_expression · check · find_problems · next_runs · "
             "calendar_report · collision_report · compare_refs · export_ics · explain_expression · "
             "rule_catalog · explain_rule · overview")
    return OVERVIEW_TEXT + f"\n툴 {len(tools.split(' · '))}개: {tools}\n규칙 {len(rulesmod.CATALOG)}종"


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
