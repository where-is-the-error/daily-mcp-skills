"""CLI — 같은 판정을 터미널에서.

    env-guard check examples/before
    env-guard check examples/before --matrix
    env-guard check examples/before --json
    env-guard key examples/before DATABASE_URL
    env-guard layers examples/before
    env-guard store examples/before --store examples/store.json --env production
    env-guard compare examples/before examples/after
    env-guard export examples/before --out .env.example
    env-guard rules --area 비밀
    env-guard explain public-prefix-secret

종료 코드: 0 통과 · 1 주의 · 2 보류.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report
from .audit import audit, compare, EXIT
from .project import load_project
from .rules import RULES, all_findings


def _audit(path: str, store: str = "", env: str = ""):
    return audit(load_project(path, store=store or None, env=env or None))


def cmd_check(args) -> int:
    result = _audit(args.path, args.store, args.env)
    if args.json:
        print(report.render_json(result))
    else:
        print(report.render(result, limit=args.limit, show_matrix=args.matrix))
    if args.fail_on == "none":
        return 0
    if args.fail_on == "block":
        return 2 if result.counts["block"] else 0
    return result.exit_code


def cmd_matrix(args) -> int:
    result = _audit(args.path, args.store, args.env)
    print(report.render_matrix(result))
    return 0


def cmd_key(args) -> int:
    proj = load_project(args.path, store=args.store or None, env=args.env or None)
    print(report.render_key(proj, args.key))
    return 0


def cmd_layers(args) -> int:
    proj = load_project(args.path, store=args.store or None, env=args.env or None)
    print(report.render_layers(proj))
    return 0


def cmd_store(args) -> int:
    proj = load_project(args.path, store=args.store or None, env=args.env or None)
    print(report.render_store(proj))
    return 0


def cmd_compare(args) -> int:
    before = _audit(args.before, args.store, args.env)
    after = _audit(args.after, args.store, args.env)
    print(report.render_compare(compare(before, after)))
    return 0


def cmd_required(args) -> int:
    result = _audit(args.path, args.store, args.env)
    print("\n".join(result.required) if result.required else "필수(기본값 없이 읽는) 키가 없습니다.")
    return 0


def cmd_unused(args) -> int:
    result = _audit(args.path, args.store, args.env)
    print("\n".join(result.unused) if result.unused else "읽히지 않는 견본 키가 없습니다.")
    return 0


def cmd_export(args) -> int:
    proj = load_project(args.path, store=args.store or None, env=args.env or None)
    out = Path(args.out)
    if out.exists() and not args.force:
        print(f"{out} 가 이미 있습니다 — 덮어쓰지 않습니다 (--force).", file=sys.stderr)
        return 3
    keys = sorted(k for k in proj.used_keys() if not k.startswith("__"))
    out.write_text(report.render_export(keys), encoding="utf-8")
    print(f"{out} 에 키 {len(keys)}개를 썼습니다. 값은 비어 있습니다.")
    return 0


def cmd_rules(args) -> int:
    if args.json:
        print(json.dumps([r.__dict__ for r in RULES.values() if not args.area or r.area == args.area],
                         ensure_ascii=False, indent=2))
    else:
        print(report.render_rules(args.area))
    return 0


def cmd_explain(args) -> int:
    print(report.render_rule(args.rule))
    return 0


def cmd_findings(args) -> int:
    proj = load_project(args.path, store=args.store or None, env=args.env or None)
    order = {"block": 0, "warn": 1, "info": 2}
    limit = order.get(args.severity, 2)
    items = [f for f in all_findings(proj) if order.get(f.severity, 3) <= limit]
    if args.json:
        print(json.dumps([f.__dict__ for f in items], ensure_ascii=False, indent=2))
    else:
        for f in items:
            print(f"{f.severity:<5} {f.rule:<34} {f.path}:{f.line}  {f.message}")
        if not items:
            print("해당 심각도의 문제가 없습니다.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="env-guard", description="배포 전에 환경변수 계약을 잰다")
    p.add_argument("--version", action="version", version="env-guard 0.1.0")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("path", help="프로젝트 폴더 또는 파일")
        sp.add_argument("--store", default="", help="비밀 저장소의 키 목록 파일")
        sp.add_argument("--env", default="", help="지목할 환경 이름 (예: production)")

    c = sub.add_parser("check", help="점수·판정")
    common(c)
    c.add_argument("--limit", type=int, default=30)
    c.add_argument("--matrix", action="store_true", help="키 × 층 행렬도 출력")
    c.add_argument("--json", action="store_true")
    c.add_argument("--fail-on", choices=["block", "warn", "none"], default="warn")
    c.set_defaults(func=cmd_check)

    m = sub.add_parser("matrix", help="키 × 층 행렬")
    common(m)
    m.set_defaults(func=cmd_matrix)

    k = sub.add_parser("key", help="키 하나의 모든 자리")
    common(k)
    k.add_argument("key")
    k.set_defaults(func=cmd_key)

    l = sub.add_parser("layers", help="읽은 층 목록")
    common(l)
    l.set_defaults(func=cmd_layers)

    s = sub.add_parser("store", help="저장소 목록")
    common(s)
    s.set_defaults(func=cmd_store)

    f = sub.add_parser("findings", help="걸린 것만")
    common(f)
    f.add_argument("--severity", choices=["block", "warn", "info"], default="info")
    f.add_argument("--json", action="store_true")
    f.set_defaults(func=cmd_findings)

    req = sub.add_parser("required", help="기본값 없이 읽는 키")
    common(req)
    req.set_defaults(func=cmd_required)

    un = sub.add_parser("unused", help="읽히지 않는 견본 키")
    common(un)
    un.set_defaults(func=cmd_unused)

    cp = sub.add_parser("compare", help="고치기 전 → 후")
    cp.add_argument("before")
    cp.add_argument("after")
    cp.add_argument("--store", default="")
    cp.add_argument("--env", default="")
    cp.set_defaults(func=cmd_compare)

    ex = sub.add_parser("export", help="코드가 읽는 키로 .env.example 초안 (새 파일에만)")
    common(ex)
    ex.add_argument("--out", default=".env.example")
    ex.add_argument("--force", action="store_true")
    ex.set_defaults(func=cmd_export)

    r = sub.add_parser("rules", help="규칙 목록")
    r.add_argument("--area", default="")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_rules)

    e = sub.add_parser("explain", help="규칙 하나의 근거")
    e.add_argument("rule")
    e.set_defaults(func=cmd_explain)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"찾지 못했습니다: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
