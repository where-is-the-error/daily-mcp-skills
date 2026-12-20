"""Command line — check · fix · occurrences · zones · compare · scan · rules · explain."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod
from .occurrences import expand_calendar, zone_matrix

ICS_SUFFIXES = {".ics", ".ical", ".ifb", ".icalendar"}


def _print_full(audit, limit: int) -> None:
    print(report.header(audit))
    print(report.summary(audit))
    print()
    print(report.group_table(audit))
    print()
    print(report.findings(audit, limit=limit))
    print()
    print("[구조]")
    print(report.structure_text(audit))
    print()
    print("[줄·인코딩]")
    print(report.fold_text(audit))
    print()
    print("[시간대]")
    print(report.timezone_text(audit))
    print()
    print("[반복]")
    print(report.recurrence_text(audit))
    print()
    print(report.LIMITS)


def cmd_check(args) -> int:
    audit = audit_mod.audit_file(args.file)
    if args.json:
        print(report.to_json(audit))
        return 0
    _print_full(audit, args.limit)
    return 0


def cmd_fix(args) -> int:
    audit = audit_mod.audit_file(args.file)
    res = fix_mod.write_fixed_calendar(audit, args.out)
    if args.json:
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
        return 0
    print(report.fix_result_text(res))
    after = audit_mod.audit_file(args.out)
    if res.remaining:
        print()
        print(report.findings(after, limit=args.limit))
    print()
    print(report.LIMITS)
    return 0


def cmd_occurrences(args) -> int:
    audit = audit_mod.audit_file(args.file)
    if args.from_:
        ws = report.parse_window(args.from_)
    else:
        ws = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    we = report.parse_window(args.to) if args.to else ws + timedelta(days=args.days)
    exp = expand_calendar(audit.parsed, audit.resolver, ws, we, args.max)
    if args.json:
        print(report.expansion_json(exp))
        return 0
    print(report.occurrences_text(exp, limit=args.limit))
    return 0


def cmd_zones(args) -> int:
    audit = audit_mod.audit_file(args.file)
    zones = [z.strip() for z in args.zones.split(",") if z.strip()] or None
    rows = zone_matrix(audit.parsed, audit.resolver, uid=args.uid or None, index=args.index,
                       zones=zones)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print(report.zone_matrix_text(rows))
    return 0


def cmd_compare(args) -> int:
    before = audit_mod.audit_file(args.before)
    after = audit_mod.audit_file(args.after)
    result = fix_mod.compare_audits(before, after)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    print(report.compare_text(result))
    return 0


def cmd_scan(args) -> int:
    root = Path(args.dir)
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in ICS_SUFFIXES)
    rows = []
    for path in files:
        try:
            audit = audit_mod.audit_file(path)
            rows.append({"file": str(path), "score": audit.score, "verdict": audit.verdict,
                         "counts": audit.counts(), "events": len(audit.events),
                         "rules": [f.id for f in audit.findings]})
        except Exception as exc:  # pragma: no cover
            rows.append({"file": str(path), "error": str(exc)})
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for row in rows:
        if "error" in row:
            print(f"{row['file']} · 오류 {row['error']}")
        else:
            c = row["counts"]
            print(f"{row['score']:>3}/100 {report.VERDICT_KO[row['verdict']]} · 막음 {c['block']} 주의 {c['warn']} "
                  f"참고 {c['info']} · VEVENT {row['events']} · {row['file']}")
    print(f"\n{len(rows)}개 파일")
    return 0


def cmd_rules(args) -> int:
    rows = [f"{r.severity:<5} {r.group:<10} {r.id:<38} {r.title}" for r in rules_mod.by_group(args.group or None)]
    rows.append(f"\n규칙 {len(rules_mod.RULES)}종 · " + " · ".join(
        f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    print("\n".join(rows))
    return 0


def cmd_explain(args) -> int:
    r = rules_mod.BY_ID.get(args.rule)
    if r is None:
        print(f"그런 규칙이 없습니다: {args.rule}", file=sys.stderr)
        return 1
    print(f"[{r.id}] {r.title}\n영역 {r.group}({rules_mod.GROUP_KO[r.group]}) · 심각도 {r.severity}\n"
          f"괜찮은 조건: {r.fine_when}\n할 일: {r.advice}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ics-guard", description="캘린더 초대(.ics)를 보내기 전에 언제인지 잰다")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help=".ics 하나를 잰다")
    c.add_argument("file")
    c.add_argument("--json", action="store_true")
    c.add_argument("--limit", type=int, default=8)
    c.set_defaults(func=cmd_check)

    f = sub.add_parser("fix", help="정규화 사본을 새 파일에 쓰고 다시 잰다")
    f.add_argument("file")
    f.add_argument("--out", required=True)
    f.add_argument("--json", action="store_true")
    f.add_argument("--limit", type=int, default=6)
    f.set_defaults(func=cmd_fix)

    o = sub.add_parser("occurrences", help="창 안의 회차를 펼친다")
    o.add_argument("file")
    o.add_argument("--from", dest="from_", default="")
    o.add_argument("--to", default="")
    o.add_argument("--days", type=int, default=30)
    o.add_argument("--max", type=int, default=200)
    o.add_argument("--limit", type=int, default=60)
    o.add_argument("--json", action="store_true")
    o.set_defaults(func=cmd_occurrences)

    z = sub.add_parser("zones", help="일정 하나를 여러 시간대에서 본다")
    z.add_argument("file")
    z.add_argument("--uid", default="")
    z.add_argument("--index", type=int, default=0)
    z.add_argument("--zones", default="UTC,Asia/Seoul,America/New_York,Europe/Berlin")
    z.add_argument("--json", action="store_true")
    z.set_defaults(func=cmd_zones)

    cmp_p = sub.add_parser("compare", help="두 .ics 를 같은 잣대로 비교")
    cmp_p.add_argument("before")
    cmp_p.add_argument("after")
    cmp_p.add_argument("--json", action="store_true")
    cmp_p.set_defaults(func=cmd_compare)

    s = sub.add_parser("scan", help="폴더의 .ics 를 모두 잰다")
    s.add_argument("dir")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("rules", help="규칙 목록")
    r.add_argument("--group", default="")
    r.set_defaults(func=cmd_rules)

    e = sub.add_parser("explain", help="규칙 하나 설명")
    e.add_argument("rule")
    e.set_defaults(func=cmd_explain)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, FileExistsError, OSError, json.JSONDecodeError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
