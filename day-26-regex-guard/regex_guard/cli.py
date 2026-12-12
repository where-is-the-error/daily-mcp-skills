"""CLI — CI 게이트로 그대로 쓸 수 있게 종료 코드를 나눈다.

    regex-guard check examples/before          # 점수·판정 (exit 2 = 보류)
    regex-guard find examples/before --severity block
    regex-guard attack examples/before --name slug
    regex-guard measure examples/before
    regex-guard fix examples/before --name price
    regex-guard compare examples/before examples/after
    regex-guard rules --area 반복
"""

from __future__ import annotations

import argparse
import json

from . import audit as auditmod, model, report, rules


def _load(path: str) -> model.RuleSet:
    return model.load(path)


def _mode(args) -> str:
    if args.no_measure:
        return "none"
    return "all" if args.measure_all else "risky"


def cmd_check(args) -> int:
    result = auditmod.audit(_load(args.path), measure_mode=_mode(args), timeout=args.timeout)
    print(report.header(result))
    if args.verbose:
        print(report.render_patterns(result))
    print(report.render_summary(result, limit=args.limit))
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return {"통과": 0, "주의": 1, "보류": 2}.get(result.verdict, 3)


def cmd_find(args) -> int:
    result = auditmod.audit(_load(args.path), measure_mode=_mode(args), timeout=args.timeout)
    items = result.findings
    if args.severity:
        items = [f for f in items if f.severity == args.severity]
    if args.area:
        items = [f for f in items if f.area == args.area]
    if args.rule:
        items = [f for f in items if f.rule == args.rule]
    if args.pattern:
        items = [f for f in items if args.pattern in f.pattern]
    print(report.render_findings(result, items, limit=args.limit))
    return 0


def cmd_measure(args) -> int:
    result = auditmod.audit(_load(args.path), measure_mode="all", timeout=args.timeout)
    print(report.render_measure(result, limit=args.limit))
    return 0


def cmd_attack(args) -> int:
    ruleset = _load(args.path)
    picked = [args.name] if args.name else [u.name for u in ruleset.units][: args.limit]
    for name in picked:
        print(report.render_attack(auditmod.attack(name, ruleset, timeout=args.timeout)))
        print()
    return 0


def cmd_fix(args) -> int:
    result = auditmod.audit(_load(args.path), measure_mode=_mode(args), timeout=args.timeout)
    if args.name:
        print(report.render_fix(result, args.name))
        return 0
    for item in result.patterns:
        if item.fixes:
            print(report.render_fix(result, item.unit.name))
            print()
    return 0


def cmd_compare(args) -> int:
    result = auditmod.compare(_load(args.before), _load(args.after), timeout=args.timeout)
    print(report.render_compare(result))
    return 0


def cmd_rules(args) -> int:
    if args.rule:
        print(report.render_rule(args.rule))
    else:
        print(report.render_rules(args.area))
    return 0


def cmd_overview(args) -> int:
    result = auditmod.audit(_load(args.path), measure_mode=_mode(args), timeout=args.timeout)
    print(report.render_overview(result))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="regex-guard",
                                     description="정규식을 붙이기 전에 통과 범위와 시간을 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(target: argparse.ArgumentParser) -> None:
        target.add_argument("--timeout", type=float, default=0.25)
        target.add_argument("--no-measure", action="store_true", help="실측을 건너뛴다")
        target.add_argument("--measure-all", action="store_true", help="후보 없어도 전부 잰다")
        target.add_argument("--limit", type=int, default=12)

    check = sub.add_parser("check", help="점수·판정")
    check.add_argument("path")
    check.add_argument("--verbose", action="store_true")
    check.add_argument("--json", action="store_true")
    common(check)
    check.set_defaults(func=cmd_check)

    find = sub.add_parser("find", help="걸린 것 목록")
    find.add_argument("path")
    find.add_argument("--severity", default="")
    find.add_argument("--area", default="")
    find.add_argument("--rule", default="")
    find.add_argument("--pattern", default="")
    common(find)
    find.set_defaults(func=cmd_find)

    measure = sub.add_parser("measure", help="실측 곡선")
    measure.add_argument("path")
    common(measure)
    measure.set_defaults(func=cmd_measure)

    attack = sub.add_parser("attack", help="공격 문자열 탐색")
    attack.add_argument("path")
    attack.add_argument("--name", default="")
    common(attack)
    attack.set_defaults(func=cmd_attack)

    fix = sub.add_parser("fix", help="수정 후보")
    fix.add_argument("path")
    fix.add_argument("--name", default="")
    common(fix)
    fix.set_defaults(func=cmd_fix)

    compare = sub.add_parser("compare", help="전/후 비교")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--timeout", type=float, default=0.25)
    compare.set_defaults(func=cmd_compare)

    rule = sub.add_parser("rules", help="규칙 목록")
    rule.add_argument("--area", default="")
    rule.add_argument("--rule", default="")
    rule.set_defaults(func=cmd_rules)

    overview = sub.add_parser("overview", help="요약 + 모르는 것")
    overview.add_argument("path")
    common(overview)
    overview.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
