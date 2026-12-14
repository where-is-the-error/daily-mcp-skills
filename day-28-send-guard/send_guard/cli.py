"""명령줄 — MCP 없이도 같은 것을 본다.

    send-guard check examples/before          # 점수·판정·걸린 것 (보류 → exit 2)
    send-guard check examples/after --json    # 기계가 읽는 형태 (통과 → exit 0)
    send-guard spf example.com --live         # 실제 DNS
    send-guard record _dmarc.example.com TXT --live
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import address as A, alignment as AL, bundle as B, dkim as D, dmarc as DM
from . import lookalike as L, message as M, mx as X, report, rules, spf as S
from .dns import FixtureResolver, LiveResolver, load_records, normalize

EXIT = {"통과": 0, "주의": 1, "보류": 2}


def _resolver(args: argparse.Namespace):
    if getattr(args, "records", None):
        records, meta = load_records(args.records)
        return FixtureResolver(records, meta)
    return LiveResolver()


def _domain_resolver(args: argparse.Namespace, domain: str):
    """번들 안의 레코드를 쓰거나(--live 가 아니면), 파일·실제 DNS."""
    path = Path(domain)
    if path.is_dir() or path.suffix == ".json":
        loaded = B.load(path)
        resolver = B.Bundle.resolver(loaded, "live" if args.live else "fixture")
        return loaded.domain, resolver
    return normalize(domain), _resolver(args)


def cmd_check(args: argparse.Namespace) -> int:
    loaded = B.load(args.bundle)
    resolver = B.Bundle.resolver(loaded, "live" if args.live else "fixture")
    audit = B.audit(loaded, resolver, sender_ip=args.ip)
    if args.json:
        print(report.render_json(audit.to_dict()))
    else:
        print(report.render_summary(audit, limit=args.limit))
    return EXIT[audit.verdict]


def cmd_domains(args: argparse.Namespace) -> int:
    loaded = B.load(args.bundle)
    audit = B.audit(loaded, B.Bundle.resolver(loaded, "live" if args.live else "fixture"))
    print(report.render_domains(audit))
    print()
    print(report.render_summary(audit, limit=args.limit))
    return EXIT[audit.verdict]


def cmd_messages(args: argparse.Namespace) -> int:
    loaded = B.load(args.bundle)
    audit = B.audit(loaded, B.Bundle.resolver(loaded, "live" if args.live else "fixture"))
    if not audit.messages:
        print("메일이 없습니다 — domain.json 의 messages 를 확인하세요")
        return 0
    if args.json:
        print(report.render_json({name: audit.parts[f"message:{name}"].to_dict()
                                  for name in audit.messages}))
        return 0
    print(report.render_messages(audit))
    worst = max((rules.verdict(report_.findings) for key, report_ in audit.parts.items()
                 if key.startswith("message:")), default="통과")
    return EXIT[worst]


def cmd_message(args: argparse.Namespace) -> int:
    target = Path(args.file)
    if target.exists():
        parsed = M.load(target)
        result = M.audit(parsed)
        sigs = [D.parse_signature(raw) for raw in parsed.signatures()]
        align = AL.audit(parsed, sigs)
        if args.json:
            print(report.render_json({"message": result.to_dict(), "alignment": align.to_dict()}))
        else:
            print(report.render_findings(result.findings, limit=40))
            print()
            print("정렬 —")
            print(report.render_findings(align.findings, limit=10))
        return EXIT[rules.verdict(result.findings + align.findings)]
    loaded = B.load(target) if target.is_dir() else None
    if loaded is None:
        print(f"파일을 찾지 못했습니다: {args.file}")
        return 2
    audit = B.audit(loaded, B.Bundle.resolver(loaded, "live" if args.live else "fixture"))
    print(report.render_message(audit, args.name or ""))
    return 0


def _single(args: argparse.Namespace, title: str, result) -> int:
    if args.json:
        print(report.render_json(result.to_dict()))
    else:
        print(f"# {title}")
        print(report.render_findings(result.findings, limit=args.limit) or "걸린 것이 없습니다")
    return EXIT[rules.verdict(result.findings)]


def cmd_spf(args: argparse.Namespace) -> int:
    domain, resolver = _domain_resolver(args, args.target)
    result = S.audit(domain, resolver, sender_ip=args.ip)
    if not args.json:
        if result.facts.get("include_trace"):
            print("# include 사슬")
            for line in result.facts["include_trace"]:
                print(line)
            print()
    return _single(args, f"SPF {domain} — {S.summary(result)}", result)


def cmd_dmarc(args: argparse.Namespace) -> int:
    domain, resolver = _domain_resolver(args, args.target)
    return _single(args, f"DMARC {domain}", DM.audit(domain, resolver))


def cmd_dkim(args: argparse.Namespace) -> int:
    domain, resolver = _domain_resolver(args, args.target)
    selectors = [item.strip() for item in (args.selectors or "").split(",") if item.strip()]
    result = D.audit(domain, resolver, selectors or None)
    return _single(args, f"DKIM {domain} — {D.summary(result)}", result)


def cmd_mx(args: argparse.Namespace) -> int:
    domain, resolver = _domain_resolver(args, args.target)
    return _single(args, f"MX {domain} — {X.summary(X.audit(domain, resolver))}",
                   X.audit(domain, resolver))


def cmd_address(args: argparse.Namespace) -> int:
    return _single(args, f"주소 {args.address}", A.audit(args.address))


def cmd_lookalike(args: argparse.Namespace) -> int:
    domain, resolver = _domain_resolver(args, args.target)
    result = L.audit(domain, resolver, fuzzers=args.fuzzers.split(",") if args.fuzzers else None,
                     max_probe=args.max_probe)
    if args.json:
        print(report.render_json(result.to_dict()))
        return EXIT[rules.verdict(result.findings)]
    print(f"# 변형 도메인 {domain} — {L.summary(result)}")
    print(report.render_findings(result.findings, limit=args.limit))
    return EXIT[rules.verdict(result.findings)]


def cmd_record(args: argparse.Namespace) -> int:
    resolver = _resolver(args)
    name, rr = args.name, args.type.upper()
    if rr == "TXT":
        values = resolver.txt(name)
    elif rr == "MX":
        values = [str(host) for host in resolver.mx(name)]
    elif rr in ("A", "AAAA"):
        values = resolver.a(name) if rr == "A" else resolver.aaaa(name)
    elif rr == "CNAME":
        values = [resolver.cname(name) or "(없음)"]
    else:
        print(f"지원하지 않는 타입입니다: {rr} (TXT·MX·A·AAAA·CNAME)")
        return 2
    if args.json:
        print(report.render_json({"name": name, "type": rr, "values": values,
                                  "resolver": resolver.summary()}))
    else:
        print(f"{name} {rr} — {len(values)}개")
        for value in values:
            print(f"  {value}")
    return 0 if values else 1


def cmd_rules(args: argparse.Namespace) -> int:
    print(report.render_rules(args.area))
    return 0


def cmd_explain(args: argparse.Namespace) -> int:
    print(report.render_rule(args.rule))
    return 0 if args.rule in rules.RULES else 2


def cmd_compare(args: argparse.Namespace) -> int:
    before = B.load(args.before)
    after = B.load(args.after)
    diff = B.compare(
        B.audit(before, B.Bundle.resolver(before, "live" if args.live else "fixture")),
        B.audit(after, B.Bundle.resolver(after, "live" if args.live else "fixture")),
    )
    if args.json:
        print(report.render_json(diff))
    else:
        print(report.render_compare(diff))
    return EXIT[diff["after"]["verdict"]]


def cmd_overview(args: argparse.Namespace) -> int:
    print(report.render_overview())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="send-guard",
                                     description="메일을 보내기 전에 이 메일이 도착하는지")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--json", action="store_true", help="기계가 읽는 JSON")
        p.add_argument("--limit", type=int, default=20, help="보여 줄 걸린 것 수")
        p.add_argument("--records", help="저장된 레코드 JSON(픽스처)")
        p.add_argument("--live", action="store_true", help="실제 DNS(DoH)로 읽기")

    p = sub.add_parser("check", help="묶음 하나 — 점수·판정")
    p.add_argument("bundle")
    p.add_argument("--ip", default="", help="이 발송 IP 가 SPF 를 통과하는지도 본다")
    common(p)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("domains", help="도메인 네 갈래(SPF·DMARC·DKIM·MX)")
    p.add_argument("bundle")
    common(p)
    p.set_defaults(func=cmd_domains)

    p = sub.add_parser("messages", help="메일별 요약")
    p.add_argument("bundle")
    common(p)
    p.set_defaults(func=cmd_messages)

    p = sub.add_parser("message", help="메일 한 통(파일) 또는 묶음 안의 한 통")
    p.add_argument("file")
    p.add_argument("name", nargs="?", default="")
    common(p)
    p.set_defaults(func=cmd_message)

    p = sub.add_parser("spf", help="SPF 레코드·조회 예산·IP 판정")
    p.add_argument("target", help="도메인 또는 domain.json")
    p.add_argument("--ip", default="")
    common(p)
    p.set_defaults(func=cmd_spf)

    p = sub.add_parser("dmarc", help="DMARC 정책")
    p.add_argument("target")
    common(p)
    p.set_defaults(func=cmd_dmarc)

    p = sub.add_parser("dkim", help="DKIM 셀렉터·키")
    p.add_argument("target")
    p.add_argument("--selectors", default="", help="쉼표로 구분한 셀렉터")
    common(p)
    p.set_defaults(func=cmd_dkim)

    p = sub.add_parser("mx", help="MX")
    p.add_argument("target")
    common(p)
    p.set_defaults(func=cmd_mx)

    p = sub.add_parser("address", help="주소 하나")
    p.add_argument("address")
    common(p)
    p.set_defaults(func=cmd_address)

    p = sub.add_parser("lookalike", help="변형 도메인")
    p.add_argument("target")
    p.add_argument("--fuzzers", default="", help="omission,transposition,addition,homoglyph,...")
    p.add_argument("--max-probe", type=int, default=40)
    common(p)
    p.set_defaults(func=cmd_lookalike)

    p = sub.add_parser("record", help="레코드 그대로 읽기")
    p.add_argument("name")
    p.add_argument("type", nargs="?", default="TXT")
    common(p)
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("rules", help="규칙 목록")
    p.add_argument("area", nargs="?", default="")
    common(p)
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("explain", help="규칙 하나")
    p.add_argument("rule")
    common(p)
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("compare", help="전/후 비교")
    p.add_argument("before")
    p.add_argument("after")
    common(p)
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("overview", help="이 도구가 하는 것·모르는 것")
    common(p)
    p.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (B.BundleError, M.MessageError, S.SpfError, ValueError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
