"""CLI — `proto-guard check <폴더>` · `lint` · `diff` · `surface` · `fix` · `catalog` · `explain` · `overview`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import fix as fix_mod
from . import report as report_mod
from .audit import audit_bundle
from .bundle import Bundle, _iter_proto_files, _read_text, add_source, build, load_bundle_dir
from .diff import classify, diff_bundle
from .rule_defs import AREA_ORDER, RULE_COUNT, RULES
from .surface import mcp_tools, schema_by_name, surface_summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="proto-guard",
                                     description="Protobuf/gRPC 스키마를 배포 전에 읽는다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="묶음(protos/ · baseline/)을 읽어 점수·판정·걸린 규칙")
    check.add_argument("path", help="묶음 폴더")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--diff", action="store_true", help="기준선 대비 호환성 변화")
    check.add_argument("--surface", action="store_true", help="MCP 툴 투영 요약")
    check.add_argument("--plan", action="store_true", help="고치기 계획(자동/사람)")

    lint = sub.add_parser("lint", help="기준선 없이 현재 파일만 검사")
    lint.add_argument("path")
    lint.add_argument("--json", action="store_true")
    lint.add_argument("--limit", type=int, default=20)
    lint.add_argument("--area", choices=AREA_ORDER)

    diff = sub.add_parser("diff", help="기준선과 새 스키마의 호환성 변화")
    diff.add_argument("baseline", help="기준선 .proto 폴더/파일 또는 baseline/ 이 있는 묶음 폴더")
    diff.add_argument("current", nargs="?", help="새 .proto 폴더/파일 (생략하면 baseline 이 있는 묶음)")
    diff.add_argument("--json", action="store_true")
    diff.add_argument("--limit", type=int, default=30)

    surface = sub.add_parser("surface", help="ProtoJSON JSON Schema · MCP 툴 투영")
    surface.add_argument("path")
    surface.add_argument("--message", help="이 메시지의 JSON Schema")
    surface.add_argument("--json", action="store_true")

    fix = sub.add_parser("fix", help="자동 수정본을 새 폴더에 쓰고 다시 잰다 (원본 불변)")
    fix.add_argument("path")
    fix.add_argument("--out", required=True)

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area", choices=AREA_ORDER)
    catalog.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    sub.add_parser("overview", help="이 도구가 무엇을 하고 무엇을 하지 않는지")
    return parser


def _exit_code(verdict: str) -> int:
    return {"pass": 0, "warn": 1, "hold": 2}[verdict]


def _load_sources_into(bundle: Bundle, target: str, baseline: bool) -> None:
    p = Path(target).expanduser().resolve()
    if p.is_file():
        add_source(bundle, p.name, _read_text(p), baseline=baseline)
        return
    if not p.is_dir():
        raise SystemExit(f"경로가 없습니다: {p}")
    for fp in _iter_proto_files(p):
        rel = fp.relative_to(p).as_posix()
        (bundle.baseline_sources if baseline else bundle.sources)[rel] = _read_text(fp)
    build(bundle)


def _load_diff_pair(a: str, b: str | None) -> Bundle:
    pa = Path(a).expanduser().resolve()
    if b is None:
        bundle = load_bundle_dir(pa)
        if not bundle.has_baseline:
            raise SystemExit(f"기준선이 없습니다: {pa} (baseline/ 폴더 또는 기준선·새 경로 두 개)")
        return bundle
    bundle = Bundle()
    _load_sources_into(bundle, a, baseline=True)
    _load_sources_into(bundle, b, baseline=False)
    return bundle


def cmd_check(args) -> int:
    bundle = load_bundle_dir(args.path)
    result = audit_bundle(bundle)
    if args.json:
        payload = {"header": report_mod.header(bundle, result), **result.to_dict()}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return _exit_code(result.verdict)
    lines = [report_mod.header(bundle, result), result.summary_line(), result.diff.summary_line()]
    if args.grouped:
        lines.extend(report_mod.grouped_lines(result))
    else:
        lines.extend(report_mod.finding_lines(result, limit=args.limit))
    if args.diff:
        lines.append("")
        lines.append("## 기준선 대비")
        lines.extend(report_mod.diff_lines(result.diff, limit=args.limit))
    if args.surface:
        summary = surface_summary(bundle.model)
        lines.append("")
        lines.append(f"## MCP 표면 — 툴 {summary['tools']}개 · 스트리밍 제외 {summary['streaming_skipped']}개")
        for tool in mcp_tools(bundle.model):
            lines.append(f"  {tool['name']} — {tool['description'] or '(설명 없음)'}")
    if args.plan:
        items = fix_mod.plan_fixes(bundle, result)
        auto = [i for i in items if i.auto]
        lines.append("")
        lines.append(f"## 고치기 계획 — 자동 {len(auto)}건 · 사람 {len(items) - len(auto)}건")
        for it in items[:args.limit]:
            tag = "자동" if it.auto else "사람"
            lines.append(f"  [{tag}] {it.rule}: {it.description} ({it.file} 줄 {it.line})")
    print("\n".join(lines))
    return _exit_code(result.verdict)


def cmd_lint(args) -> int:
    from .audit import summarize
    from .lint import lint_bundle
    bundle = load_bundle_dir(args.path)
    lint_findings = lint_bundle(bundle)
    result = summarize(lint_findings)
    result.lint = lint_findings
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return _exit_code(result.verdict)
    lines = [report_mod.header(bundle, result), result.summary_line()]
    lines.extend(report_mod.finding_lines(lint_findings, limit=args.limit, area=args.area))
    print("\n".join(lines))
    return _exit_code(result.verdict)


def cmd_diff(args) -> int:
    bundle = _load_diff_pair(args.baseline, args.current)
    result = diff_bundle(bundle)
    if args.json:
        payload = {
            "breaking": result.breaking, "dangerous": result.dangerous,
            "compatible": result.compatible, "hold": result.hold,
            "has_baseline": result.has_baseline,
            "findings": [{**f.to_dict(), "class": classify(f)} for f in result.findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("\n".join(report_mod.diff_lines(result, limit=args.limit)))
    if not result.has_baseline or result.hold:
        return 2
    if result.breaking:
        return 2
    if result.dangerous:
        return 1
    return 0


def cmd_surface(args) -> int:
    bundle = load_bundle_dir(args.path)
    model = bundle.model
    if args.message:
        schema = schema_by_name(model, args.message)
        print(json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=False))
        return 0
    tools = mcp_tools(model)
    summary = surface_summary(model)
    if args.json:
        print(json.dumps({"summary": summary, "tools": tools}, ensure_ascii=False, indent=2))
        return 0
    lines = [f"MCP 툴 {summary['tools']}개 (스트리밍 제외 {summary['streaming_skipped']}개)"
             + (f" · 이름 충돌: {', '.join(summary['collisions'])}" if summary["collisions"] else "")]
    for tool in tools:
        ann = tool["annotations"]
        hints = ", ".join(k.replace("Hint", "") for k, v in ann.items() if v and k.endswith("Hint"))
        props = tool["inputSchema"].get("properties", {})
        lines.append(f"  {tool['name']} ({tool['service'].rsplit('.', 1)[-1]}.{tool['method']}) "
                     f"입력 필드 {len(props)} · {hints or '힌트 없음'}")
        lines.append(f"    {tool['description'] or '(설명 없음)'}")
    print("\n".join(lines))
    return 0


def cmd_fix(args) -> int:
    try:
        outcome = fix_mod.write_fixed(args.path, args.out)
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    before, after = outcome["before"], outcome["after"]
    comp = outcome["comparison"]
    print(f"고친 폴더: {outcome['out']}")
    print(f"before: {before.summary_line()}")
    print(f"after : {after.summary_line()}")
    print(f"자동 적용 {len(outcome['applied'])}건 · 바뀐 파일 {len(outcome['files_changed'])}개")
    for it in outcome["applied"]:
        print(f"  자동 [{it.rule}] {it.description} ({it.file} 줄 {it.line})")
    print(f"해결 규칙 {comp['resolved_rule_count']}종 (지적 {comp['resolved_finding_count']}건) · "
          f"새로 생김(막음·주의) {len(comp['new_rules'])}종 · 호환 참고 {len(comp['new_notes'])}종")
    return _exit_code(after.verdict)


def cmd_catalog(args) -> int:
    if args.json:
        payload = []
        for r in RULES.values():
            if args.area and r.area != args.area:
                continue
            payload.append({"id": r.id, "area": r.area, "severity": r.severity,
                            "summary": r.summary, "fixable": r.fixable})
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print("\n".join(report_mod.catalog_lines(args.area)))
    return 0


def cmd_explain(args) -> int:
    print("\n".join(report_mod.explain_lines(args.rule)))
    return 0


def cmd_overview(args) -> int:
    print("\n".join(report_mod.overview_lines()))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "check": cmd_check, "lint": cmd_lint, "diff": cmd_diff, "surface": cmd_surface,
        "fix": cmd_fix, "catalog": cmd_catalog, "explain": cmd_explain, "overview": cmd_overview,
    }
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
