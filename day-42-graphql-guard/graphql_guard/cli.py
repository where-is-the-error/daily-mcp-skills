"""CLI — `graphql-guard check <폴더>` · `metrics` · `diff` · `fix` · `catalog` · `explain` · `overview`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report as report_mod
from .bundle import Bundle, load_bundle_dir
from .parser import parse_document
from .rule_defs import AREA_ORDER, RULES
from .schema import build_schema
from .diff import compare_schemas


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="graphql-guard",
                                     description="GraphQL 스키마·쿼리 문서를 배포 전에 읽는다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="묶음(schema.graphql · operations/ · baseline.graphql · policy.json)을 읽어 점수·판정·걸린 규칙")
    check.add_argument("path", help="묶음 폴더")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--metrics", action="store_true", help="오퍼레이션 지표 표")
    check.add_argument("--diff", action="store_true", help="기준선 대비 호환성 변화")
    check.add_argument("--types", action="store_true", help="타입 목록")
    check.add_argument("--plan", action="store_true", help="고치기 계획(자동/사람)")
    check.add_argument("--verification", action="store_true", help="검증 계획")

    metrics = sub.add_parser("metrics", help="오퍼레이션별 깊이·비용·별칭·목록 지표")
    metrics.add_argument("path")
    metrics.add_argument("--json", action="store_true")

    diff = sub.add_parser("diff", help="기준선 스키마와 새 스키마의 호환성 변화")
    diff.add_argument("baseline", help="기준선 SDL 파일")
    diff.add_argument("current", help="새 SDL 파일")
    diff.add_argument("--json", action="store_true")
    diff.add_argument("--limit", type=int, default=30)

    fix = sub.add_parser("fix", help="자동 수정본을 새 폴더에 쓰고 다시 잰다 (원본 불변)")
    fix.add_argument("path", help="묶음 폴더")
    fix.add_argument("--out", required=True, help="새 출력 폴더 (없거나 비어 있어야 함)")

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area", choices=AREA_ORDER)
    catalog.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    sub.add_parser("overview", help="이 도구가 무엇을 하고 무엇을 하지 않는지")
    return parser


def _exit_code(result: audit_mod.AuditResult) -> int:
    return {"pass": 0, "warn": 1, "hold": 2}[result.verdict]


def _load_dir(path: str) -> Bundle:
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise SystemExit(f"폴더가 아닙니다: {p}")
    bundle = Bundle()
    load_bundle_dir(bundle, p)
    return bundle


def _read_sdl(path: str) -> tuple[str, object]:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise SystemExit(f"파일이 없습니다: {p}")
    text = p.read_text(encoding="utf-8", errors="replace")
    doc = parse_document(text, p.name)
    return p.name, build_schema([(p.name, doc)])


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "check":
        bundle = _load_dir(args.path)
        result = audit_mod.audit_bundle(bundle)
        if args.json:
            print(report_mod.json_dumps(result.to_dict()))
            return _exit_code(result)
        print(report_mod.audit_text(bundle, result, limit=args.limit, grouped=args.grouped))
        if args.metrics:
            print()
            print(report_mod.metrics_text(result))
        if args.diff:
            print()
            print(report_mod.diff_changes_text(result.diff_changes, limit=args.limit))
        if args.types:
            print()
            print(report_mod.types_text(result))
        if args.plan:
            print()
            print(report_mod.plan_text(fix_mod.harden_plan(result)))
        if args.verification:
            print()
            print(report_mod.verification_text(fix_mod.verification_plan(bundle)))
        return _exit_code(result)

    if args.command == "metrics":
        bundle = _load_dir(args.path)
        result = audit_mod.audit_bundle(bundle)
        if args.json:
            print(report_mod.json_dumps([m.to_dict() for m in result.metrics]))
        else:
            print(report_mod.metrics_text(result))
        return _exit_code(result)

    if args.command == "diff":
        try:
            base_name, base_model = _read_sdl(args.baseline)
            new_name, new_model = _read_sdl(args.current)
        except Exception as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 3
        changes = compare_schemas(base_model, new_model)
        if args.json:
            print(report_mod.json_dumps([c.to_dict() for c in changes]))
        else:
            print(report_mod.diff_changes_text(changes, limit=args.limit))
        return 2 if any(c.kind == "breaking" for c in changes) else (1 if any(c.kind == "dangerous" for c in changes) else 0)

    if args.command == "fix":
        bundle = _load_dir(args.path)
        try:
            outcome = fix_mod.fix_bundle(bundle, args.out)
        except Exception as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 3
        print(f"새 폴더: {outcome.path}")
        print(f"자동 수정 {len(outcome.changes)}개" + (":" if outcome.changes else ""))
        for c in outcome.changes:
            print(f"  - {c}")
        if outcome.before and outcome.after and outcome.diff is not None:
            print(report_mod.compare_text(outcome.before, outcome.after))
            if outcome.after.findings:
                print("남은 것(앞부분):")
                print("\n".join(report_mod.finding_lines(outcome.after, limit=12)))
        print("한계: " + " · ".join(report_mod.LIMITATIONS[:3]))
        return _exit_code(outcome.after) if outcome.after else 0

    if args.command == "catalog":
        if args.json:
            print(report_mod.json_dumps([
                {"id": r, "area": RULES[r].area, "severity": RULES[r].severity,
                 "title": RULES[r].title, "fixable": RULES[r].fixable} for r in RULES]))
        else:
            print(report_mod.catalog_text(args.area))
        return 0

    if args.command == "explain":
        if args.rule not in RULES:
            print(f"그런 규칙이 없습니다: {args.rule}", file=sys.stderr)
            return 3
        print(report_mod.explain_text(args.rule))
        return 0

    if args.command == "overview":
        print(report_mod.overview_text(22))
        return 0
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
