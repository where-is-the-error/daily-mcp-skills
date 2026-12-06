"""CLI — 같은 판정을 터미널에서.

    cron-guard check examples/crontab.before
    cron-guard next examples/crontab.after --count 3
    cron-guard calendar examples/crontab.after --year 2027
    cron-guard collisions examples/crontab.before --days 30
    cron-guard compare examples/crontab.before examples/crontab.after
    cron-guard explain "0 0 1 * 1"
    cron-guard workflow .github/workflows/nightly.yml
    cron-guard ics examples/crontab.after --out runs.ics
    cron-guard rules --area 의미

종료 코드: 0 통과 · 1 주의 · 2 보류.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import collision as collisionmod
from . import crontab as crontabmod
from . import cron as cronmod
from . import ics as icsmod
from . import report as reportmod
from . import rules as rulesmod
from . import workflow as workflowmod
from .audit import audit_crontab, audit_expression, audit_workflow, compare, score, verdict
from .model import Audit, CronFile, GuardError, Workflow

CODE = {"통과": 0, "주의": 1, "보류": 2}


def _open(path: str, tz: str, system: bool | None) -> tuple[Audit, CronFile | Workflow]:
    target = Path(path)
    if not target.exists():
        raise GuardError(f"{path} 가 없습니다")
    if workflowmod.looks_like_workflow(target):
        wf = workflowmod.read_workflow(target)
        return audit_workflow(wf), wf
    cronfile = crontabmod.read_crontab(target, system=system, tz=tz or "Asia/Seoul")
    return audit_crontab(cronfile, tz or None), cronfile


def _entries(audit: Audit):
    return reportmod.entries_of(audit)


def _system(value: str) -> bool | None:
    return {"yes": True, "true": True, "no": False, "false": False, "auto": None, "": None}.get(
        value.strip().lower(), None)


def cmd_check(args) -> int:
    audit, _ = _open(args.path, args.tz, _system(args.system))
    print(reportmod.render_audit(audit, severity=args.severity))
    if args.days:
        if audit.crontab:
            report = collisionmod.analyse(audit.crontab.scheduled(), datetime.now(timezone.utc),
                                          days=args.days)
            print()
            print(reportmod.render_collisions(report, tz=audit.tz))
        else:
            print("\n겹침은 crontab 에서만 셉니다.")
    if args.json:
        print(json.dumps(_as_json(audit), ensure_ascii=False, indent=1))
    if audit.kind == "expression":
        return 0
    return CODE[verdict(audit.findings)]


def cmd_next(args) -> int:
    audit, _ = _open(args.path, args.tz, _system(args.system))
    print(reportmod.render_next(audit, count=args.count))
    return 0


def cmd_calendar(args) -> int:
    audit, _ = _open(args.path, args.tz, _system(args.system))
    print(reportmod.render_calendar(audit, args.year or datetime.now(timezone.utc).year, job=args.job))
    return 0


def cmd_collisions(args) -> int:
    audit, cronfile = _open(args.path, args.tz, _system(args.system))
    if not isinstance(cronfile, CronFile):
        print("겹침은 crontab 에서만 셉니다.")
        return 0
    report = collisionmod.analyse(cronfile.scheduled(), datetime.now(timezone.utc), days=args.days)
    print(reportmod.render_collisions(report, tz=audit.tz))
    return 0


def cmd_compare(args) -> int:
    left, _ = _open(args.before, args.tz, _system(args.system))
    right, _ = _open(args.after, args.tz, _system(args.system))
    print(reportmod.render_compare(compare(left, right, days=args.days), tz=left.tz))
    return 0


def cmd_explain(args) -> int:
    schedule = cronmod.parse_expression(args.expression, tz=args.tz)
    audit = audit_expression(schedule, args.tz)
    print(f"{schedule.normalized()}  →  {cronmod.describe(schedule)}")
    print(f"다음 실행: {audit.facts.get('next')} ({args.tz})")
    for issue in schedule.issues:
        print(f"  ■ {issue.message}")
    for item in audit.findings:
        if item.rule.severity != "info":
            print(f"  ▲ {item.rule.id} — {item.detail}")
    utc = cronmod.to_utc_expression(schedule, args.tz)
    if utc and args.tz != "UTC":
        print(f"UTC 로 적으면: {utc}")
    return 0


def cmd_workflow(args) -> int:
    wf = workflowmod.read_workflow(args.path)
    audit = audit_workflow(wf)
    print(reportmod.render_audit(audit))
    return CODE[verdict(audit.findings)]


def cmd_ics(args) -> int:
    audit, _ = _open(args.path, args.tz, _system(args.system))
    entries = _entries(audit)
    if args.job:
        entries = [entry for entry in entries if args.job in entry.schedule.normalized()
                   or args.job in entry.command]
    path, count = icsmod.write_ics(entries, args.out, datetime.now(timezone.utc),
                                   days=args.days, tz=audit.tz)
    print(f"{path} — VEVENT {count}개 (앞으로 {args.days}일)")
    return 0


def cmd_rules(args) -> int:
    if args.rule:
        rule = rulesmod.BY_ID.get(args.rule)
        if rule is None:
            print(f"{args.rule} 라는 규칙이 없습니다")
            return 1
        print(reportmod.render_rule(rule))
        return 0
    print(reportmod.render_catalog(args.area))
    return 0


def _as_json(audit: Audit) -> dict:
    return {
        "kind": audit.kind,
        "name": audit.name,
        "score": score(audit.findings),
        "verdict": verdict(audit.findings),
        "facts": audit.facts,
        "findings": [
            {"id": item.rule.id, "severity": item.severity, "area": item.rule.area,
             "title": item.rule.title, "line": item.line, "detail": item.detail}
            for item in audit.findings
        ],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cron-guard", description="cron 이 실제로 언제 도는지 잰다")
    sub = parser.add_subparsers(dest="command")

    def common(p, path_help="crontab 또는 워크플로 경로"):
        p.add_argument("path", help=path_help)
        p.add_argument("--tz", default="Asia/Seoul", help="파일에 CRON_TZ 가 없을 때 쓸 시간대")
        p.add_argument("--system", default="auto", choices=["auto", "yes", "no"], help="시스템 crontab 인가")

    p = sub.add_parser("check", help="규칙으로 점수·판정")
    common(p)
    p.add_argument("--severity", default="info", choices=["block", "warn", "info"])
    p.add_argument("--days", type=int, default=0, help="겹침도 함께 (일)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("next", help="다음 실행 시각")
    common(p)
    p.add_argument("--count", type=int, default=5)
    p.set_defaults(func=cmd_next)

    p = sub.add_parser("calendar", help="한 해 달력에서 도는 날")
    common(p)
    p.add_argument("--year", type=int, default=0)
    p.add_argument("--job", default="")
    p.set_defaults(func=cmd_calendar)

    p = sub.add_parser("collisions", help="같은 분·겹치는 실행")
    common(p)
    p.add_argument("--days", type=int, default=30)
    p.set_defaults(func=cmd_collisions)

    p = sub.add_parser("compare", help="전/후 실행 비교")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--tz", default="Asia/Seoul")
    p.add_argument("--system", default="auto", choices=["auto", "yes", "no"])
    p.add_argument("--days", type=int, default=30)
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("explain", help="표현 하나를 사람의 말로")
    p.add_argument("expression")
    p.add_argument("--tz", default="Asia/Seoul")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("workflow", help="GitHub Actions 워크플로만")
    p.add_argument("path")
    p.set_defaults(func=cmd_workflow)

    p = sub.add_parser("ics", help="다음 실행을 .ics 로")
    common(p)
    p.add_argument("--out", required=True)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--job", default="")
    p.set_defaults(func=cmd_ics)

    p = sub.add_parser("rules", help="규칙 목록·설명")
    p.add_argument("--area", default="")
    p.add_argument("--rule", default="")
    p.set_defaults(func=cmd_rules)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except GuardError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
