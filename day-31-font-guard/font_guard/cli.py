"""CLI — 사람이 터미널에서 쓰는 입구.

    font-guard check site/fonts.css --html site/index.html
    font-guard font JetBrainsMono-Regular.ttf --text "가나다 ABC 123"
    font-guard fix site/fonts.css --out site/fonts.fixed.css --html site/index.html
    font-guard rules --area license
    font-guard catalog
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit as audit_mod
from . import report
from . import rules as rules_mod
from . import text as text_mod
from .bundle import Workspace, compare_faces, overview
from .face import Face
from .site import Site


def _workspace(args) -> Workspace:
    workspace = Workspace()
    workspace.open_site(args.css, text=args.text or "", html_path=args.html)
    return workspace


def cmd_check(args) -> int:
    workspace = _workspace(args)
    site = workspace.needs_site()
    print(report.audit_report(workspace.needs_audit(), per_area=args.limit))
    if args.json:
        print(json.dumps(workspace.needs_audit().summary(), ensure_ascii=False, indent=2))
    print()
    print(report.table_report(workspace.needs_audit()))
    audit = workspace.needs_audit()
    return 0 if audit.verdict == "pass" else (2 if audit.verdict == "hold" else 1)


def cmd_font(args) -> int:
    face = Face.load(args.path)
    print(report.font_report(face, text=args.text or ""))
    if args.text:
        profile = text_mod.profile_text(text_mod.load_text(args.text))
        coverage = [code for code in sorted(profile.codepoints) if face.covers(code)]
        print(f"덮는 글자 {len(coverage)}/{profile.unique}")
    return 0


def cmd_site(args) -> int:
    workspace = _workspace(args)
    print(report.site_report(workspace.needs_site()))
    return 0


def cmd_coverage(args) -> int:
    workspace = _workspace(args)
    print(report.coverage_report(workspace.needs_site()))
    return 0


def cmd_license(args) -> int:
    workspace = _workspace(args)
    print(report.license_report(workspace.needs_site()))
    return 0


def cmd_fix(args) -> int:
    workspace = _workspace(args)
    print(report.audit_report(workspace.needs_audit(), per_area=3))
    print()
    print(workspace.plan_text())
    print()
    record = workspace.write_fixed(args.out, display=args.display)
    print(f"새 CSS: {record['path']}")
    for change in record["changes"]:
        print(f"  - {change}")
    comparison = record["comparison"]
    print(f"전 {comparison['before_score']}/100 {comparison['before_verdict']} → "
          f"후 {comparison['after_score']}/100 {comparison['after_verdict']}")
    if comparison["fixed"]:
        print("사라진 규칙: " + ", ".join(comparison["fixed"]))
    if comparison["remaining"]:
        print("남은 규칙: " + ", ".join(comparison["remaining"]))
    if args.required:
        print("쓰는 글자 파일: " + workspace.write_required(args.required))
    return 0 if comparison["after_verdict"] == "pass" else 2


def cmd_rules(args) -> int:
    specs = rules_mod.rule_catalog(args.area)
    for spec in specs:
        print(f"{spec.id:28s} {rules_mod.SEVERITY_LABEL[spec.severity]}  {spec.title}")
    print(f"\n{len(specs)}종")
    return 0


def cmd_explain(args) -> int:
    spec = rules_mod.RULES.get(args.rule)
    if spec is None:
        print(f"그런 규칙이 없습니다: {args.rule}", file=sys.stderr)
        return 1
    print(f"[{spec.id}] {spec.title}")
    print(f"영역 {spec.area} · 심각도 {rules_mod.SEVERITY_LABEL[spec.severity]}")
    print(f"왜: {spec.why}")
    print(f"괜찮은 때: {spec.fine_when}")
    print(f"고치기: {spec.fix}")
    return 0


def cmd_compare(args) -> int:
    left = Face.load(args.left)
    right = Face.load(args.right)
    print(compare_faces(left, right))
    return 0


def cmd_compare_css(args) -> int:
    workspace = _workspace(args)
    print(workspace.compare_text(args.other, text=args.text or ""))
    return 0


def cmd_catalog(args) -> int:
    print(overview())
    print()
    for area in rules_mod.AREA_LABEL:
        specs = rules_mod.rule_catalog(area)
        print(f"{area} ({len(specs)}종)")
        for spec in specs:
            print(f"  {rules_mod.SEVERITY_LABEL[spec.severity]} {spec.id} — {spec.title}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="font-guard",
                                     description="웹폰트를 올리기 전에 재는 도구")
    parser.add_argument("--version", action="version", version="font-guard 0.1.0")
    sub = parser.add_subparsers(dest="command")

    def site_args(target: argparse.ArgumentParser) -> None:
        target.add_argument("css", help="CSS 파일 경로")
        target.add_argument("--text", default="", help="쓰는 글(문자열 또는 파일 경로)")
        target.add_argument("--html", default=None, help="HTML 파일(글자·굵게 신호를 여기서)")
        target.add_argument("--limit", type=int, default=6)

    check = sub.add_parser("check", help="사이트 감사")
    site_args(check)
    check.add_argument("--json", action="store_true", help="요약을 JSON 으로도")
    check.set_defaults(func=cmd_check)

    font = sub.add_parser("font", help="폰트 파일 하나")
    font.add_argument("path")
    font.add_argument("--text", default="")
    font.set_defaults(func=cmd_font)

    site = sub.add_parser("site", help="CSS·글·폰트 배선 보기")
    site_args(site)
    site.set_defaults(func=cmd_site)

    coverage = sub.add_parser("coverage", help="글자 덮음")
    site_args(coverage)
    coverage.set_defaults(func=cmd_coverage)

    license_parser = sub.add_parser("license", help="라이선스 비트·문장")
    site_args(license_parser)
    license_parser.set_defaults(func=cmd_license)

    fix = sub.add_parser("fix", help="CSS 를 고쳐 새 파일로 쓰고 다시 잰다")
    site_args(fix)
    fix.add_argument("--out", default="fonts.fixed.css")
    fix.add_argument("--display", default="swap")
    fix.add_argument("--required", default="", help="쓰는 글자 목록을 저장할 경로")
    fix.set_defaults(func=cmd_fix)

    rules = sub.add_parser("rules", help="규칙 목록")
    rules.add_argument("--area", default="")
    rules.set_defaults(func=cmd_rules)

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")
    explain.set_defaults(func=cmd_explain)

    compare = sub.add_parser("compare", help="폰트 두 개 비교")
    compare.add_argument("left")
    compare.add_argument("right")
    compare.set_defaults(func=cmd_compare)

    compare_css = sub.add_parser("compare-css", help="CSS 두 개(전/후) 비교")
    site_args(compare_css)
    compare_css.add_argument("other")
    compare_css.set_defaults(func=cmd_compare_css)

    catalog = sub.add_parser("catalog", help="전체 규칙 카탈로그")
    catalog.set_defaults(func=cmd_catalog)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
