"""CLI — MCP 없이도 같은 검사를 한다.

종료 코드: 0 통과 · 1 보류 · 2 막음 · 3 오류.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone

from . import audit as audit_module
from . import manifest as manifest_module
from . import report, spdx, typosquat
from .models import Dependency, canonical_ecosystem
from .store import Store
from .versions import try_parse

EXIT = {"통과": 0, "보류": 1, "막음": 2}


def _store(args) -> Store:
    return Store(getattr(args, "data", "") or None)


def cmd_audit(args) -> int:
    store = _store(args)
    try:
        manifest = manifest_module.detect(args.path)
    except Exception as exc:
        print(f"! {exc}", file=sys.stderr)
        return 3
    policy = spdx.Policy(project_license=manifest.project_license or "MIT")
    if args.allow:
        policy.allow_ids = tuple(item.strip() for item in args.allow.split(",") if item.strip())
    if args.block:
        policy.block_ids = tuple(item.strip() for item in args.block.split(",") if item.strip())
    result = audit_module.audit(manifest, store, policy)
    show_all = args.severity == "info"
    if args.json:
        payload = {
            "manifest": manifest.path,
            "ecosystem": manifest.ecosystem,
            "score": result.score,
            "verdict": result.verdict,
            "counts": {key: result.count(key) for key in ("block", "warn", "info")},
            "missing": result.missing,
            "deps": [{
                "name": item.dep.name,
                "spec": item.dep.spec,
                "kind": item.dep.kind,
                "resolved": item.resolution.resolved,
                "latest": item.resolution.latest,
                "score": item.score,
                "verdict": item.verdict,
                "findings": [asdict(finding) for finding in item.findings],
            } for item in result.reports],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return EXIT.get(result.verdict, 3)
    if args.severity == "block":
        print("\n".join(report.header(result) + [""] + report.summary_lines(result)))
    else:
        print(report.audit_text(result, show_all=show_all))
    return EXIT.get(result.verdict, 3)


def cmd_check(args) -> int:
    store = _store(args)
    eco = canonical_ecosystem(args.ecosystem)
    spec = args.spec
    name, at_spec = _split(args.name)
    if at_spec and not spec:
        spec = at_spec
    dep = Dependency(name=name, ecosystem=eco, spec=spec, source="(cli)")
    meta = store.load(eco, name)
    item = audit_module.check_dependency(dep, meta)
    print("\n".join(report.dep_lines(item)))
    if meta is None:
        print(f"\n스냅샷 없음 — python -m dep_guard.fetch {eco} {name}")
    print("\n" + report.LIMITS)
    return EXIT.get(item.verdict, 3)


def cmd_lookup(args) -> int:
    store = _store(args)
    eco = canonical_ecosystem(args.ecosystem)
    meta = store.load(eco, args.name)
    if meta is None:
        print(f"스냅샷이 없습니다: {eco}:{args.name}", file=sys.stderr)
        return 3
    print("\n".join(report.package_lines(meta, args.versions)))
    return 0


def cmd_license(args) -> int:
    store = _store(args)
    eco = canonical_ecosystem(args.ecosystem)
    meta = store.load(eco, args.name)
    if meta is None:
        print(f"스냅샷이 없습니다: {eco}:{args.name}", file=sys.stderr)
        return 3
    policy = spdx.Policy()
    if args.allow:
        policy.allow_ids = tuple(item.strip() for item in args.allow.split(",") if item.strip())
    if args.block:
        policy.block_ids = tuple(item.strip() for item in args.block.split(",") if item.strip())
    print("\n".join(report.license_lines(meta, policy)))
    return 0


def cmd_upgrade(args) -> int:
    store = _store(args)
    eco = canonical_ecosystem(args.ecosystem)
    meta = store.load(eco, args.name)
    if meta is None:
        print(f"스냅샷이 없습니다: {eco}:{args.name}", file=sys.stderr)
        return 3
    if try_parse(args.current) is None:
        print(f"! 버전으로 읽을 수 없습니다: {args.current}", file=sys.stderr)
        return 3
    same, major = audit_module.upgrade_path(meta, args.current, limit=args.limit)
    hints = audit_module.fix_hints(meta, args.current)
    print("\n".join(report.upgrade_lines(meta, args.current, same, major, hints)))
    return 0 if (same or major) else 1


def cmd_typosquat(args) -> int:
    eco = canonical_ecosystem(args.ecosystem)
    found = typosquat.suspects(args.name, eco)
    scope = typosquat.scope_confusion(args.name, eco)
    print(f"{args.name} ({eco})")
    for candidate, reason in found:
        print(f"  ≈ {candidate} — {reason}")
    if scope:
        print(f"  스코프만 다르고 이름은 인기 패키지 '{scope}' 와 같습니다.")
    if not found and not scope:
        print("  가까운 인기 이름이 없습니다.")
    return 0 if (found or scope) else 0


def cmd_diff(args) -> int:
    store = _store(args)
    eco = canonical_ecosystem(args.ecosystem)
    meta = store.load(eco, args.name)
    if meta is None:
        print(f"스냅샷이 없습니다: {eco}:{args.name}", file=sys.stderr)
        return 3
    old, new = meta.version(args.left), meta.version(args.right)
    if old is None or new is None:
        print("스냅샷에 두 버전이 모두 있어야 합니다.", file=sys.stderr)
        return 3
    print(f"{meta.name} {args.left} → {args.right}")
    print(f"  라이선스    {old.license or '?'} → {new.license or '?'}")
    print(f"  직접 의존성 {old.dependencies} → {new.dependencies}")
    print(f"  관리자      {old.maintainers} → {new.maintainers}")
    print(f"  설치 훅     {sorted(old.install_scripts)} → {sorted(new.install_scripts)}")
    print(f"  조언        {len(old.advisories)} → {len(new.advisories)}")
    return 0


def cmd_rules(args) -> int:
    print("\n".join(report.rule_lines()))
    return 0


def cmd_overview(args) -> int:
    store = _store(args)
    print("dep-guard — 설치 전에 의존성의 라이선스·취약점·유지보수·설치 훅·이름을 잰다.")
    print("")
    print("\n".join(report.coverage_lines(store)))
    print("")
    print(report.LIMITS)
    return 0


def _split(value: str) -> tuple[str, str]:
    if "@" in value and not value.startswith("@"):
        name, _, spec = value.partition("@")
        return name, spec
    if value.startswith("@") and value.count("@") >= 2:
        head, _, spec = value.rpartition("@")
        return head, spec
    return value, ""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dep-guard", description="설치 전 의존성 검사 (읽기 전용)")
    parser.add_argument("--data", default="", help="스냅샷 폴더 (기본 data/packages)")
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="매니페스트 전체 검사")
    audit.add_argument("path")
    audit.add_argument("--severity", choices=["block", "warn", "info"], default="info")
    audit.add_argument("--allow", default="", help="쉼표로 구분한 허용 SPDX id")
    audit.add_argument("--block", default="", help="쉼표로 구분한 금지 SPDX id")
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=cmd_audit)

    check = sub.add_parser("check", help="패키지 하나 검사")
    check.add_argument("ecosystem", choices=["npm", "pypi"])
    check.add_argument("name")
    check.add_argument("--spec", default="")
    check.set_defaults(func=cmd_check)

    lookup = sub.add_parser("lookup", help="스냅샷의 사실")
    lookup.add_argument("ecosystem", choices=["npm", "pypi"])
    lookup.add_argument("name")
    lookup.add_argument("--versions", type=int, default=5)
    lookup.set_defaults(func=cmd_lookup)

    license_parser = sub.add_parser("license", help="버전별 라이선스 판정")
    license_parser.add_argument("ecosystem", choices=["npm", "pypi"])
    license_parser.add_argument("name")
    license_parser.add_argument("--allow", default="")
    license_parser.add_argument("--block", default="")
    license_parser.set_defaults(func=cmd_license)

    upgrade = sub.add_parser("upgrade", help="안전한 다음 버전")
    upgrade.add_argument("ecosystem", choices=["npm", "pypi"])
    upgrade.add_argument("name")
    upgrade.add_argument("current")
    upgrade.add_argument("--limit", type=int, default=3)
    upgrade.set_defaults(func=cmd_upgrade)

    typosquat_parser = sub.add_parser("typosquat", help="이름 유사성")
    typosquat_parser.add_argument("name")
    typosquat_parser.add_argument("--ecosystem", default="npm", choices=["npm", "pypi"])
    typosquat_parser.set_defaults(func=cmd_typosquat)

    diff = sub.add_parser("diff", help="두 버전 비교")
    diff.add_argument("ecosystem", choices=["npm", "pypi"])
    diff.add_argument("name")
    diff.add_argument("left")
    diff.add_argument("right")
    diff.set_defaults(func=cmd_diff)

    rules_parser = sub.add_parser("rules", help="규칙 목록")
    rules_parser.set_defaults(func=cmd_rules)

    overview = sub.add_parser("overview", help="무엇을 하고 무엇을 하지 않는지")
    overview.set_defaults(func=cmd_overview)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
