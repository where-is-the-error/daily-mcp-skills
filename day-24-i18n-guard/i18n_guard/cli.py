"""CLI — audit · fix · compare · rules.

    i18n-guard audit examples/broken --glossary examples/glossary.json
    i18n-guard fix examples/broken --out /tmp/i18n-fixed
    i18n-guard compare examples/broken examples/fixed

종료 코드: 0 통과 · 1 주의 · 2 보류 · 3 오류
"""

from __future__ import annotations

import argparse
import json
import sys

from . import report
from .audit import audit, compare
from .fix import apply_plan
from .loader import load_catalog


def _audit(args) -> int:
    try:
        catalog = load_catalog(args.path, source=args.source or "",
                               glossary=args.glossary or "", budgets=args.budgets or "")
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    result = audit(catalog)
    if args.json:
        payload = {
            "root": str(catalog.root), "source": catalog.source_locale,
            "score": result.score, "verdict": result.verdict,
            "counts": result.counts(), "stats": result.stats,
            "findings": [finding.__dict__ for finding in result.findings[:args.limit]],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    else:
        print(report.render_summary(result, limit=args.limit))
    return {"통과": 0, "주의": 1, "보류": 2}.get(result.verdict, 1)


def _fix(args) -> int:
    try:
        catalog = load_catalog(args.path, source=args.source or "",
                               glossary=args.glossary or "", budgets=args.budgets or "")
        result = apply_plan(catalog, args.out)
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    print(report.render_apply(result))
    return 0 if not result.errors else 3


def _compare(args) -> int:
    try:
        first = audit(load_catalog(args.before, source=args.source or ""))
        second = audit(load_catalog(args.after, source=args.source or
                                    first.catalog.source_locale))
    except (OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    print(report.render_compare(compare(first, second)))
    return 0


def _rules(args) -> int:
    print(report.render_rules(args.area or ""))
    return 0


def _rule(args) -> int:
    print(report.render_rule(args.rule))
    return 0 if report.render_rule(args.rule).startswith(("■", "▲", "·")) else 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="i18n-guard",
                                     description="번역 파일을 배포 전에 재는 검사기")
    sub = parser.add_subparsers(dest="command", required=True)

    audit_parser = sub.add_parser("audit", help="점수·판정·발견")
    audit_parser.add_argument("path")
    audit_parser.add_argument("--source", default="")
    audit_parser.add_argument("--glossary", default="")
    audit_parser.add_argument("--budgets", default="")
    audit_parser.add_argument("--json", action="store_true")
    audit_parser.add_argument("--limit", type=int, default=12)
    audit_parser.set_defaults(func=_audit)

    fix_parser = sub.add_parser("fix", help="빠진 키만 새 폴더에 추가")
    fix_parser.add_argument("path")
    fix_parser.add_argument("--out", required=True)
    fix_parser.add_argument("--source", default="")
    fix_parser.add_argument("--glossary", default="")
    fix_parser.add_argument("--budgets", default="")
    fix_parser.set_defaults(func=_fix)

    compare_parser = sub.add_parser("compare", help="전/후 카탈로그 비교")
    compare_parser.add_argument("before")
    compare_parser.add_argument("after")
    compare_parser.add_argument("--source", default="")
    compare_parser.set_defaults(func=_compare)

    rules_parser = sub.add_parser("rules", help="규칙 목록")
    rules_parser.add_argument("--area", default="")
    rules_parser.set_defaults(func=_rules)

    rule_parser = sub.add_parser("rule", help="규칙 하나 설명")
    rule_parser.add_argument("rule")
    rule_parser.set_defaults(func=_rule)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
