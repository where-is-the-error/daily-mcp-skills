"""명령줄 — MCP 없이도 같은 것을 본다.

    docx-guard check examples/before            # 점수·판정·걸린 것 (보류 → exit 2)
    docx-guard check examples/after --json      # 기계가 읽는 형태 (통과 → exit 0)
    docx-guard clean examples/before out.docx   # 기록·메모·속성을 지운 사본 + 다시 잰 결과
    docx-guard compare examples/before examples/after
    docx-guard catalog --area rev
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import bundle, clean as clean_mod, report, rules

EXIT = {"통과": 0, "주의": 1, "보류": 2}


def cmd_check(args: argparse.Namespace) -> int:
    audits = bundle.audit(args.path)
    if not audits:
        print(f"검사할 docx 가 없습니다: {args.path}", file=sys.stderr)
        return 2
    if args.json:
        payload = [audit.to_dict() for audit in audits]
        if len(payload) == 1:
            print(report.render_json(payload[0]))
        else:
            print(report.render_json({"documents": payload, "summary": bundle.summary(audits)}))
    else:
        for index, audit in enumerate(audits):
            if index:
                print("")
            if args.area:
                print(report.render_brief(audit))
                print(report.render_area(audit, args.area, limit=args.limit))
            else:
                print(report.render_summary(audit, limit=args.limit))
        if len(audits) > 1:
            summary = bundle.summary(audits)
            print("")
            print(f"문서 {summary['documents']}개 · 가장 나쁜 판정 {summary['worst']} · "
                  f"막음 {summary['counts']['block']} · 주의 {summary['counts']['warn']}")
    worst = "통과"
    for audit in audits:
        if EXIT[audit.verdict] > EXIT[worst]:
            worst = audit.verdict
    return EXIT[worst]


def _single_docx(path: str) -> str:
    """폴더를 주면 그 안의 docx 하나를 쓴다 — 예제 폴더를 그대로 넘길 수 있게."""
    target = Path(path)
    if target.is_dir():
        found = sorted(target.glob("*.docx"))
        if len(found) != 1:
            raise SystemExit(f"{path} 안의 docx 를 하나만 지정하세요 (지금 {len(found)}개)")
        return str(found[0])
    return path


def cmd_clean(args: argparse.Namespace) -> int:
    result = clean_mod.clean(_single_docx(args.source), args.output, title=args.title or "",
                             strip_white=args.strip_white)
    if args.json:
        print(report.render_json({
            "source": str(result.source),
            "output": str(result.output),
            "before": {"score": result.before.score if result.before else None,
                       "verdict": result.before.verdict if result.before else None},
            "after": {"score": result.after.score if result.after else None,
                      "verdict": result.after.verdict if result.after else None,
                      "counts": result.after.counts() if result.after else None},
            "actions": result.actions,
            "removed_rules": result.removed_rules,
            "stayed_rules": result.stayed_rules,
            "remaining": [{"rule": f.rule, "severity": f.severity, "message": f.message}
                          for f in (result.after.findings if result.after else [])],
        }))
    else:
        print(f"전 {result.before.score}/100 {result.before.verdict} → "
              f"후 {result.after.score}/100 {result.after.verdict}")
        print(f"고친 것 {len(result.actions)}가지 · 사라진 규칙 {len(result.removed_rules)} · "
              f"남은 규칙 {len(result.stayed_rules)}")
        for action in result.actions:
            print(f"  · {action}")
        if result.after and result.after.findings:
            print("")
            print("남은 것 — 사람이 정해야 하는 것")
            print(report.render_findings(result.after.findings, limit=args.limit))
        print("")
        print(f"새 파일 {result.output}")
    return EXIT[result.after.verdict] if result.after else 2


def cmd_compare(args: argparse.Namespace) -> int:
    before = bundle.audit_file(args.before)
    after = bundle.audit_file(args.after)
    if args.json:
        print(report.render_json({"before": before.to_dict(), "after": after.to_dict()}))
    else:
        print(report.render_compare(before, after))
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    print(report.render_catalog(args.area))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docx-guard",
                                     description="제출 전에 DOCX 안을 읽는다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="문서 하나 또는 폴더를 잰다")
    check.add_argument("path")
    check.add_argument("--json", action="store_true")
    check.add_argument("--area", default=None, choices=rules.AREA_ORDER)
    check.add_argument("--limit", type=int, default=10)
    check.set_defaults(func=cmd_check)

    clean = sub.add_parser("clean", help="기록·메모·속성을 지운 사본을 만든다")
    clean.add_argument("source")
    clean.add_argument("output")
    clean.add_argument("--title", default="")
    clean.add_argument("--strip-white", action="store_true")
    clean.add_argument("--json", action="store_true")
    clean.add_argument("--limit", type=int, default=12)
    clean.set_defaults(func=cmd_clean)

    compare = sub.add_parser("compare", help="고치기 전과 후를 규칙 단위로 맞댄다")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--json", action="store_true")
    compare.set_defaults(func=cmd_compare)

    catalog = sub.add_parser("catalog", help="규칙 카탈로그")
    catalog.add_argument("--area", default=None, choices=rules.AREA_ORDER)
    catalog.set_defaults(func=cmd_catalog)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
