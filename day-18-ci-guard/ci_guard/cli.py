"""명령줄 — MCP 없이도 같은 판정을 얻는다.

    ci-guard check .github/workflows/ci.yml
    ci-guard scan .github/workflows
    ci-guard fix ci.yml --out ci.min.yml
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import fix as fixmod
from . import refs as refsmod
from . import report as reportmod
from . import rules as rulesmod
from .audit import audit, audit_file, compare, find_workflows, scan_paths
from .model import WorkflowError
from .parse import parse_file


def _options(args) -> rulesmod.Options:
    ignore = tuple(x.strip() for x in (getattr(args, "ignore", "") or "").split(",") if x.strip())
    allow = tuple(x.strip() for x in (getattr(args, "allow_unpinned", "") or "").split(",") if x.strip())
    return rulesmod.Options(public_repo=getattr(args, "public", False), ignore=ignore,
                            allow_unpinned=allow)


def _load(path: str):
    try:
        return parse_file(path, root=Path(path).resolve().parent)
    except (OSError, WorkflowError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ci-guard",
                                description="워크플로를 올리기 전에, 이 워크플로가 무엇을 할 수 있는지 잰다")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name, help_text in (("check", "규칙 58종으로 점수·판정"),
                            ("jobs", "잡마다 환경·권한·시크릿"),
                            ("uses", "부르는 액션과 고정 방식"),
                            ("inject", "셸에 닿는 표현식"),
                            ("secrets", "시크릿이 지나는 자리"),
                            ("plan", "자동으로 바꿀 수 있는 것")):
        s = sub.add_parser(name, help=help_text)
        s.add_argument("file")
        s.add_argument("--severity", default="info", choices=["info", "warn", "block"])
        s.add_argument("--ignore", default="")
        s.add_argument("--allow-unpinned", default="")
        s.add_argument("--public", action="store_true", help="공개 저장소로 보고 판정 (self-hosted 가 막음이 됨)")
        if name == "check":
            s.add_argument("--json", action="store_true")

    s = sub.add_parser("scan", help="폴더 안의 워크플로를 한 번에")
    s.add_argument("target", nargs="+")
    s.add_argument("--json", action="store_true")
    s.add_argument("--sarif", action="store_true")
    s.add_argument("--ignore", default="")
    s.add_argument("--allow-unpinned", default="")
    s.add_argument("--public", action="store_true")

    s = sub.add_parser("rules", help="규칙 목록")
    s.add_argument("--domain", default="")

    s = sub.add_parser("explain", help="규칙 하나의 뜻")
    s.add_argument("rule")

    s = sub.add_parser("fix", help="권한만 기계적으로 고쳐 새 파일에 쓴다")
    s.add_argument("file")
    s.add_argument("--out", required=True)
    s.add_argument("--only", default="", help="add-default-permissions,drop-write-all 중 골라서")

    s = sub.add_parser("compare", help="고치기 전/후 다시 재서 비교")
    s.add_argument("before")
    s.add_argument("after")

    s = sub.add_parser("pin", help="액션의 SHA 를 확인하는 명령을 보여 준다")
    s.add_argument("file")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    options = _options(args)

    if args.cmd == "rules":
        print(reportmod.render_catalog(domain=args.domain))
        return 0
    if args.cmd == "explain":
        rule = rulesmod.BY_ID.get(args.rule)
        if rule is None:
            print(f"오류: {args.rule} 라는 규칙이 없습니다", file=sys.stderr)
            return 3
        print(reportmod.render_rule(rule))
        return 0
    if args.cmd == "compare":
        before = audit_file(args.before, options)
        after = audit_file(args.after, options)
        print(reportmod.render_compare(before, after))
        return 0
    if args.cmd == "scan":
        audits = scan_paths(args.target, options)
        if args.sarif:
            print(reportmod.to_sarif(audits))
        elif args.json:
            print(reportmod.to_json(audits))
        else:
            print(reportmod.render_summary(audits))
            for item in audits:
                if item.verdict != "통과":
                    print("")
                    print(reportmod.render_audit(item, severity="warn"))
        worst = max((a.exit_code for a in audits), default=0)
        return worst
    if args.cmd == "fix":
        only = [x.strip() for x in args.only.split(",") if x.strip()] or None
        try:
            result = fixmod.apply_file(args.file, args.out, options, only=only)
        except (fixmod.FixError, OSError) as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 3
        print(result.render())
        return 0
    if args.cmd == "pin":
        workflow = _load(args.file)
        if workflow is None:
            return 3
        lines = []
        for job, step in workflow.steps:
            if not step.uses:
                continue
            ref = refsmod.parse_uses(step.uses)
            if ref.kind == "action" and not ref.pinned:
                lines.append(f"{ref.name}@{ref.ref}  →  "
                             f"gh api repos/{ref.name}/commits/{ref.ref} --jq .sha")
        print("\n".join(lines) or "SHA 로 고정할 액션이 없습니다.")
        return 0

    workflow = _load(args.file)
    if workflow is None:
        return 3
    report = audit(workflow, options)
    if args.cmd == "check":
        if args.json:
            print(reportmod.to_json([report]))
        else:
            print(reportmod.render_audit(report, severity=args.severity))
        return report.exit_code
    if args.cmd == "jobs":
        print(reportmod.render_jobs(report))
        return report.exit_code
    if args.cmd == "uses":
        print(reportmod.render_uses(report))
        return report.exit_code
    if args.cmd == "inject":
        print(reportmod.render_injection(report))
        return report.exit_code
    if args.cmd == "secrets":
        print(reportmod.render_secrets(report))
        return report.exit_code
    if args.cmd == "plan":
        print(reportmod.header(report))
        print("")
        print(fixmod.render_plan(fixmod.plan(workflow)))
        return 0
    parser.print_help()
    return 3


if __name__ == "__main__":
    sys.exit(main())
