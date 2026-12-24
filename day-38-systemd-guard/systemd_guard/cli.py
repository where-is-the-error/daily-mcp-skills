"""CLI — `systemd-guard check <유닛>` · `fix` · `catalog` · `explain` · `effective`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit as audit_mod
from . import bundle as bundle_mod
from . import fix as fix_mod
from . import report as report_mod
from . import rules as rules_mod


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dropin", action="append", default=[], help="drop-in 파일 (여러 번)")
    parser.add_argument("--unit", help="유닛 이름 (기본: 파일 이름)")
    parser.add_argument("--instance", help="템플릿 인스턴스 (foo@.service 용)")
    parser.add_argument("--mode", help="유닛 파일 권한 8진수 (예: 0644)")
    parser.add_argument("--no-auto-dropins", action="store_true",
                        help="옆의 <유닛이름>.d 폴더를 자동으로 읽지 않는다")


def build_bundle(path: str | None, args, dropins: list[str] | None = None) -> bundle_mod.Bundle:
    bundle = bundle_mod.Bundle()
    if path is not None:
        bundle_mod.load_unit(bundle, path, name=args.unit)
        if not args.no_auto_dropins and not dropins:
            folder = Path(path).expanduser().parent / f"{Path(path).name}.d"
            if folder.is_dir():
                for child in sorted(folder.iterdir(), key=lambda p: p.name):
                    if child.is_file():
                        bundle_mod.load_dropin(bundle, child)
    elif args.unit:
        bundle.set_unit_name(args.unit)
    for extra in dropins or []:
        bundle_mod.load_dropin(bundle, extra)
    for explicit in getattr(args, "dropin", []) or []:
        bundle_mod.load_dropin(bundle, explicit)
    if args.instance:
        bundle.instance = args.instance
    if getattr(args, "mode", None):
        try:
            bundle.mode = int(str(args.mode), 8)
        except ValueError:
            raise SystemExit(f"--mode 는 8진수로 주세요: {args.mode}")
    return bundle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="systemd-guard",
                                     description="systemd 유닛 파일을 systemd 처럼 읽고 하드닝을 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="유닛(+drop-in)을 읽어 점수·판정·걸린 규칙")
    check.add_argument("path", help="유닛 파일 경로")
    _add_common(check)
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--effective", action="store_true")
    check.add_argument("--plan", action="store_true")
    check.add_argument("--sandbox", action="store_true")

    eff = sub.add_parser("effective", help="유효 설정을 출처와 함께")
    eff.add_argument("path", help="유닛 파일 경로")
    _add_common(eff)
    eff.add_argument("--json", action="store_true")

    fix = sub.add_parser("fix", help="새 drop-in(또는 새 유닛)을 쓰고 다시 잰다")
    fix.add_argument("path", help="유닛 파일 경로")
    _add_common(fix)
    fix.add_argument("--out", required=True, help="새로 쓸 파일 경로")
    fix.add_argument("--user", help="User= 값 (사람이 정한다)")
    fix.add_argument("--group", help="Group= 값 (기본: user)")
    fix.add_argument("--memory-max", default="512M")
    fix.add_argument("--no-deny-write-execute", action="store_true",
                     help="JIT 앱이면 MemoryDenyWriteExecute=yes 를 넣지 않는다")
    fix.add_argument("--full", action="store_true", help="drop-in 대신 새 유닛 파일 하나로")
    fix.add_argument("--overwrite", action="store_true")

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area")
    catalog.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    overview = sub.add_parser("overview", help="이 도구가 무엇을 하고 무엇을 하지 않는지")
    overview.add_argument("--json", action="store_true")
    return parser


def _exit_code(result: audit_mod.AuditResult) -> int:
    return {"pass": 0, "warn": 1, "hold": 2}[result.verdict]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "catalog":
        if args.area and args.area not in rules_mod.AREA_ORDER:
            raise SystemExit(f"그런 영역이 없습니다: {args.area} — {', '.join(rules_mod.AREA_ORDER)}")
        if args.json:
            items = [r.as_dict() for r in rules_mod.RULES.values()
                     if not args.area or r.area == args.area]
            print(json.dumps(items, ensure_ascii=False, indent=2))
        else:
            print(report_mod.catalog_text(args.area))
        return 0
    if args.command == "explain":
        if args.rule not in rules_mod.RULES:
            raise SystemExit(f"그런 규칙이 없습니다: {args.rule}")
        print(report_mod.explain_text(args.rule))
        return 0
    if args.command == "overview":
        print(report_mod.overview_text(TOOL_COUNT))
        return 0

    bundle = build_bundle(args.path, args)
    eff = bundle.effective()

    if args.command == "effective":
        if args.json:
            print(json.dumps({"unit": bundle.resolved_unit_name(),
                              "singles": {k: {"value": d.value, "ref": d.ref()} for k, d in eff.singles.items()},
                              "lists": {k: [{"value": d.value, "ref": d.ref()} for d in v]
                                        for k, v in eff.lists.items()}},
                             ensure_ascii=False, indent=2))
        else:
            print(report_mod.effective_text(bundle))
        return 0

    result = audit_mod.audit_bundle(bundle)

    if args.command == "check":
        if args.json:
            payload = result.as_dict()
            payload["unit"] = bundle.resolved_unit_name()
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(report_mod.audit_text(bundle, result, limit=args.limit, grouped=args.grouped))
            if args.effective:
                print("\n" + report_mod.effective_text(bundle))
            if args.sandbox:
                print("\n" + report_mod.sandbox_report_text(bundle))
            if args.plan:
                print("\n" + report_mod.harden_plan_text(bundle, fix_mod.harden_plan(bundle, result)))
        return _exit_code(result)

    if args.command == "fix":
        try:
            if args.full:
                out = fix_mod.write_hardened_unit(
                    bundle, result, args.out, user=args.user, group=args.group,
                    memory_max=args.memory_max, deny_write_execute=not args.no_deny_write_execute,
                    overwrite=args.overwrite)
            else:
                out = fix_mod.write_hardened_dropin(
                    bundle, result, args.out, user=args.user, group=args.group,
                    memory_max=args.memory_max, deny_write_execute=not args.no_deny_write_execute,
                    overwrite=args.overwrite)
        except (FileExistsError, ValueError, FileNotFoundError) as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 1
        print(f"새 파일: {out['path']}")
        print(f"자동 수정 {len(out['auto'])}개: " + ", ".join(out["auto"][:12]) + (" …" if len(out["auto"]) > 12 else ""))
        print(report_mod.compare_text(out["before"], out["after"]))
        if out["after"].findings:
            print(report_mod.finding_lines(out["after"], limit=12))
        return _exit_code(out["after"])

    return 0


TOOL_COUNT = 25

if __name__ == "__main__":
    raise SystemExit(main())
