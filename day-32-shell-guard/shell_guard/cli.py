"""CLI — 서버 없이 같은 판정을 본다.

    shell-guard check scripts/deploy.sh
    shell-guard danger scripts/deploy.sh --limit 10
    shell-guard argv scripts/deploy.sh --set DIR="/tmp/my build"
    shell-guard fix scripts/deploy.sh --out /tmp/deploy-fixed.sh
    shell-guard rules --area port
    shell-guard explain quote-rm-glob-empty
"""

from __future__ import annotations

import argparse
import json
import sys

from . import report
from . import rules as rules_mod
from .audit import audit_file
from .fix import compare, fix, write_fixed
from .parser import parse


def _load_values(pairs: list[str] | None) -> dict[str, str]:
    values: dict[str, str] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise SystemExit(f"--set 은 이름=값 형태입니다: {pair}")
        name, value = pair.split("=", 1)
        values[name] = value
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shell-guard", description=__doc__)
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="점수·판정과 영역별 걸린 것")
    check.add_argument("path")
    check.add_argument("--limit", type=int, default=6)
    check.add_argument("--area", default="")
    check.add_argument("--json", action="store_true")
    check.add_argument("--set", action="append", metavar="NAME=VALUE")

    for name, area in (("danger", "danger"), ("quote", "quote"), ("flow", "flow"),
                       ("cleanup", "cleanup"), ("port", "port"),
                       ("contract", "contract"), ("secret", "secret"),
                       ("head", "head")):
        child = sub.add_parser(name, help=f"{area} 영역만")
        child.add_argument("path")
        child.add_argument("--limit", type=int, default=8)

    argv_cmd = sub.add_parser("argv", help="인자 배열로 본 명령들")
    argv_cmd.add_argument("path")
    argv_cmd.add_argument("--set", action="append", metavar="NAME=VALUE")

    fix_cmd = sub.add_parser("fix", help="고칠 수 있는 것만 새 파일에")
    fix_cmd.add_argument("path")
    fix_cmd.add_argument("--out", default=None)
    fix_cmd.add_argument("--set", action="append", metavar="NAME=VALUE")

    compared = sub.add_parser("compare", help="두 스크립트 비교")
    compared.add_argument("before")
    compared.add_argument("after")

    catalog = sub.add_parser("rules", help="규칙 목록")
    catalog.add_argument("--area", default="")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2

    if args.command == "rules":
        print(report.catalog(args.area))
        return 0
    if args.command == "explain":
        print(report.explain(args.rule))
        return 0
    if args.command == "compare":
        before_src = open(args.before, encoding="utf-8", errors="replace").read()
        after_src = open(args.after, encoding="utf-8", errors="replace").read()
        comparison = compare(audit_file(args.before), audit_file(args.after),
                             before_src, after_src)
        print(report.compare_report(comparison))
        return 0 if comparison.after.verdict != "보류" else 1

    values = _load_values(getattr(args, "set", None))
    result = audit_file(args.path, values)

    if args.command == "check":
        if args.json:
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(report.header(result))
            print(report.summary(result))
            areas = [args.area] if args.area else None
            print("")
            print(report.findings(result, areas, args.limit))
            print("")
            print(report.LIMITS)
        return 0 if result.verdict == "통과" else 1
    if args.command == "argv":
        print(report.argv_report(result, values))
        return 0
    if args.command == "fix":
        fixed = fix(open(args.path, encoding="utf-8", errors="replace").read(),
                    args.path, values)
        output = args.out or (args.path.rsplit(".", 1)[0] + "-fixed.sh")
        target = write_fixed(fixed, output, args.path)
        comparison = compare(fixed.before, fixed.after, fixed.source, fixed.fixed,
                             [change.before for change in fixed.changes])
        print(f"썼습니다 — {target}")
        print(report.fix_report(fixed))
        print("")
        print(report.compare_report(comparison))
        return 0 if fixed.after.verdict != "보류" else 1

    print(report.findings(result, [args.command], args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
