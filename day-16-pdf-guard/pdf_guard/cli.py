"""명령줄 — `check` 로 재고, `redact` 로 지우고(dry run 기본), `compare` 로 전후를 본다.

    pdf-guard check 계약서.pdf
    pdf-guard hidden 계약서.pdf
    pdf-guard secrets 계약서.pdf
    pdf-guard redact 계약서.pdf --out 보낼것.pdf --apply
    pdf-guard compare 원본.pdf 보낼것.pdf
    pdf-guard render 계약서.pdf --page 1 --out-dir renders
    pdf-guard rules --explain hidden-box-text
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report as reportmod
from . import rules
from .inspect import inspect, render_page
from .redact import apply_plan, plan, plan_text


def _inspect(args: argparse.Namespace) -> object:
    return inspect(args.file, dpi=args.dpi, max_pages=args.pages, deep=not getattr(args, "no_deep", False))


def cmd_check(args: argparse.Namespace) -> int:
    facts = _inspect(args)
    result = rules.evaluate(facts)
    if args.json:
        payload = {
            "file": str(args.file),
            "version": facts.version,
            "pages": facts.page_count,
            "pages_inspected": facts.pages_inspected,
            "size_bytes": facts.size_bytes,
            "chars": facts.chars,
            "score": result.score,
            "verdict": result.verdict,
            "counts": {
                "block": len(result.by_severity(rules.BLOCK)),
                "warn": len(result.by_severity(rules.WARN)),
                "info": len(result.by_severity(rules.INFO)),
            },
            "stats": result.stats,
            "hidden": [
                {"kind": item.kind, "page": item.page, "chars": item.chars,
                 "rect": list(item.rect), "flat": item.flat, "std": item.std}
                for item in facts.hidden
            ],
            "secrets": [
                {"kind": hit.kind, "page": hit.page, "count": hit.count, "sample": hit.sample}
                for hit in facts.secrets
            ],
            "findings": [
                {"rule_id": finding.rule_id, "severity": finding.severity,
                 "page": finding.page, "message": finding.message,
                 "detail": finding.detail, "fix": finding.fix}
                for finding in result.findings
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(reportmod.summary_text(facts))
        print()
        print(reportmod.report_text(result, facts, severity=args.severity))
    return 0 if result.verdict != "보류" else 2


def cmd_hidden(args: argparse.Namespace) -> int:
    facts = _inspect(args)
    print(reportmod.summary_text(facts))
    print()
    print(reportmod.hidden_text(facts))
    return 0


def cmd_secrets(args: argparse.Namespace) -> int:
    facts = _inspect(args)
    print(reportmod.summary_text(facts))
    print()
    print(reportmod.secrets_text(facts))
    return 0


def cmd_redact(args: argparse.Namespace) -> int:
    facts = _inspect(args)
    built = plan(facts, include_contact=args.contact, strip_metadata=not args.keep_metadata,
                 drop_attachments=not args.keep_attachments)
    print(plan_text(built, facts))
    print()
    if not args.apply:
        print("dry run — 파일을 쓰지 않았습니다. 적용하려면 --apply 를 붙이세요.")
        return 0
    if not built.items:
        print("지울 자리가 없어 파일을 쓰지 않았습니다.")
        return 0
    out = Path(args.out) if args.out else Path(args.file).with_suffix(".redacted.pdf")
    result = apply_plan(args.file, built, out, dpi=args.dpi)
    print(f"저장: {out}")
    print(f"지운 자리 {result.items}곳 · {result.pages}쪽"
          f" · 사라진 글자 {result.removed_chars}자 · 지운 자리 밖에서 잃은 글자 {result.lost_chars}자")
    print(f"메타데이터 {'비움' if result.strip_metadata else '그대로'}"
          f" · 첨부 {result.attachments_removed}개 버림"
          f" · 크기 {result.size_before / 1024:.1f}KB → {result.size_after / 1024:.1f}KB")
    if result.findings:
        print()
        for finding in result.findings:
            print(f"  [{finding.label}] {finding.rule_id} — {finding.message}")
    else:
        print("지운 뒤 확인: 남은 글자 0 · 남은 번호 0")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    before = inspect(args.before, dpi=args.dpi, max_pages=args.pages)
    after = inspect(args.after, dpi=args.dpi, max_pages=args.pages)
    before_report = rules.evaluate(before)
    after_report = rules.evaluate(after)
    print(reportmod.compare_text(before, before_report, after, after_report))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    path, width, height = render_page(args.file, args.page, dpi=args.dpi, out_dir=args.out_dir)
    print(f"저장: {path} ({width}×{height}px · {args.dpi}DPI)")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    if args.explain:
        print(rules.explain(args.explain))
        return 0
    if args.json:
        print(json.dumps([info.__dict__ for info in rules.catalog()], ensure_ascii=False, indent=2))
        return 0
    current = None
    for info in rules.catalog():
        if info.group != current:
            current = info.group
            print(f"[{current}]")
        print(f"  {rules.SEVERITY_LABEL[info.severity]:<3} {info.id:<22} {info.title}")
        print(f"      재는 것: {info.checks}")
        print(f"      문제 아닌 때: {info.fine_when}")
    print()
    print(f"규칙 {len(rules.RULES)}종")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdf-guard",
                                     description="보내기 전에 PDF 가 무엇을 같이 보내는지 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(target: argparse.ArgumentParser) -> None:
        target.add_argument("file", help="PDF 경로")
        target.add_argument("--dpi", type=int, default=150, help="숨은 글자 확인용 렌더 해상도")
        target.add_argument("--pages", type=int, default=200, help="앞에서부터 볼 쪽 수")

    check = sub.add_parser("check", help="규칙 36종으로 재고 판정한다")
    common(check)
    check.add_argument("--severity", default="info", choices=("block", "warn", "info"))
    check.add_argument("--no-deep", action="store_true", help="화면 렌더 없이 파일 안만 본다")
    check.add_argument("--json", action="store_true")
    check.set_defaults(func=cmd_check)

    hidden = sub.add_parser("hidden", help="덮여서 안 보이는데 파일에 남은 글자")
    common(hidden)
    hidden.set_defaults(func=cmd_hidden)

    secrets = sub.add_parser("secrets", help="번호 모양 — 값은 가려서 보여 준다")
    common(secrets)
    secrets.set_defaults(func=cmd_secrets)

    redact = sub.add_parser("redact", help="가린 척한 글자를 진짜로 지운다 (기본 dry run)")
    common(redact)
    redact.add_argument("--out", default="", help="새 파일 경로 (원본과 같으면 거부)")
    redact.add_argument("--contact", action="store_true", help="전화·이메일·계좌번호까지 지운다")
    redact.add_argument("--keep-metadata", action="store_true", help="메타데이터를 남긴다")
    redact.add_argument("--keep-attachments", action="store_true", help="첨부파일을 남긴다")
    redact.add_argument("--apply", action="store_true", help="실제로 쓴다")
    redact.set_defaults(func=cmd_redact)

    compare = sub.add_parser("compare", help="지우기 전/후를 같은 규칙으로 다시 잰다")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--dpi", type=int, default=150)
    compare.add_argument("--pages", type=int, default=200)
    compare.set_defaults(func=cmd_compare)

    render = sub.add_parser("render", help="한 쪽을 PNG 로 그린다 — 사람이 눈으로 보게")
    common(render)
    render.add_argument("--page", type=int, default=1)
    render.add_argument("--out-dir", default="pdf-renders")
    render.set_defaults(func=cmd_render)

    rule_parser = sub.add_parser("rules", help="규칙 목록 / 하나 설명")
    rule_parser.add_argument("--explain", default="")
    rule_parser.add_argument("--json", action="store_true")
    rule_parser.set_defaults(func=cmd_rules, file=None, dpi=150, pages=200, no_deep=False)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"⚠️ {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
