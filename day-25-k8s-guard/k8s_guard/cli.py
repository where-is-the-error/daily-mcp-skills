"""CLI — check · find · network · order · compare · rules.

    k8s-guard check examples/before
    k8s-guard find examples/before --severity block
    k8s-guard compare examples/before examples/after
    k8s-guard rules --area 배선

종료 코드: 0 통과 · 1 주의 · 2 보류 · 3 오류
"""

from __future__ import annotations

import argparse
import json
import sys

from . import report
from .audit import audit, compare
from .loader import load_bundle


def _load(path: str):
    return load_bundle(path)


def _check(args) -> int:
    try:
        result = audit(_load(args.path))
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps({
            "root": str(result.bundle.root), "score": result.score, "verdict": result.verdict,
            "counts": result.counts(), "stats": result.stats,
            "findings": [finding.__dict__ for finding in result.findings[:args.limit]],
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(report.render_summary(result, limit=args.limit))
    return {"통과": 0, "주의": 1, "보류": 2}.get(result.verdict, 1)


def _find(args) -> int:
    try:
        result = audit(_load(args.path))
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    items = result.filtered(severity=args.severity)
    print(report.render_findings(result, items, limit=args.limit))
    return 0 if not items else 2


def _resources(args) -> int:
    try:
        print(report.render_resources(audit(_load(args.path))))
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    return 0


def _network(args) -> int:
    try:
        print(report.render_network(audit(_load(args.path))))
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    return 0


def _order(args) -> int:
    try:
        print(report.render_order(audit(_load(args.path))))
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    return 0


def _compare(args) -> int:
    try:
        first = _load(args.before)
        second = _load(args.after)
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    print(report.render_compare(compare(first, second)))
    return 0


def _rules(args) -> int:
    print(report.render_rules(args.area or ""))
    return 0


def _rule(args) -> int:
    text = report.render_rule(args.rule)
    print(text)
    return 0 if not text.startswith("'") else 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="k8s-guard",
                                     description="쿠버네티스 매니페스트를 적용 전에 재는 검사기 (읽기 전용)")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="점수·판정·발견")
    check.add_argument("path")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=10)
    check.set_defaults(func=_check)

    find = sub.add_parser("find", help="발견만 걸러 보기")
    find.add_argument("path")
    find.add_argument("--severity", default="", choices=["", "block", "warn", "info"])
    find.add_argument("--limit", type=int, default=50)
    find.set_defaults(func=_find)

    resources = sub.add_parser("resources", help="리소스 목록")
    resources.add_argument("path")
    resources.set_defaults(func=_resources)

    network = sub.add_parser("network", help="Service·Ingress 배선")
    network.add_argument("path")
    network.set_defaults(func=_network)

    order = sub.add_parser("order", help="적용 순서")
    order.add_argument("path")
    order.set_defaults(func=_order)

    compare_parser = sub.add_parser("compare", help="전/후 묶음 비교")
    compare_parser.add_argument("before")
    compare_parser.add_argument("after")
    compare_parser.set_defaults(func=_compare)

    rules = sub.add_parser("rules", help="규칙 목록")
    rules.add_argument("--area", default="")
    rules.set_defaults(func=_rules)

    rule = sub.add_parser("rule", help="규칙 하나 설명")
    rule.add_argument("rule")
    rule.set_defaults(func=_rule)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
