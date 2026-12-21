"""Command line — check · fetch · csp · hsts · cookies · frame · cors · fix · compare · rules · explain."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod


def _print_full(audit, limit: int) -> None:
    print(report.header(audit))
    print(report.summary(audit))
    print()
    print(report.group_table(audit))
    print()
    print(report.findings(audit, limit=limit))
    print()
    print("[CSP]")
    print(report.csp_text(audit))
    print()
    print("[HSTS]")
    print(report.hsts_text(audit))
    print()
    print("[쿠키]")
    print(report.cookie_text(audit))
    print()
    print("[프레임 보호]")
    print(report.frame_text(audit))
    print()
    print("[나머지 헤더]")
    print(report.browser_text(audit))
    print()
    print("[CORS]")
    print(report.cors_text(audit))
    print()
    print("[노출·폐기·캐시]")
    print(report.disclosure_text(audit))
    print()
    print(report.LIMITS)


def _audit_from_args(args) -> audit_mod.Audit:
    return audit_mod.audit_file(args.file, host=args.host or None, scheme=args.scheme or None,
                                origin=args.origin or None, now=args.now or None)


def cmd_check(args) -> int:
    audit = _audit_from_args(args)
    if args.json:
        print(report.to_json(audit))
        return 0
    _print_full(audit, args.limit)
    return 0


def cmd_fetch(args) -> int:
    audit = audit_mod.fetch_headers(args.url, allow_private=args.allow_private,
                                    origin=args.origin or None, now=args.now or None)
    if args.json:
        print(report.to_json(audit))
        return 0
    _print_full(audit, args.limit)
    return 0


def cmd_csp(args) -> int:
    audit = _audit_from_args(args)
    if args.directive:
        print(report.csp_effective_text(audit, args.directive))
    else:
        print(report.csp_text(audit))
    return 0


def cmd_hsts(args) -> int:
    print(report.hsts_text(_audit_from_args(args)))
    return 0


def cmd_cookies(args) -> int:
    audit = _audit_from_args(args)
    print(report.cookie_text(audit))
    if audit.by_group("cookie"):
        print()
        print(report.findings(audit, groups=["cookie"], limit=args.limit))
    return 0


def cmd_frame(args) -> int:
    print(report.frame_text(_audit_from_args(args)))
    return 0


def cmd_cors(args) -> int:
    print(report.cors_text(_audit_from_args(args)))
    return 0


def cmd_fix(args) -> int:
    audit = _audit_from_args(args)
    csp_value = None
    if args.csp_file:
        csp_value = Path(args.csp_file).read_text(encoding="utf-8").strip()
    elif args.csp:
        csp_value = args.csp
    res = fix_mod.fix_headers(audit, args.out, csp=csp_value, overwrite=args.overwrite)
    print(report.fix_result_text(res))
    return 0


def cmd_compare(args) -> int:
    before = _audit_from_args(argparse.Namespace(
        file=args.before, host=args.host, scheme=args.scheme, origin=args.origin, now=args.now))
    after = _audit_from_args(argparse.Namespace(
        file=args.after, host=args.host, scheme=args.scheme, origin=args.origin, now=args.now))
    print(report.compare_text(fix_mod.compare_audits(before, after)))
    return 0


def cmd_rules(args) -> int:
    rows = [f"{r.severity:<5} {r.group:<12} {r.id:<34} {r.title}" for r in rules_mod.by_group(args.group or None)]
    print("\n".join(rows))
    c = rules_mod.count_by_severity()
    print(f"\n규칙 {len(rules_mod.RULES)}개 · 막음 {c['block']} · 주의 {c['warn']} · 참고 {c['info']}")
    return 0


def cmd_explain(args) -> int:
    rule = rules_mod.BY_ID.get(args.rule)
    if rule is None:
        print(f"그런 규칙이 없습니다: {args.rule}", file=sys.stderr)
        return 2
    print(f"[{rule.id}] {rule.title}")
    print(f"영역 {rule.group}({rules_mod.GROUP_KO[rule.group]}) · 심각도 {rule.severity}")
    print(f"OWASP {rule.owasp} · {rule.cheat}")
    print(f"괜찮은 조건: {rule.fine_when}")
    print(f"할 일: {rule.advice}")
    return 0


def cmd_overview(args) -> int:
    print(report.overview_text())
    return 0


def _context_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default="", help="요청 호스트 (예: shop.example.com)")
    parser.add_argument("--scheme", default="", choices=["", "http", "https"])
    parser.add_argument("--origin", default="", help="요청 Origin 맥락 (CORS 확인용)")
    parser.add_argument("--now", default="", help="검사 시각 (ISO 8601, 없으면 지금)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="headers-guard",
                                     description="HTTP 응답 보안 헤더를 배포 전에 재는 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, func in (("check", cmd_check), ("fetch", cmd_fetch)):
        p = sub.add_parser(name)
        if name == "check":
            p.add_argument("file")
            _context_args(p)
        else:
            p.add_argument("url")
            p.add_argument("--allow-private", action="store_true")
            p.add_argument("--origin", default="")
            p.add_argument("--now", default="")
        p.add_argument("--json", action="store_true")
        p.add_argument("--limit", type=int, default=8)
        p.set_defaults(func=func)

    p = sub.add_parser("csp")
    p.add_argument("file")
    p.add_argument("--directive", default="", help="예: script-src — 유효 지시어 하나만 확인")
    _context_args(p)
    p.set_defaults(func=cmd_csp)

    for name, func in (("hsts", cmd_hsts), ("frame", cmd_frame), ("cors", cmd_cors)):
        p = sub.add_parser(name)
        p.add_argument("file")
        _context_args(p)
        p.set_defaults(func=func)

    p = sub.add_parser("cookies")
    p.add_argument("file")
    p.add_argument("--limit", type=int, default=8)
    _context_args(p)
    p.set_defaults(func=cmd_cookies)

    p = sub.add_parser("fix")
    p.add_argument("file")
    p.add_argument("--out", required=True)
    p.add_argument("--csp", default="")
    p.add_argument("--csp-file", default="")
    p.add_argument("--overwrite", action="store_true")
    _context_args(p)
    p.set_defaults(func=cmd_fix)

    p = sub.add_parser("compare")
    p.add_argument("before")
    p.add_argument("after")
    _context_args(p)
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("rules")
    p.add_argument("--group", default="")
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("explain")
    p.add_argument("rule")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("overview")
    p.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, FileExistsError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
