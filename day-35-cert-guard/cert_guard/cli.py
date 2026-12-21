"""Command line — check · fix · host · chain · expiry · compare · scan · rules · explain."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod
from .chain import load_trust_store

CERT_SUFFIXES = {".pem", ".crt", ".cer", ".der", ".chain", ".cert", ".ca-bundle"}


def _trust(spec: str | None):
    if not spec:
        return None, None
    return load_trust_store(spec)


def _print_full(audit, limit: int) -> None:
    print(report.header(audit))
    print(report.summary(audit))
    print()
    print(report.group_table(audit))
    print()
    print(report.findings(audit, limit=limit))
    print()
    print("[PEM]")
    print(report.pem_text(audit))
    print()
    print("[체인]")
    print(report.chain_text(audit))
    print()
    print("[신뢰 경로]")
    print(report.trust_text(audit))
    print()
    print("[호스트 이름]")
    print(report.host_text(audit))
    print()
    print("[유효기간]")
    print(report.expiry_text(audit))
    print()
    print(report.LIMITS)


def cmd_check(args) -> int:
    roots, label = _trust(args.trust)
    audit = audit_mod.audit_file(args.file, hostname=args.hostname or None, at_time=args.at or None,
                                 roots=roots, roots_label=label)
    if args.json:
        print(report.to_json(audit))
        return 0
    _print_full(audit, args.limit)
    return 0


def cmd_fix(args) -> int:
    roots, label = _trust(args.trust)
    audit = audit_mod.audit_file(args.file, hostname=args.hostname or None, at_time=args.at or None,
                                 roots=roots, roots_label=label)
    res = fix_mod.write_fixed_bundle(audit, args.out, hostname=args.hostname or None,
                                     at_time=args.at or None, roots=roots, roots_label=label)
    if args.json:
        payload = {k: v for k, v in res.__dict__.items() if k != "after"}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(report.fix_result_text(res))
    if res.after is not None and res.remaining:
        print()
        print(report.findings(res.after, limit=args.limit))
    print()
    print(report.LIMITS)
    return 0


def cmd_host(args) -> int:
    roots, label = _trust(args.trust)
    audit = audit_mod.audit_file(args.file, hostname=args.hostname, at_time=args.at or None,
                                 roots=roots, roots_label=label)
    if args.json:
        match = None if audit.match is None else audit.match.__dict__
        print(json.dumps({"hostname": audit.hostname, "match": match,
                          "findings": [f.id for f in audit.by_group("host")]},
                         ensure_ascii=False, indent=2))
        return 0
    print(report.host_text(audit))
    host_findings = audit.by_group("host")
    if host_findings:
        print()
        print(report.findings(audit, groups=["host"], limit=10))
    return 0


def cmd_chain(args) -> int:
    roots, label = _trust(args.trust)
    audit = audit_mod.audit_file(args.file, hostname=args.hostname or None, at_time=args.at or None,
                                 roots=roots, roots_label=label)
    if args.json:
        print(report.to_json(audit))
        return 0
    print(report.header(audit))
    print()
    print(report.chain_text(audit))
    print()
    print(report.trust_text(audit))
    print()
    print(report.LIMITS)
    return 0


def cmd_expiry(args) -> int:
    audit = audit_mod.audit_file(args.file, at_time=args.at or None)
    if args.json:
        rows = [{"index": i + 1, "subject": c.subject.text(),
                 "not_before": c.not_before.isoformat(), "not_after": c.not_after.isoformat(),
                 "days_left": round((c.not_after - audit.at_time).total_seconds() / 86400, 2)}
                for i, c in enumerate(audit.certs)]
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print(report.expiry_text(audit))
    return 0


def cmd_compare(args) -> int:
    roots, label = _trust(args.trust)
    before = audit_mod.audit_file(args.before, hostname=args.hostname or None, at_time=args.at or None,
                                  roots=roots, roots_label=label)
    after = audit_mod.audit_file(args.after, hostname=args.hostname or None, at_time=args.at or None,
                                 roots=roots, roots_label=label)
    result = fix_mod.compare_audits(before, after)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(report.compare_text(result))
    return 0


def cmd_scan(args) -> int:
    roots, label = _trust(args.trust)
    root = Path(args.dir)
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in CERT_SUFFIXES)
    rows = []
    for path in files:
        try:
            audit = audit_mod.audit_file(path, hostname=args.hostname or None, at_time=args.at or None,
                                         roots=roots, roots_label=label)
            rows.append({"file": str(path), "score": audit.score, "verdict": audit.verdict,
                         "counts": audit.counts(), "certs": len(audit.certs),
                         "rules": sorted({f.id for f in audit.findings})})
        except Exception as exc:  # pragma: no cover
            rows.append({"file": str(path), "error": str(exc)})
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for row in rows:
        if "error" in row:
            print(f"{row['file']} · 오류 {row['error']}")
        else:
            c = row["counts"]
            print(f"{row['score']:>3}/100 {report.VERDICT_KO[row['verdict']]} · 막음 {c['block']} "
                  f"주의 {c['warn']} 참고 {c['info']} · 인증서 {row['certs']} · {row['file']}")
    print(f"\n{len(rows)}개 파일")
    return 0


def cmd_rules(args) -> int:
    rows = [f"{r.severity:<5} {r.group:<8} {r.id:<38} {r.title}"
            for r in rules_mod.by_group(args.group or None)]
    rows.append(f"\n규칙 {len(rules_mod.RULES)}종 · " + " · ".join(
        f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    print("\n".join(rows))
    return 0


def cmd_explain(args) -> int:
    r = rules_mod.BY_ID.get(args.rule)
    if r is None:
        print(f"그런 규칙이 없습니다: {args.rule}", file=sys.stderr)
        return 1
    print(f"[{r.id}] {r.title}\n영역 {r.group}({rules_mod.GROUP_KO[r.group]}) · 심각도 {r.severity}\n"
          f"괜찮은 조건: {r.fine_when}\n할 일: {r.advice}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cert-guard", description="TLS 인증서 체인을 붙이기 전에 브라우저가 받아들이는지 잰다")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="인증서 번들 하나를 잰다")
    c.add_argument("file")
    c.add_argument("--hostname", default="")
    c.add_argument("--trust", default="", help="루트 저장소: 파일 경로 · certifi · system")
    c.add_argument("--at", default="", help="검사 시각 (ISO 8601, 예: 2026-12-21T00:00:00Z)")
    c.add_argument("--json", action="store_true")
    c.add_argument("--limit", type=int, default=8)
    c.set_defaults(func=cmd_check)

    f = sub.add_parser("fix", help="보낼 체인을 새 파일에 쓰고 다시 잰다")
    f.add_argument("file")
    f.add_argument("--out", required=True)
    f.add_argument("--hostname", default="")
    f.add_argument("--trust", default="")
    f.add_argument("--at", default="")
    f.add_argument("--json", action="store_true")
    f.add_argument("--limit", type=int, default=6)
    f.set_defaults(func=cmd_fix)

    h = sub.add_parser("host", help="호스트 이름 맞춤을 본다")
    h.add_argument("file")
    h.add_argument("--hostname", required=True)
    h.add_argument("--trust", default="")
    h.add_argument("--at", default="")
    h.add_argument("--json", action="store_true")
    h.set_defaults(func=cmd_host)

    ch = sub.add_parser("chain", help="체인·신뢰 경로를 본다")
    ch.add_argument("file")
    ch.add_argument("--hostname", default="")
    ch.add_argument("--trust", default="")
    ch.add_argument("--at", default="")
    ch.add_argument("--json", action="store_true")
    ch.set_defaults(func=cmd_chain)

    e = sub.add_parser("expiry", help="만료까지 남은 날을 본다")
    e.add_argument("file")
    e.add_argument("--at", default="")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=cmd_expiry)

    cmp_p = sub.add_parser("compare", help="두 번들을 같은 잣대로 비교")
    cmp_p.add_argument("before")
    cmp_p.add_argument("after")
    cmp_p.add_argument("--hostname", default="")
    cmp_p.add_argument("--trust", default="")
    cmp_p.add_argument("--at", default="")
    cmp_p.add_argument("--json", action="store_true")
    cmp_p.set_defaults(func=cmd_compare)

    s = sub.add_parser("scan", help="폴더의 인증서 파일을 모두 잰다")
    s.add_argument("dir")
    s.add_argument("--hostname", default="")
    s.add_argument("--trust", default="")
    s.add_argument("--at", default="")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("rules", help="규칙 목록")
    r.add_argument("--group", default="")
    r.set_defaults(func=cmd_rules)

    ex = sub.add_parser("explain", help="규칙 하나 설명")
    ex.add_argument("rule")
    ex.set_defaults(func=cmd_explain)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, FileExistsError, OSError, json.JSONDecodeError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
