"""zone-guard CLI — check · file · records · mail · dnssec · delegation · ttl · fix · diff · compare."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from . import names
from .audit import audit_zone, compare_audits, summarize
from .diff import diff_zones
from .fix import plan_fixes, write_fixed
from .lint import lint_zone
from .report import (area_lines, catalog_lines, compare_lines, explain_lines,
                     finding_lines, grouped_lines, header, overview_lines)
from .rdata import parse_ttl_value
from .rule_defs import AREA_ORDER, RULE_COUNT, RULES, SEVERITY_ORDER
from .zone import load_file, load_text, parse_zone


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--origin", default=None, help="존의 origin (없으면 $ORIGIN·SOA 로)")


def _parse_at(text: str | None) -> datetime | None:
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _load(args) -> "object":
    return load_file(args.path, origin=args.origin)


def _audit(args):
    zone = _load(args)
    return zone, audit_zone(zone, now=_parse_at(getattr(args, "at", None)))


def cmd_check(args) -> int:
    zone, result = _audit(args)
    if args.json:
        payload = {
            "zone": zone.name, "origin": zone.origin, "apex": zone.apex,
            "score": result.score, "verdict": result.verdict, "counts": result.counts,
            "stats": result.stats,
            "findings": [{"rule": f.rule, "area": f.area, "severity": f.severity,
                          "line": f.line, "owner": f.owner, "detail": f.detail,
                          "title": RULES[f.rule].title} for f in result.findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return result.exit_code()
    print(header(zone, result))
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


def cmd_file(args) -> int:
    zone, result = _audit(args)
    print(header(zone, result))
    print(f"기본 TTL {zone.default_ttl} · 지시어 {len(zone.directives)}개 · $TTL {'있음' if zone.has_ttl_directive else '없음'}"
          f" · $ORIGIN {'있음' if zone.has_origin_directive else '없음'}")
    for d in zone.directives[:20]:
        print(f"  {d.line:5} {d.name} {' '.join(d.args)}")
    print("타입: " + ", ".join(f"{k} {v}" for k, v in result.stats.get("by_type", {}).items()))
    if result.stats.get("unchecked_types"):
        print("구조만 읽은 타입: " + ", ".join(result.stats["unchecked_types"]))
    print(result.summary_line())
    return 0


def cmd_records(args) -> int:
    zone = load_file(args.path, origin=args.origin)
    recs = [r for r in zone.records if not args.type or r.rtype == args.type.upper()]
    for r in recs[:args.limit]:
        print(f"{r.line:5}  {r.owner:40} {r.ttl!s:>8} {r.cls:2} {r.rtype:10} {r.rdata_text[:80]}")
    if len(recs) > args.limit:
        print(f"… 나머지 {len(recs) - args.limit}개")
    print(f"레코드 {len(recs)}개")
    return 0


def _area_report(args, areas: list[str], title: str) -> int:
    zone, result = _audit(args)
    subset = [f for f in result.findings if f.area in areas]
    print(f"# {title} — {zone.name}")
    print(result.summary_line())
    print(f"이 영역 지적 {len(subset)}건")
    for line in finding_lines(summarize(subset, None), limit=args.limit):
        print(line)
    return 0


def cmd_mail(args) -> int:
    return _area_report(args, ["txt", "mx"], "메일 — MX·SPF·DMARC")


def cmd_dnssec(args) -> int:
    return _area_report(args, ["dnssec"], "DNSSEC — DS·DNSKEY·RRSIG·NSEC3PARAM")


def cmd_delegation(args) -> int:
    return _area_report(args, ["ns", "deleg"], "NS·위임·글루")


def cmd_ttl(args) -> int:
    return _area_report(args, ["ttl", "soa"], "TTL·SOA 시계")


def cmd_name(args) -> int:
    raw = args.value
    try:
        resolved = names.to_absolute(raw, names.normalize_absolute(args.origin) if args.origin else None) \
            if (args.origin or raw == "@" or not names.is_absolute(raw)) else names.normalize_absolute(raw)
    except names.NameError_ as exc:
        print(f"오류: {exc}")
        return 1
    issues = names.validate_name(resolved)
    print(f"입력 '{raw}' → 절대 이름 {resolved} · 라벨 {names.label_count(resolved)}개")
    print(f"와이어 길이 {sum(len(x) + 1 for x in names.labels_of(resolved)) + 1}옥텟 · 밑줄 {'있음' if names.has_underscore(resolved) else '없음'}")
    if not issues:
        print("이름 문법: 문제 없음")
    for rule, detail in issues:
        print(f"{rule}: {detail}")
    return 0


def cmd_ttlvalue(args) -> int:
    value = parse_ttl_value(args.value)
    if value is None:
        print(f"오류: '{args.value}' 는 TTL 표기가 아니다 (3600 · 1h · 1w2d)")
        return 1
    print(f"'{args.value}' = {value}초 ({value / 3600:.2f}시간)")
    return 0


def cmd_fix(args) -> int:
    zone = parse_zone(Path(args.path).read_text(encoding="utf-8", errors="replace"),
                      name=Path(args.path).name, origin=args.origin)
    before = audit_zone(zone, now=_parse_at(args.at))
    out = Path(args.out)
    if out.is_dir():
        out = out / Path(args.path).name
    info = write_fixed(zone, out, now=_parse_at(args.at))
    after_zone = load_file(out)
    after = audit_zone(after_zone, now=_parse_at(args.at))
    print(f"고쳤습니다 — {info['path']} · 레코드 {info['records_in']} → {info['records_out']} · 자동 수정 {info['actions']}건")
    for line in compare_lines(compare_audits(before, after)):
        print(line)
    return 0


def cmd_compare(args) -> int:
    b = audit_zone(load_file(args.before, origin=args.origin_before), now=_parse_at(args.at))
    a = audit_zone(load_file(args.after, origin=args.origin_after), now=_parse_at(args.at))
    for line in compare_lines(compare_audits(b, a)):
        print(line)
    return 0


def cmd_diff(args) -> int:
    d = diff_zones(load_file(args.before), load_file(args.after))
    print(d.summary_line())
    for item in d.added[:args.limit]:
        print(f"  + {item[0]} {item[1]} {item[2][:70]}")
    for item in d.removed[:args.limit]:
        print(f"  - {item[0]} {item[1]} {item[2][:70]}")
    for t in d.ttl_changed[:args.limit]:
        print(f"  ~ {t['owner']} {t['type']}: TTL {t['from']} → {t['to']}")
    return 0


def cmd_catalog(args) -> int:
    if args.area and args.area not in AREA_ORDER:
        print(f"오류: 그런 영역이 없습니다: {args.area} — {', '.join(AREA_ORDER)}")
        return 1
    for line in catalog_lines(args.area):
        print(line)
    return 0


def cmd_explain(args) -> int:
    if args.rule not in RULES:
        print(f"오류: 그런 규칙이 없습니다: {args.rule}")
        return 1
    for line in explain_lines(args.rule):
        print(line)
    return 0


def cmd_overview(args) -> int:
    for line in overview_lines():
        print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="zone-guard", description="DNS 마스터 존 파일을 내보내기 전에 읽는 MCP")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("catalog", help=f"규칙 {RULE_COUNT}종"); p.add_argument("--area"); p.set_defaults(func=cmd_catalog)
    p = sub.add_parser("check", help="존 파일 하나를 채점"); p.add_argument("path"); _add_common(p)
    p.add_argument("--area"); p.add_argument("--severity", choices=list(SEVERITY_ORDER))
    p.add_argument("--areas", action="store_true"); p.add_argument("--grouped", action="store_true")
    p.add_argument("--limit", type=int, default=20); p.add_argument("--offset", type=int, default=0)
    p.add_argument("--json", action="store_true"); p.add_argument("--at", default=None)
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("file", help="존 머리·지시어·타입"); p.add_argument("path"); _add_common(p); p.add_argument("--at"); p.set_defaults(func=cmd_file)
    p = sub.add_parser("records", help="레코드 목록"); p.add_argument("path"); _add_common(p)
    p.add_argument("--type"); p.add_argument("--limit", type=int, default=40); p.set_defaults(func=cmd_records)
    for name, fn, title in (("mail", cmd_mail, "메일"), ("dnssec", cmd_dnssec, "DNSSEC"),
                            ("delegation", cmd_delegation, "위임"), ("ttl", cmd_ttl, "TTL")):
        p = sub.add_parser(name, help=f"{title} 영역 보고"); p.add_argument("path"); _add_common(p)
        p.add_argument("--limit", type=int, default=20); p.add_argument("--at", default=None)
        p.set_defaults(func=fn)
    p = sub.add_parser("name", help="도메인 이름 하나 검사"); p.add_argument("value"); p.add_argument("--origin")
    p.set_defaults(func=cmd_name)
    p = sub.add_parser("ttlvalue", help="TTL 표기 → 초"); p.add_argument("value"); p.set_defaults(func=cmd_ttlvalue)
    p = sub.add_parser("fix", help="뜻이 보존되는 수정만 새 파일에"); p.add_argument("path"); _add_common(p)
    p.add_argument("--out", required=True); p.add_argument("--at"); p.set_defaults(func=cmd_fix)
    p = sub.add_parser("compare", help="두 존의 audit 비교"); p.add_argument("before"); p.add_argument("after")
    p.add_argument("--origin-before"); p.add_argument("--origin-after"); p.add_argument("--at")
    p.set_defaults(func=cmd_compare)
    p = sub.add_parser("diff", help="두 존의 레코드 차이"); p.add_argument("before"); p.add_argument("after")
    p.add_argument("--limit", type=int, default=20); p.set_defaults(func=cmd_diff)
    p = sub.add_parser("explain", help="규칙 하나 설명"); p.add_argument("rule"); p.set_defaults(func=cmd_explain)
    p = sub.add_parser("overview", help="무엇을 하고 무엇을 하지 않나"); p.set_defaults(func=cmd_overview)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"오류: 파일이 없습니다: {exc}")
        return 1
    except (ValueError, FileExistsError, names.NameError_) as exc:
        print(f"오류: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
