"""CLI — MCP 없이도 같은 검사를 한다. 종료 코드: 0 통과 · 1 주의 · 2 보류 · 3 오류."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import check as check_module
from . import drift as drift_module
from . import lookup, plan as plan_module, report, rules, sizing, spec

EXIT = {"pass": 0, "warn": 1, "hold": 2}


def _load(value: str):
    path = Path(value)
    if path.exists():
        return spec.load(path.read_text(encoding="utf-8"), source=path.name)
    return spec.load(value, source="(inline)")


def _print(text: str) -> None:
    print(text)


def cmd_read(args) -> int:
    shield = _load(args.spec)
    _print("\n".join(report.spec_lines(shield)))
    return 0


def cmd_surface(args) -> int:
    shield = _load(args.spec)
    chosen = check_module.surface(shield, args.budget_tools, args.budget_tokens)
    _print("\n".join(report.surface_lines(shield, chosen)))
    return 2 if (chosen.over_tools or chosen.over_tokens) else 0


def cmd_check(args) -> int:
    shield = _load(args.spec)
    drift = None
    if args.response:
        operation = args.operation or ""
        if not operation:
            operation = shield.operations[0].operation_id
        payload = Path(args.response).read_text(encoding="utf-8") if Path(args.response).exists() else args.response
        drift = drift_module.against(shield, operation, payload, args.status)
    result = check_module.run(shield, args.budget_tools, args.budget_tokens, drift=drift)
    _print(report.check_report(shield, result))
    return EXIT.get(result.verdict, 3)


def cmd_plan(args) -> int:
    shield = _load(args.spec)
    chosen = check_module.alternative(shield, args.strategy, args.k, args.budget_tools, args.budget_tokens)
    _print(report.plan_lines(shield, chosen))
    return 0 if plan_module.fits(chosen) else 2


def cmd_manifest(args) -> int:
    shield = _load(args.spec)
    chosen = check_module.alternative(shield, args.strategy, args.k, args.budget_tools, args.budget_tokens)
    _print(plan_module.manifest(chosen, pretty=not args.compact))
    return 0


def cmd_drift(args) -> int:
    shield = _load(args.spec)
    payload = Path(args.response).read_text(encoding="utf-8") if Path(args.response).exists() else args.response
    result = drift_module.against(shield, args.operation, payload, args.status)
    _print(report.drift_lines(result))
    return 0 if result.clean else 1


def cmd_search(args) -> int:
    shield = _load(args.spec)
    found = lookup.search(shield, args.query, args.limit)
    for op in found:
        _print(lookup.operation_line(op))
    if not found:
        _print("찾은 조작이 없습니다.")
        return 1
    return 0


def cmd_compare(args) -> int:
    shield = _load(args.spec)
    left = check_module.alternative(shield, args.before, args.k, args.budget_tools, args.budget_tokens)
    right = check_module.alternative(shield, args.after, args.k, args.budget_tools, args.budget_tokens)
    _print(report.compare_lines(plan_module.compare(left, right)))
    return 0


def cmd_rules(args) -> int:
    _print(report.rule_lines(args.rule or ""))
    return 0


def cmd_overview(args) -> int:
    from .server import OVERVIEW

    _print(OVERVIEW)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool-budget", description="스펙을 툴 표면으로 만들기 전에 값과 위험을 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p, default_strategy=None):
        p.add_argument("spec", help="스펙 파일 경로 또는 JSON/YAML 문자열")
        p.add_argument("--budget-tools", type=int, default=sizing.DEFAULT_BUDGET_TOOLS)
        p.add_argument("--budget-tokens", type=int, default=sizing.DEFAULT_BUDGET_TOKENS)
        if default_strategy is not None:
            p.add_argument("--strategy", default=default_strategy,
                           choices=["auto", "all", "grouped", "hybrid", "meta"])
        p.add_argument("--k", type=int, default=12)

    p = sub.add_parser("read", help="스펙을 읽어 사실만 보여준다")
    p.add_argument("spec")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("surface", help="전부 툴로 만들면 몇 개·몇 토큰인지")
    common(p)
    p.set_defaults(func=cmd_surface)

    p = sub.add_parser("check", help="규칙 45종 검사")
    common(p)
    p.add_argument("--response", default="", help="맞대어 볼 응답 JSON (파일 또는 문자열)")
    p.add_argument("--operation", default="", help="operationId 또는 'GET /path'")
    p.add_argument("--status", default="", help="응답 상태 코드")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("plan", help="예산 안의 툴 표면 계획")
    common(p, default_strategy="auto")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("manifest", help="계획의 툴 정의 JSON")
    common(p, default_strategy="auto")
    p.add_argument("--compact", action="store_true")
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser("drift", help="응답 한 건을 스펙과 맞댄다")
    p.add_argument("spec")
    p.add_argument("operation")
    p.add_argument("response")
    p.add_argument("--status", default="")
    p.set_defaults(func=cmd_drift)

    p = sub.add_parser("search", help="조작 찾기")
    p.add_argument("spec")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("compare", help="두 전략 비교")
    common(p)
    p.add_argument("--before", default="all")
    p.add_argument("--after", default="auto")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("rules", help="규칙 목록")
    p.add_argument("rule", nargs="?", default="")
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("overview", help="무엇을 하고 무엇을 하지 않는가")
    p.set_defaults(func=cmd_overview)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"⚠️ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
