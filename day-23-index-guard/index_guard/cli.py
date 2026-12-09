"""CLI — 종료 코드로 말한다: 0 통과 · 1 주의 · 2 보류 · 4 오류."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import rules as rulebook
from .audit import audit_site, compare, resolve
from .entities import page_problems
from .loader import load_site
from .model import now_utc
from .page import collect_entities
from .report import (render_compare, render_cross, render_entities, render_fix_plan,
                     render_overview, render_resolution, render_robots, render_rule,
                     render_rules, render_sitemaps, render_summary)
from .vocab import load_vocab

EXIT = {"통과": 0, "주의": 1, "보류": 2}


def _now(value: str | None) -> datetime:
    if not value:
        return now_utc()
    text = value.replace("Z", "+00:00")
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _site(path: str, host: str | None = None):
    return load_site(path, host=host)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="index-guard", description="올리기 전에 검색이 이 글을 아는지 잰다")
    parser.add_argument("--version", action="version", version="index-guard 0.1.0")
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="점수·판정·발견")
    check.add_argument("path")
    check.add_argument("--host")
    check.add_argument("--now", help="기준 시각(ISO 8601) — lastmod 미래 판정")
    check.add_argument("--limit", type=int, default=12)
    check.add_argument("--json", action="store_true")

    res = sub.add_parser("resolve", help="URL 하나 — 발견·색인·이해")
    res.add_argument("path")
    res.add_argument("url")
    res.add_argument("--ua", default="Googlebot")
    res.add_argument("--host")
    res.add_argument("--json", action="store_true")

    sm = sub.add_parser("sitemaps", help="사이트맵 파일별 통계")
    sm.add_argument("path")
    sm.add_argument("--host")

    rb = sub.add_parser("robots", help="robots.txt 판정")
    rb.add_argument("path")
    rb.add_argument("--url", default="")
    rb.add_argument("--ua", default="Googlebot")
    rb.add_argument("--host")

    en = sub.add_parser("entities", help="페이지별 엔티티")
    en.add_argument("path")
    en.add_argument("--host")

    cr = sub.add_parser("cross", help="사이트맵·canonical·엔티티 대조표")
    cr.add_argument("path")
    cr.add_argument("--host")

    cmp = sub.add_parser("compare", help="고치기 전후")
    cmp.add_argument("before")
    cmp.add_argument("after")
    cmp.add_argument("--host")

    fix = sub.add_parser("fix-plan", help="고칠 순서")
    fix.add_argument("path")
    fix.add_argument("--limit", type=int, default=10)
    fix.add_argument("--host")
    fix.add_argument("--now")

    rules = sub.add_parser("rules", help="규칙 목록")
    rules.add_argument("--area")

    explain = sub.add_parser("explain", help="규칙 하나")
    explain.add_argument("rule")

    over = sub.add_parser("overview", help="요약 + 한계")
    over.add_argument("path")
    over.add_argument("--host")

    val = sub.add_parser("validate", help="JSON-LD 파일 하나를 어휘로 검사")
    val.add_argument("file")
    val.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    try:
        if args.command == "check":
            site = _site(args.path, args.host)
            result = audit_site(site, now=_now(args.now))
            if args.json:
                print(json.dumps({
                    "score": result.score, "verdict": result.verdict,
                    "summary": result.summary, "counts": result.counts(),
                    "findings": [{"rule": f.rule, "area": f.area, "severity": f.severity,
                                  "subject": f.subject, "detail": f.detail, "fix": f.fix}
                                 for f in result.findings],
                }, ensure_ascii=False, indent=2))
            else:
                print(render_summary(result, limit=args.limit))
            return EXIT.get(result.verdict, 1)

        if args.command == "resolve":
            site = _site(args.path, args.host)
            result = resolve(site, args.url, user_agent=args.ua)
            if args.json:
                print(json.dumps({k: v for k, v in result.items() if k != "page"},
                                 ensure_ascii=False, indent=2, default=str))
            else:
                print(render_resolution(result))
            return 0 if result["verdict"].startswith("색인 가능") else 3

        if args.command == "sitemaps":
            print(render_sitemaps(_site(args.path, args.host)))
            return 0

        if args.command == "robots":
            print(render_robots(_site(args.path, args.host), args.url, args.ua))
            return 0

        if args.command == "entities":
            print(render_entities(_site(args.path, args.host)))
            return 0

        if args.command == "cross":
            print(render_cross(_site(args.path, args.host)))
            return 0

        if args.command == "compare":
            old = audit_site(_site(args.before, args.host))
            new = audit_site(_site(args.after, args.host))
            print(render_compare(compare(old, new)))
            return 0

        if args.command == "fix-plan":
            result = audit_site(_site(args.path, args.host), now=_now(args.now))
            print(render_fix_plan(result, limit=args.limit))
            return EXIT.get(result.verdict, 1)

        if args.command == "rules":
            print(render_rules(args.area))
            return 0

        if args.command == "explain":
            text = render_rule(args.rule)
            print(text)
            return 0 if rulebook.get(args.rule) else 4

        if args.command == "overview":
            site = _site(args.path, args.host)
            result = audit_site(site)
            print(render_overview(site, result, load_vocab().stats()))
            return 0

        if args.command == "validate":
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            entities, errors = collect_entities([text])
            vocab = load_vocab()
            problems = page_problems(_PseudoPage(entities=entities, ld_blocks=[text]), vocab)
            payload = {"entities": len(entities), "errors": errors,
                       "problems": [{"code": p.code, "path": p.path, "detail": p.detail,
                                     "severity": p.severity, "fix": p.fix} for p in problems]}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"엔티티 {len(entities)}개 · 오류 {len(errors)}개 · 문제 {len(problems)}건")
                for error in errors:
                    print(f"  ! {error}")
                for problem in problems:
                    print(f"  [{problem.severity}] {problem.code} — {problem.path}: {problem.detail}")
            return 0 if not errors and not any(p.severity == "block" for p in problems) else 2
    except FileNotFoundError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 4
    except (ValueError, KeyError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 4
    return 4


class _PseudoPage:
    def __init__(self, entities, ld_blocks):
        self.entities = entities
        self.ld_blocks = ld_blocks


if __name__ == "__main__":
    raise SystemExit(main())
