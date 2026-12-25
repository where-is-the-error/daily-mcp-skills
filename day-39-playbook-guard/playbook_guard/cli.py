"""CLI — `playbook-guard check <폴더|파일>` · `fix` · `catalog` · `explain` · `overview`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import model as M
from . import report as report_mod
from . import rules as rules_mod

TOOL_COUNT = 28


def load_path(path: str) -> tuple[M.Project, str | None]:
    """폴더면 그 폴더를, 파일이면 그 부모 폴더를 묶음으로 읽는다(역할·설정을 같이 보려고)."""
    p = Path(path).expanduser().resolve()
    project = M.Project()
    if p.is_dir():
        M.load_project_dir(project, p)
        M.build_plays(project)
        return project, None
    if not p.exists():
        raise SystemExit(f"없는 경로입니다: {p}")
    M.load_project_dir(project, p.parent)
    M.build_plays(project)
    return project, p.relative_to(p.parent).as_posix()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="playbook-guard",
                                     description="Ansible 플레이북을 실행하기 전에 읽고 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="플레이북 묶음을 읽어 점수·판정·걸린 규칙")
    check.add_argument("path", help="플레이북 폴더 또는 파일")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--plan", action="store_true", help="고치기 계획(자동/사람)")
    check.add_argument("--verification", action="store_true", help="검증 계획")
    check.add_argument("--sensitive", action="store_true", help="민감 경로 보고")
    check.add_argument("--yaml", action="store_true", help="YAML 1.1 함정 보고")
    check.add_argument("--config", action="store_true", help="ansible.cfg·인벤토리 보고")
    check.add_argument("--tasks", action="store_true", help="태스크 목록")

    fix = sub.add_parser("fix", help="자동 수정본을 새 파일에 쓰고 다시 잰다")
    fix.add_argument("path", help="플레이북 파일")
    fix.add_argument("--out", required=True, help="새로 쓸 파일 경로 (.yml)")
    fix.add_argument("--overwrite", action="store_true")

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area")
    catalog.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    overview = sub.add_parser("overview", help="이 도구가 무엇을 하고 무엇을 하지 않는지")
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

    project, source_rel = load_path(args.path)
    if not project.has_anything():
        raise SystemExit(f"읽을 YAML·cfg 파일이 없습니다: {args.path}")
    result = audit_mod.audit_project(project)

    if args.command == "check":
        if args.json:
            payload = result.as_dict()
            payload["summary"] = project.summary()
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(report_mod.audit_text(project, result, limit=args.limit, grouped=args.grouped))
            if args.tasks:
                print("\n" + "\n".join(report_mod.task_index_lines(project, limit=args.limit)))
            if args.yaml:
                print("\n" + report_mod.yaml_report_text(project))
            if args.sensitive:
                print("\n" + report_mod.sensitivity_report_text(project))
            if args.config:
                print("\n" + report_mod.config_report_text(project))
            if args.plan:
                print("\n" + report_mod.harden_plan_text(fix_mod.harden_plan(project, result)))
            if args.verification:
                print("\n" + report_mod.verification_text(project))
        return _exit_code(result)

    if args.command == "fix":
        if source_rel is None:
            raise SystemExit("fix 는 플레이북 파일 하나를 주세요")
        try:
            out = fix_mod.write_hardened_playbook(project, source_rel, args.out, overwrite=args.overwrite)
        except (FileExistsError, ValueError, FileNotFoundError) as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 1
        print(f"새 파일: {out['path']}")
        print(f"자동 수정 {len(out['auto'])}개: " + ", ".join(out["auto"][:14]) +
              (" …" if len(out["auto"]) > 14 else ""))
        if out["skipped"]:
            print(f"건너뜀 {len(out['skipped'])}개: " + "; ".join(out["skipped"][:4]))
        print(report_mod.compare_text(out["before"], out["after"]))
        if out["after"].findings:
            print("\n".join(report_mod.finding_lines(out["after"], limit=12)))
        return _exit_code(out["after"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
