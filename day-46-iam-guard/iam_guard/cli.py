"""iam-guard CLI — check · fix · gate · explain · expand · trust · size · diff · rules."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .actions import LEVEL_KO, LEVEL_ORDER, get_db, parse_pattern
from .audit import audit_file, audit_policy, compare_audits, summarize
from .diff import diff_documents, diff_lines
from .fix import plan_fixes, write_fixed
from .policy import CONTEXT_CHOICES, KIND_CHOICES, load_file, load_text
from .report import (
    action_lines,
    area_lines,
    catalog_lines,
    compare_lines,
    condition_lines,
    explain_lines,
    finding_lines,
    grouped_lines,
    header,
    overview_lines,
    principal_lines,
    resource_lines,
    size_lines,
    statement_lines,
    trust_lines,
    wildcard_lines,
)
from .rule_defs import AREA_ORDER, RULE_COUNT, RULES


def _add_load(p: argparse.ArgumentParser) -> None:
    p.add_argument("--kind", default="auto", choices=KIND_CHOICES,
                   help="정책 종류 (auto 면 문장을 보고 정한다)")
    p.add_argument("--context", default="managed", choices=CONTEXT_CHOICES,
                   help="크기 상한 기준 (기본 managed 6,144자)")


def cmd_check(args) -> int:
    doc, result = audit_file(args.path, kind=args.kind, context=args.context)
    if args.json:
        payload = {
            "file": doc.name, "kind": result.kind, "context": result.context,
            "score": result.score, "verdict": result.verdict, "counts": result.counts,
            "stats": result.stats,
            "findings": [{"rule": f.rule, "area": f.area, "severity": f.severity,
                          "line": f.line, "stmt": f.stmt, "field": f.field, "detail": f.detail,
                          "title": RULES[f.rule].title} for f in result.findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return result.exit_code()
    print(header(doc, result))
    print(result.summary_line())
    if args.areas:
        print()
        print("## 영역")
        for line in area_lines(result):
            print(line)
    print()
    if args.area or args.severity:
        findings = [f for f in result.findings
                    if (not args.area or f.area == args.area)
                    and (not args.severity or f.severity == args.severity)]
        sub = summarize(findings, None)
        for line in finding_lines(sub, limit=args.limit, offset=args.offset):
            print(line)
    elif args.grouped:
        for line in grouped_lines(result, limit=args.limit):
            print(line)
    else:
        for line in finding_lines(result, limit=args.limit, offset=args.offset):
            print(line)
    return result.exit_code()


def cmd_fix(args) -> int:
    doc = load_file(args.path, kind=args.kind, context=args.context)
    try:
        plan = plan_fixes(doc)
    except ValueError as exc:
        print(f"오류: {exc}")
        return 1
    if args.dry:
        if not plan.changes:
            print("고칠 것이 없습니다")
            return 0
        print(f"자동 수정 {len(plan.changes)}건 (--out 으로 새 파일에 쓴다)")
        for c in plan.changes:
            print(f"  [{c.rule}] {c.detail}")
        return 0
    if not args.out:
        print("오류: --out 새 파일 경로가 필요합니다 (원본은 고치지 않습니다)")
        return 1
    try:
        res = write_fixed(doc, args.out)
    except (FileExistsError, ValueError) as exc:
        print(f"오류: {exc}")
        return 1
    if args.json:
        print(json.dumps({
            "path": res.path, "changes": [{"rule": c.rule, "detail": c.detail} for c in res.changes],
            "before": {"score": res.before.score, "verdict": res.before.verdict, "counts": res.before.counts},
            "after": {"score": res.after.score, "verdict": res.after.verdict, "counts": res.after.counts},
            "comparison": {"resolved_rules": res.comparison.resolved_rules,
                           "new_rules": res.comparison.new_rules,
                           "remaining_rules": res.comparison.remaining_rules},
        }, ensure_ascii=False, indent=2))
        return res.after.exit_code()
    print(f"새 파일에 썼습니다 — {res.path} · 자동 적용 {len(res.changes)}건")
    for c in res.changes[:20]:
        print(f"  [{c.rule}] {c.detail}")
    if len(res.changes) > 20:
        print(f"  … 외 {len(res.changes) - 20}건")
    for line in compare_lines(res.comparison):
        print(line)
    return res.after.exit_code()


def cmd_gate(args) -> int:
    doc, result = audit_file(args.path, kind=args.kind, context=args.context)
    if args.json:
        print(json.dumps({"file": doc.name, "verdict": result.verdict, "score": result.score,
                          "counts": result.counts, "exit": result.exit_code()},
                         ensure_ascii=False))
        return result.exit_code()
    if result.verdict == "pass":
        print(f"GATE: 통과 (PASS) · 점수 {result.score}/100 · {doc.name}")
    elif result.verdict == "warn":
        print(f"GATE: 주의 (WARN) · 점수 {result.score}/100 · 막음 {result.counts['block']} · 주의 {result.counts['warn']} · {doc.name}")
    else:
        print(f"GATE: 보류 (FAIL) · 점수 {result.score}/100 · 막음 {result.counts['block']} · 확인 {result.counts['hold']} · {doc.name}")
    for line in finding_lines(result, limit=5):
        print("  " + line)
    return result.exit_code()


def _explain_action(value: str) -> int:
    db = get_db()
    if db.error:
        print(f"오류: {db.error}")
        return 1
    pat = parse_pattern(value)
    if not pat.valid:
        print(f"'{value}' — {pat.error}")
        return 1
    if pat.is_all:
        perm = [e for e in db.list if "P" in e.levels]
        print(f"\"*\" = 전체 액션 {len(db.list):,}개 · 서비스 {len(db.services)}개 · 권한 관리 {len(perm):,}개")
        print("예: " + ", ".join(e.name for e in perm[:5]))
        return 0
    if not db.has_service(pat.service):
        sug = db.service_suggest(pat.service)
        print(f"서비스 '{pat.service}' 를 모른다" + (f" · 혹시 {', '.join(sug)}?" if sug else ""))
        return 1
    if pat.wildcard_kind == "":
        entry = db.lookup(f"{pat.service}:{pat.action}")
        if entry is None:
            sug = db.suggest(pat.service, pat.action)
            print(f"'{pat.service}:{pat.action}' — 그 서비스에 없는 액션이다"
                  + (f" · 혹시 {', '.join(sug)}?" if sug else " · 비슷한 액션 없음"))
            return 1
        levels = " · ".join(f"{LEVEL_KO[c]}({c})" for c in LEVEL_ORDER if c in entry.levels)
        print(f"{entry.name} — 접근 수준 {levels or '모름'}")
        if entry.name != f"{pat.service}:{pat.action}":
            print(f"정본 표기: {entry.name} (대소문자는 액션 이름을 가리지 않는다)")
        if "P" in entry.levels:
            print("권한 관리(Permissions management) 액션 — 권한을 바꿀 수 있다")
        return 0
    entries = db.expand(pat.service, pat.action)
    if not entries:
        print(f"'{value}' 와 맞는 액션이 없다")
        return 1
    counts = {c: sum(1 for e in entries if c in e.levels) for c in LEVEL_ORDER}
    print(f"{value} → {len(entries)}개 액션")
    print("접근 수준: " + " · ".join(f"{LEVEL_KO[c]} {counts[c]}" for c in LEVEL_ORDER if counts[c]))
    perm = [e.name for e in entries if "P" in e.levels]
    if perm:
        print(f"권한 관리 {len(perm)}개: {', '.join(perm[:5])}" + (f" 외 {len(perm) - 5}개" if len(perm) > 5 else ""))
    print("예: " + ", ".join(e.name for e in entries[:6]) + (" …" if len(entries) > 6 else ""))
    return 0


def cmd_explain(args) -> int:
    return _explain_action(args.value)


def cmd_expand(args) -> int:
    return _explain_action(args.pattern)


def cmd_rules(args) -> int:
    if args.area and args.area not in AREA_ORDER:
        print(f"오류: 모르는 영역 {args.area!r} — {' · '.join(AREA_ORDER)}")
        return 1
    for line in catalog_lines(args.area):
        print(line)
    return 0


def cmd_explain_rule(args) -> int:
    if args.rule not in RULES:
        print(f"오류: 모르는 규칙 {args.rule!r}")
        return 1
    for line in explain_lines(args.rule):
        print(line)
    return 0


def cmd_overview(args) -> int:
    for line in overview_lines():
        print(line)
    print(f"규칙 {RULE_COUNT}종 · 버전 {__version__}")
    return 0


def cmd_trust(args) -> int:
    doc = load_file(args.path, kind=args.kind, context=args.context)
    result = audit_policy(doc)
    for line in trust_lines(doc):
        print(line)
    print(result.summary_line())
    for line in finding_lines(result, limit=args.limit):
        print(line)
    return result.exit_code()


def cmd_size(args) -> int:
    doc = load_file(args.path, kind=args.kind, context=args.context)
    for line in size_lines(doc):
        print(line)
    result = audit_policy(doc)
    if result.counts["block"] or result.counts["warn"]:
        print(result.summary_line())
    return 0


def cmd_diff(args) -> int:
    base = load_file(args.base, kind=args.kind, context=args.context)
    current = load_file(args.current, kind=args.kind, context=args.context)
    result = diff_documents(base, current)
    for line in diff_lines(result):
        print(line)
    return 0


def cmd_actions(args) -> int:
    doc = load_file(args.path, kind=args.kind, context=args.context)
    for line in action_lines(doc, get_db(), limit=args.limit):
        print(line)
    return 0


def cmd_report(args) -> int:
    """한 파일의 문장·액션·리소스·주체·조건을 한 번에."""
    doc = load_file(args.path, kind=args.kind, context=args.context)
    result = audit_policy(doc)
    db = get_db()
    print(header(doc, result))
    print(result.summary_line())
    print("\n## 문장")
    print("\n".join(statement_lines(doc, limit=args.limit)))
    print("\n## 와일드카드")
    print("\n".join(wildcard_lines(doc, db, limit=args.limit)))
    print("\n## 리소스")
    print("\n".join(resource_lines(doc, limit=args.limit)))
    print("\n## 주체")
    print("\n".join(principal_lines(doc, limit=args.limit)))
    print("\n## 조건")
    print("\n".join(condition_lines(doc, limit=args.limit)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iam-guard",
        description="AWS IAM 정책 JSON 을 붙이기 전에 읽는 MCP — 읽기 전용 · 오프라인",
    )
    parser.add_argument("--version", action="version", version=f"iam-guard {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="정책 하나를 읽고 점수·판정·지적을 낸다")
    p.add_argument("path")
    _add_load(p)
    p.add_argument("--json", action="store_true")
    p.add_argument("--areas", action="store_true", help="영역별 집계")
    p.add_argument("--area", default="", help="이 영역만")
    p.add_argument("--severity", default="", choices=["", "block", "warn", "note", "hold"])
    p.add_argument("--grouped", action="store_true", help="규칙별로 묶어 보기")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--offset", type=int, default=0)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("fix", help="뜻이 보존되는 수정만 새 파일에 쓴다")
    p.add_argument("path")
    _add_load(p)
    p.add_argument("--out", default="", help="새 파일 경로 (이미 있으면 거부)")
    p.add_argument("--dry", action="store_true", help="쓸 내용만 보여 준다")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fix)

    p = sub.add_parser("gate", help="통과/주의/보류 판정만 (exit 0/1/2)")
    p.add_argument("path")
    _add_load(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("explain", help="액션 이름 하나를 설명한다 (와일드카드 펼치기 포함)")
    p.add_argument("value")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("expand", help="액션 패턴을 실제 액션 목록으로 펼친다")
    p.add_argument("pattern")
    p.set_defaults(func=cmd_expand)

    p = sub.add_parser("actions", help="정책 파일의 액션을 하나씩 설명한다")
    p.add_argument("path")
    _add_load(p)
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_actions)

    p = sub.add_parser("report", help="문장·와일드카드·리소스·주체·조건 보고서")
    p.add_argument("path")
    _add_load(p)
    p.add_argument("--limit", type=int, default=15)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("trust", help="신뢰 정책 보고서")
    p.add_argument("path")
    _add_load(p)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_trust)

    p = sub.add_parser("size", help="정책 크기와 상한까지 남은 자리")
    p.add_argument("path")
    _add_load(p)
    p.set_defaults(func=cmd_size)

    p = sub.add_parser("diff", help="두 정책 문서의 차이")
    p.add_argument("base")
    p.add_argument("current")
    _add_load(p)
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("rules", help="규칙 목록")
    p.add_argument("--area", default="")
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("explain-rule", help="규칙 하나 설명")
    p.add_argument("rule")
    p.set_defaults(func=cmd_explain_rule)

    p = sub.add_parser("overview", help="무엇을 보고 무엇을 안 보는지")
    p.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (FileNotFoundError, ValueError) as exc:
        print(f"오류: {exc}")
        return 1
    except BrokenPipeError:  # pragma: no cover
        return 0


if __name__ == "__main__":
    sys.exit(main())
