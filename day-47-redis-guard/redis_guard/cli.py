"""CLI — exit 0 통과 / 1 주의(또는 사용 오류) / 2 보류."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .audit import audit_paths, audit_text
from .bundle import load_bundle
from .commands import load_db
from .diff import diff_bundles
from .fix import plan_fixes, write_fixed
from .report import (acl_check_lines, acl_list_lines, area_lines, catalog_lines, compare_lines,
                     diff_lines, directives_lines, effective_lines, explain_rule, finding_lines,
                     fix_outcome_lines, fix_plan_lines, grouped_lines, header, overview_lines,
                     stats_dict, summary_line, user_explain_lines, users_lines)
from .rule_defs import AREA_ORDER, SEVERITY_ORDER

EXIT = {"pass": 0, "warn": 1, "hold": 2}


def _json_out(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _add_paths(p, acl=True):
    p.add_argument("paths", nargs="+", help="redis.conf · users.acl 또는 그 디렉터리")
    if acl:
        p.add_argument("--acl", default=None, help="aclfile 경로를 직접 지정")


def _add_filter(p):
    p.add_argument("--severity", choices=SEVERITY_ORDER, default="")
    p.add_argument("--area", choices=AREA_ORDER, default="")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--offset", type=int, default=0)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="redis-guard", description="redis.conf 와 ACL 파일을 붙이기 전에 읽는 MCP")
    ap.add_argument("--version", action="version", version=f"redis-guard {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="채점한다 (exit 0 통과 · 1 주의 · 2 보류)")
    _add_paths(p)
    _add_filter(p)
    p.add_argument("--grouped", action="store_true", help="규칙별로 묶어 보여 준다")
    p.add_argument("--areas", action="store_true", help="영역별 집계를 덧붙인다")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("gate", help="판정만 (PASS/WARN/FAIL)")
    _add_paths(p)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("fix", help="자동 수정 — 새 디렉터리에 쓰고 다시 채점")
    _add_paths(p)
    p.add_argument("--out", default=None, help="새 디렉터리 (이미 있으면 거부)")
    p.add_argument("--dry", action="store_true", help="쓰지 않고 계획만")

    p = sub.add_parser("diff", help="두 묶음의 유효 설정·사용자·채점을 비교")
    p.add_argument("before", help="before 묶음 (디렉터리 또는 redis.conf)")
    p.add_argument("after", help="after 묶음")
    p.add_argument("--before-acl", default=None)
    p.add_argument("--after-acl", default=None)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("acl-check", help="사용자 하나가 명령·키·채널을 쓸 수 있는지 (Redis ACL DRYRUN)")
    p.add_argument("username")
    p.add_argument("command")
    _add_paths(p)
    p.add_argument("--keys", default="", help="쉼표·공백으로 구분한 키")
    p.add_argument("--channel", default="")
    p.add_argument("--args", default="", help="명령 뒤 인자 (하위 명령·첫 인자 판정)")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("user", help="사용자 하나의 유효 권한을 설명")
    p.add_argument("username")
    _add_paths(p)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("acl-list", help="ACL LIST 모양으로 사용자를 다시 그린다")
    _add_paths(p)

    p = sub.add_parser("users", help="사용자 목록")
    _add_paths(p)
    p.add_argument("--limit", type=int, default=0)

    p = sub.add_parser("effective", help="유효 설정 (마지막 값 · 기본값)")
    _add_paths(p)
    p.add_argument("--filter", default="")
    p.add_argument("--limit", type=int, default=0)

    p = sub.add_parser("directives", help="지시어 목록 (파일·줄·인자)")
    _add_paths(p)
    p.add_argument("--limit", type=int, default=30)

    p = sub.add_parser("rules", help="규칙 목록")
    p.add_argument("--area", choices=AREA_ORDER, default="")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("explain", help="규칙 하나 설명")
    p.add_argument("rule_id")

    p = sub.add_parser("overview", help="무엇을 하고 무엇을 하지 않는지")
    p.add_argument("--tools", type=int, default=0)

    p = sub.add_parser("stats", help="통계 JSON")
    _add_paths(p)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cmd = args.cmd
    try:
        if cmd == "check":
            result = audit_paths(args.paths, acl_path=args.acl)
            if args.json:
                payload = result.to_dict()
                payload["label"] = result.label
                if args.severity or args.area:
                    payload["findings"] = [f.as_dict() for f in result.findings
                                           if (not args.severity or f.severity == args.severity)
                                           and (not args.area or f.area == args.area)]
                print(_json_out(payload))
            else:
                print(header(result))
                print(summary_line(result))
                print()
                if args.grouped:
                    print("\n".join(grouped_lines(result, limit=args.limit)))
                else:
                    print("\n".join(finding_lines(result, limit=args.limit, offset=args.offset,
                                                  severity=args.severity, area=args.area)))
                if args.areas:
                    print()
                    print("\n".join(area_lines(result)))
            return EXIT[result.verdict]

        if cmd == "gate":
            result = audit_paths(args.paths, acl_path=args.acl)
            if args.json:
                print(_json_out({"verdict": result.verdict, "score": result.score,
                                 "counts": result.counts, "label": result.label}))
            else:
                c = result.counts
                if result.verdict == "pass":
                    head = f"GATE: 통과 (PASS) · 점수 {result.score}/100 · {result.label}"
                elif result.verdict == "warn":
                    head = f"GATE: 주의 (WARN) · 점수 {result.score}/100 · 막음 {c['block']} · 주의 {c['warn']} · {result.label}"
                else:
                    head = f"GATE: 보류 (FAIL) · 점수 {result.score}/100 · 막음 {c['block']} · 확인 {c['hold']} · {result.label}"
                print(head)
                print(summary_line(result))
            return EXIT[result.verdict]

        if cmd == "fix":
            bundle = load_bundle(args.paths, acl_path=args.acl)
            if args.dry:
                plan = plan_fixes(bundle)
                print("\n".join(fix_plan_lines(plan)))
                return 1 if plan.refused else 0
            if not args.out:
                print("--out 새 디렉터리가 필요합니다 (쓰지 않고 계획만 보려면 --dry)")
                return 1
            try:
                outcome = write_fixed(bundle, args.out)
            except (ValueError, FileExistsError) as exc:
                print(f"고칠 수 없습니다 — {exc}")
                return 1
            print("\n".join(fix_outcome_lines(outcome)))
            return EXIT[outcome["after"].verdict]

        if cmd == "diff":
            b_bundle = load_bundle([args.before], acl_path=args.before_acl)
            a_bundle = load_bundle([args.after], acl_path=args.after_acl)
            diff = diff_bundles(b_bundle, a_bundle)
            from .audit import audit_bundle, compare_audits
            b_res = audit_bundle(b_bundle)
            a_res = audit_bundle(a_bundle)
            cmp = compare_audits(b_res, a_res)
            if args.json:
                print(_json_out({"diff": diff, "compare": cmp}))
            else:
                print("\n".join(diff_lines(diff, cmp)))
            return 0

        if cmd == "acl-check":
            result = audit_paths(args.paths, acl_path=args.acl)
            from .acl import check_permission
            from .commands import load_db
            b = result.bundle
            if b is None or args.username not in b.users:
                raise ValueError(f"사용자 '{args.username}' 이 없다 — 있는 사용자: {', '.join(b.users) if b else ''}")
            db = load_db()
            key_list = [k for k in args.keys.replace(",", " ").split() if k]
            arg_list = [a for a in args.args.split() if a] if args.args else []
            res = check_permission(b.users[args.username], db, args.command, keys=key_list,
                                   channel=args.channel or None, args=arg_list)
            if args.json:
                print(_json_out({"allowed": res.allowed, "reason": res.reason, "detail": res.detail,
                                 "layer": res.layer, "rule": res.rule, "entry": res.entry}))
            else:
                print("\n".join(acl_check_lines(result, args.username, args.command,
                                                keys=args.keys, channel=args.channel, args=args.args)))
            return 0 if res.allowed else 1

        if cmd == "user":
            result = audit_paths(args.paths, acl_path=args.acl)
            if args.json:
                from .acl import allowed_entries, user_fingerprint
                from .commands import load_db
                db = load_db()
                u = result.bundle.users[args.username]
                allowed = sorted(n for n, ok in allowed_entries(u, db).items() if ok and not db.is_container(n))
                print(_json_out({"user": args.username, "fingerprint": user_fingerprint(u),
                                 "allowed": allowed}))
            else:
                print("\n".join(user_explain_lines(result, args.username, limit=args.limit)))
            return 0

        if cmd == "acl-list":
            result = audit_paths(args.paths, acl_path=args.acl)
            print("\n".join(acl_list_lines(result)))
            return 0

        if cmd == "users":
            result = audit_paths(args.paths, acl_path=args.acl)
            print("\n".join(users_lines(result, limit=args.limit)))
            return 0

        if cmd == "effective":
            result = audit_paths(args.paths, acl_path=args.acl)
            print("\n".join(effective_lines(result, keyword=args.filter, limit=args.limit)))
            return 0

        if cmd == "directives":
            result = audit_paths(args.paths, acl_path=args.acl)
            print("\n".join(directives_lines(result, limit=args.limit)))
            return 0

        if cmd == "rules":
            if args.json:
                from .rule_defs import RULES
                rows = [{"id": r.id, "area": r.area, "severity": r.severity, "title": r.title,
                         "looks": r.looks} for r in RULES if not args.area or r.area == args.area]
                print(_json_out(rows))
            else:
                print("\n".join(catalog_lines(args.area)))
            return 0

        if cmd == "explain":
            print("\n".join(explain_rule(args.rule_id)))
            return 0

        if cmd == "overview":
            print("\n".join(overview_lines(tool_count=args.tools)))
            return 0

        if cmd == "stats":
            result = audit_paths(args.paths, acl_path=args.acl)
            print(_json_out(stats_dict(result)))
            return 0
    except (ValueError, FileNotFoundError, KeyError, OSError) as exc:
        print(f"오류: {exc}")
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
