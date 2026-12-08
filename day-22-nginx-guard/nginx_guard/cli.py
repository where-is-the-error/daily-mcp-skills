"""CLI — check · resolve · locations · headers · upstreams · tls · compare · rules.

    nginx-guard check examples/before
    nginx-guard resolve examples/before --host shop.example.com --uri /api/v1/orders
    nginx-guard compare examples/before examples/after
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report
from .audit import audit, compare
from .model import load_model
from .resolver import Request, resolve
from .rules import RULES


def _load(path: str, prefix: str | None = None, includes: bool = True):
    target = Path(path)
    if target.is_dir():
        target = target / "nginx.conf"
    return load_model(target, prefix=prefix or None, follow_includes=includes)


def _request(args) -> Request:
    return Request(uri=args.uri, host=args.host, method=args.method,
                   port=args.port or None, scheme=args.scheme)


def cmd_check(args) -> int:
    model = _load(args.path, args.prefix, not args.no_includes)
    result = audit(model)
    if args.json:
        print(json.dumps({
            "path": model.loaded.root, "score": result.score, "verdict": result.verdict,
            "counts": result.counts, "summary": model.summary(),
            "findings": [
                {"rule": f.rule, "severity": f.severity, "area": f.area, "where": f.where,
                 "evidence": f.evidence, "fix": f.fix}
                for f in result.findings
            ],
        }, ensure_ascii=False, indent=2))
    else:
        print(report.render_summary(result, limit=args.limit))
    if args.area:
        for finding in result.findings:
            if finding.area == args.area:
                print(report.finding_line(finding))
    return result.exit_code


def cmd_resolve(args) -> int:
    model = _load(args.path, args.prefix, not args.no_includes)
    resolution = resolve(model, _request(args), root_dir=args.root or None)
    if args.json:
        print(json.dumps({
            "server": resolution.server.label if resolution.server else None,
            "location": resolution.location.short if resolution.location else None,
            "handler": resolution.handler, "status": resolution.status,
            "target": resolution.target, "uri": resolution.uri,
            "upstream": resolution.upstream.name if resolution.upstream else None,
            "error": resolution.error, "notes": resolution.notes,
            "headers": [{"name": n, "value": v, "source": s, "always": a}
                        for n, v, s, a in resolution.headers],
        }, ensure_ascii=False, indent=2))
    else:
        print(report.render_resolution(resolution, model))
    return 3 if resolution.error else 0


def cmd_servers(args) -> int:
    print(report.render_servers(_load(args.path, args.prefix, not args.no_includes)))
    return 0


def cmd_locations(args) -> int:
    model = _load(args.path, args.prefix, not args.no_includes)
    if args.server:
        server = report._server_by_ref(model, args.server)
        lines: list[str] = []
        print(f"{', '.join(server.names)} — {server.file}:{server.line}")
        for loc in server.locations:
            report._render_location(lines, loc, 1)
        print("\n".join(lines))
    else:
        print(report.render_servers(model))
    return 0


def cmd_headers(args) -> int:
    model = _load(args.path, args.prefix, not args.no_includes)
    print(report.render_headers(model, _request(args)))
    return 0


def cmd_upstreams(args) -> int:
    print(report.render_upstreams(_load(args.path, args.prefix, not args.no_includes)))
    return 0


def cmd_tls(args) -> int:
    print(report.render_tls(_load(args.path, args.prefix, not args.no_includes)))
    return 0


def cmd_compare(args) -> int:
    before = audit(_load(args.before, args.prefix, not args.no_includes))
    after = audit(_load(args.after, args.prefix, not args.no_includes))
    print(report.render_compare(compare(before, after)))
    return 0 if after.verdict == "통과" else (1 if after.verdict == "주의" else 2)


def cmd_rules(args) -> int:
    print(report.render_rules(args.area))
    return 0


def cmd_explain(args) -> int:
    print(report.render_explain(args.rule))
    return 0 if args.rule in RULES else 1


def cmd_overview(args) -> int:
    model = _load(args.path, args.prefix, not args.no_includes)
    print(report.render_overview(model, audit(model)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nginx-guard",
                                     description="배포 전에, 이 요청이 어디로 가는지 — nginx 설정 검사")
    parser.add_argument("--version", action="version", version="nginx-guard 0.1.0")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("path", help="nginx.conf 경로")
        p.add_argument("--prefix", help="include 상대 경로의 기준 (기본: 설정 파일이 있는 폴더)")
        p.add_argument("--no-includes", action="store_true", help="include 를 펼치지 않는다")

    p = sub.add_parser("check", help="점수·판정·발견")
    common(p)
    p.add_argument("--limit", type=int, default=12, help="출력할 발견 수 (0=전부)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--area", help="이 영역만 한 줄씩 더 출력")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("resolve", help="요청 하나가 어느 server·location·upstream 으로 가는지")
    common(p)
    p.add_argument("--host", default="localhost")
    p.add_argument("--uri", default="/")
    p.add_argument("--method", default="GET")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--scheme", default="http", choices=["http", "https"])
    p.add_argument("--root", help="정적 파일 존재 확인에 쓸 document root")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("servers", help="server·location 트리")
    common(p)
    p.set_defaults(func=cmd_servers)

    p = sub.add_parser("locations", help="한 server 의 location 만")
    common(p)
    p.add_argument("--server", default="0")
    p.set_defaults(func=cmd_locations)

    p = sub.add_parser("headers", help="이 요청에 실제로 붙는 add_header")
    common(p)
    p.add_argument("--host", default="localhost")
    p.add_argument("--uri", default="/")
    p.add_argument("--method", default="GET")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--scheme", default="http", choices=["http", "https"])
    p.set_defaults(func=cmd_headers)

    p = sub.add_parser("upstreams", help="upstream 목록")
    common(p)
    p.set_defaults(func=cmd_upstreams)

    p = sub.add_parser("tls", help="TLS 요약")
    common(p)
    p.set_defaults(func=cmd_tls)

    p = sub.add_parser("compare", help="고치기 전 → 후")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--prefix")
    p.add_argument("--no-includes", action="store_true")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("rules", help="규칙 목록")
    p.add_argument("--area")
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("explain", help="규칙 하나 설명")
    p.add_argument("rule")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("overview", help="영역별·많이 걸린 규칙")
    common(p)
    p.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"오류: 파일을 찾지 못했습니다 — {exc}", file=sys.stderr)
        return 4
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
