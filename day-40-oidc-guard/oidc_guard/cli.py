"""CLI — `oidc-guard check <폴더|파일>` · `fix` · `decode` · `catalog` · `explain` · `overview`."""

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

TOOL_COUNT = 24


def load_path(path: str) -> M.Bundle:
    p = Path(path).expanduser().resolve()
    bundle = M.Bundle()
    if not p.exists():
        raise SystemExit(f"없는 경로입니다: {p}")
    if p.is_dir():
        M.load_bundle_dir(bundle, p)
        return bundle
    sibling = p.parent / "expected.json"
    if sibling.exists() and sibling.is_file():
        try:
            bundle.expected = M.Expected.from_dict(json.loads(sibling.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, ValueError):
            pass
    text = p.read_text(encoding="utf-8")
    kind = fix_mod.detect_kind(text)
    if kind == "discovery":
        M.add_discovery_text(bundle, text, bundle.expected.discovery_url)
    elif kind == "jwks":
        M.add_jwks_text(bundle, text)
    elif kind == "token":
        M.add_token_text(bundle, text.strip(), label=p.stem, kind="auto")
    else:
        raise SystemExit(f"읽을 수 없는 파일입니다: {p}")
    return bundle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oidc-guard",
                                     description="OIDC discovery·JWKS·JWT 를 믿기 전에 읽고 잰다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="묶음(폴더 또는 파일)을 읽어 점수·판정·걸린 규칙")
    check.add_argument("path", help="폴더(discovery·jwks·토큰·expected.json) 또는 파일 하나")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--plan", action="store_true", help="고치기 계획(자동/사람)")
    check.add_argument("--verification", action="store_true", help="검증 계획")
    check.add_argument("--discovery", action="store_true", help="discovery 문서 보고")
    check.add_argument("--jwks", action="store_true", help="JWKS 키 보고")
    check.add_argument("--tokens", action="store_true", help="토큰 디코딩(검증 아님)")

    fix = sub.add_parser("fix", help="자동 수정본을 새 파일에 쓰고 다시 잰다 (discovery·JWKS)")
    fix.add_argument("path", help="discovery 또는 JWKS JSON 파일")
    fix.add_argument("--out", required=True, help="새로 쓸 .json 경로")
    fix.add_argument("--overwrite", action="store_true")

    decode = sub.add_parser("decode", help="토큰 하나를 검증 없이 읽는다 (decoded ≠ verified)")
    decode.add_argument("token", help="JWT 문자열 또는 '-' (표준 입력)")
    decode.add_argument("--json", action="store_true")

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
    if args.command == "decode":
        text = sys.stdin.read() if args.token == "-" else args.token
        bundle = M.Bundle()
        entry = M.add_token_text(bundle, text.strip(), label="token", kind="auto")
        if args.json:
            parsed = entry.parsed
            print(json.dumps({
                "kind": parsed.kind, "error": parsed.error, "header": parsed.header,
                "payload": parsed.payload, "notices": [n.as_dict() for n in parsed.notices],
                "header_duplicates": parsed.header_dups, "payload_duplicates": parsed.payload_dups,
                "sig_bytes": None if parsed.signature is None else len(parsed.signature),
                "note": "decoded ≠ verified",
            }, ensure_ascii=False, indent=2))
        else:
            print(report_mod.token_decode_text(entry))
        return 0 if not entry.parsed.error else 2

    if args.command == "fix":
        path = Path(args.path).expanduser().resolve()
        if not path.exists():
            raise SystemExit(f"없는 파일입니다: {path}")
        text = path.read_text(encoding="utf-8")
        before_bundle = load_path(str(path))
        before = audit_mod.audit_bundle(before_bundle)
        try:
            outcome = fix_mod.write_fixed(text, args.out, kind="auto", overwrite=args.overwrite)
        except (FileExistsError, ValueError) as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 1
        print(f"새 파일: {outcome['path']}")
        print(f"자동 수정 {len(outcome['changes'])}개" + (":" if outcome["changes"] else ""))
        for change in outcome["changes"]:
            print(f"  - {change}")
        if outcome["skipped"]:
            print("건너뜀(사람 몫): " + "; ".join(outcome["skipped"][:6]))
        after_bundle = load_path(str(path))
        kind = outcome["kind"]
        if kind == "discovery":
            M.add_discovery_text(after_bundle, outcome["text"], before_bundle.discovery_source)
        else:
            M.add_jwks_text(after_bundle, outcome["text"])
        after = audit_mod.audit_bundle(after_bundle)
        print(report_mod.compare_text(before, after))
        if after.findings:
            print("\n".join(report_mod.finding_lines(after, limit=12)))
        return _exit_code(after)

    bundle = load_path(args.path)
    if not bundle.has_anything():
        raise SystemExit(f"읽을 discovery·JWKS·토큰이 없습니다: {args.path}")
    result = audit_mod.audit_bundle(bundle)

    if args.command == "check":
        if args.json:
            payload = result.as_dict()
            payload["summary"] = bundle.summary()
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(report_mod.audit_text(bundle, result, limit=args.limit, grouped=args.grouped))
            if args.tokens:
                print()
                for entry in bundle.tokens:
                    print(report_mod.token_decode_text(entry))
                    print()
            if args.discovery:
                print("\n" + report_mod.discovery_report_text(bundle))
            if args.jwks:
                print("\n" + report_mod.jwks_report_text(bundle))
            if args.plan:
                print("\n" + report_mod.harden_plan_text(fix_mod.harden_plan(bundle, result)))
            if args.verification:
                print("\n" + report_mod.verification_text(fix_mod.verification_plan(bundle)))
        return _exit_code(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
