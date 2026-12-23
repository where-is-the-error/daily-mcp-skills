"""CLI — `ssh-guard check <파일들>` · `catalog` · `explain` · `effective`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit as audit_mod
from . import bundle as bundle_mod
from . import report as report_mod
from . import rules as rules_mod
from . import sshconfig as client_mod
from . import sshd as sshd_mod


def guess_kind(path: Path) -> str:
    name = path.name.lower()
    if name.startswith("sshd_config") or name.endswith(".sshd") or "sshd" in name:
        return "sshd"
    if name in ("config", "ssh_config") or "ssh_config" in name:
        return "client"
    if name.startswith("authorized_keys"):
        return "ak"
    if name.startswith("known_hosts"):
        return "kh"
    if name.endswith(".pub") or name.endswith(".pem") or name.endswith(".key") or name.startswith("id_"):
        return "key"
    return "unknown"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ssh-guard", description="SSH 설정을 sshd·ssh 처럼 읽고 잠금 없이 조인다")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="파일들을 읽어 점수·판정·걸린 규칙")
    check.add_argument("files", nargs="*", help="파일 경로 (이름으로 종류를 알아본다)")
    check.add_argument("--sshd", action="append", default=[])
    check.add_argument("--ssh-config", action="append", default=[])
    check.add_argument("--authorized-keys", action="append", default=[])
    check.add_argument("--known-hosts", action="append", default=[])
    check.add_argument("--key", action="append", default=[])
    check.add_argument("--user")
    check.add_argument("--host")
    check.add_argument("--addr")
    check.add_argument("--lport", type=int)
    check.add_argument("--alias")
    check.add_argument("--home")
    check.add_argument("--now")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--effective", action="store_true")
    check.add_argument("--plan", action="store_true")
    check.add_argument("--write-sshd")
    check.add_argument("--overwrite", action="store_true")
    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area")
    catalog.add_argument("--json", action="store_true")
    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")
    effective = sub.add_parser("effective", help="유효 설정만 출력")
    effective.add_argument("--sshd")
    effective.add_argument("--ssh-config")
    effective.add_argument("--alias")
    effective.add_argument("--user")
    effective.add_argument("--host")
    effective.add_argument("--addr")
    effective.add_argument("--lport", type=int)
    effective.add_argument("--json", action="store_true")
    return parser


def _load_files(b: bundle_mod.Bundle, args) -> None:
    for path in args.sshd:
        bundle_mod.load_sshd(b, path)
    for path in args.ssh_config:
        bundle_mod.load_ssh_config(b, path)
    for path in args.authorized_keys:
        bundle_mod.load_authorized_keys(b, path)
    for path in args.known_hosts:
        bundle_mod.load_known_hosts(b, path)
    for path in args.key:
        bundle_mod.load_key(b, path)
    for raw in args.files:
        path = Path(raw)
        kind = guess_kind(path)
        if kind == "sshd":
            bundle_mod.load_sshd(b, path)
        elif kind == "client":
            bundle_mod.load_ssh_config(b, path)
        elif kind == "ak":
            bundle_mod.load_authorized_keys(b, path)
        elif kind == "kh":
            bundle_mod.load_known_hosts(b, path)
        elif kind == "key":
            bundle_mod.load_key(b, path)
        else:
            raise SystemExit(f"파일 종류를 알 수 없습니다: {path} — --sshd 등으로 지정하세요")
    for name in ("user", "host", "addr", "lport", "alias", "home", "now"):
        value = getattr(args, name, None)
        if value is not None:
            b.ctx[name] = value


def _set_ctx(b: bundle_mod.Bundle, args) -> None:
    for name in ("user", "host", "addr", "lport", "alias", "home", "now"):
        value = getattr(args, name, None)
        if value is not None:
            b.ctx[name] = value


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "catalog":
        if args.json:
            items = [r.as_dict() for r in rules_mod.RULES.values()
                     if args.area is None or r.area == args.area]
            print(json.dumps({"count": len(items), "rules": items}, ensure_ascii=False, indent=2))
        else:
            print("\n".join(rules_mod.catalog_lines(args.area)))
            counts = rules_mod.severity_counts()
            print(f"\n규칙 {rules_mod.rule_count()}종 · 막음 {counts['block']} · 주의 {counts['warn']} · "
                  f"참고 {counts['note']} · 확인 {counts['hold']}")
        return 0
    if args.command == "explain":
        print(rules_mod.explain(args.rule))
        return 0 if args.rule in rules_mod.RULES else 1
    if args.command == "effective":
        b = bundle_mod.Bundle()
        _set_ctx(b, args)
        out = []
        if args.sshd:
            doc = sshd_mod.parse_sshd_file(args.sshd)
            eff = sshd_mod.effective_sshd(doc, bundle_mod.sshd_context(b.ctx))
            if args.json:
                out.append({k: {"value": v.text, "values": v.values, "source": v.source, "default": v.default}
                            for k, v in eff.values.items()})
            else:
                out.append(report_mod.effective_text(eff))
        if args.ssh_config:
            doc = client_mod.parse_client_file(args.ssh_config)
            eff = client_mod.effective_client(doc, bundle_mod.client_alias(b.ctx), bundle_mod.client_context(b.ctx))
            if args.json:
                out.append({k: {"value": v.text, "values": v.values, "source": v.source, "default": v.default}
                            for k, v in eff.values.items()})
            else:
                out.append(report_mod.client_effective_text(eff))
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print("\n\n".join(out) if out else "출력할 설정이 없습니다")
        return 0

    # check
    b = bundle_mod.Bundle()
    _load_files(b, args)
    if not b.has_anything():
        parser.error("확인할 파일을 주세요")
    result = audit_mod.audit_bundle(b)
    if args.write_sshd:
        text, before, after = audit_mod_result = (None, None, None)
        from . import fix as fix_mod
        text, before, after = fix_mod.write_hardened_sshd(b, args.write_sshd, overwrite=args.overwrite)
        if args.json:
            print(json.dumps({"written": args.write_sshd, "message": text,
                              "compare": fix_mod.compare_dict(before, after)}, ensure_ascii=False, indent=2))
        else:
            print(text)
        return 0
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        lines = [report_mod.header(b), report_mod.context_line(b), result.summary_line(), ""]
        if args.grouped:
            lines.extend(report_mod.grouped_lines(result, limit_per_severity=args.limit))
        else:
            lines.extend(report_mod.finding_lines(result, limit=args.limit))
        lines.append("")
        lines.append(report_mod.LIMITS_LINE)
        if args.effective and b.sshd:
            lines.append("")
            lines.append("── sshd 유효 설정")
            lines.append(report_mod.effective_text(sshd_mod.effective_sshd(b.sshd, bundle_mod.sshd_context(b.ctx))))
        if args.effective and b.ssh_config:
            lines.append("")
            lines.append("── ssh 유효 설정")
            lines.append(report_mod.client_effective_text(
                client_mod.effective_client(b.ssh_config, bundle_mod.client_alias(b.ctx), bundle_mod.client_context(b.ctx))))
        if args.plan:
            from . import fix as fix_mod
            lines.append("")
            lines.append(fix_mod.harden_plan(b, result))
        print("\n".join(lines))
    return {"pass": 0, "warn": 1, "hold": 2}[result.verdict]


if __name__ == "__main__":
    sys.exit(main())
