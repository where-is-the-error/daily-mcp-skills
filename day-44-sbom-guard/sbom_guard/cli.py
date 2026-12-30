"""CLI — `sbom-guard check <폴더>` · `lint` · `file` · `catalog` · `explain` · `overview` ·
`graph` · `licenses` · `completeness` · `fix` · `compare` · `diff` · `purl` · `expr`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report as report_mod
from .audit import (audit_bundle, compare_audits, completeness_stats, license_stats,
                    summarize)
from .diff import diff_sboms
from .errors import PurlError
from .fix import write_fixed
from .graph import analyze as analyze_graph
from .lint import lint_bundle, lint_doc
from .purl import parse_purl
from .rule_defs import AREA_ORDER, SEVERITY_LABEL, WARN, BLOCK, NOTE, HOLD
from .sbom import Bundle, load_bundle_dir, load_file, load_text
from .spdx_expr import parse_expression


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sbom-guard",
                                     description="SBOM(CycloneDX·SPDX)을 내보내기 전에 읽는다")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="묶음 폴더를 읽어 점수·판정·걸린 규칙")
    check.add_argument("path")
    check.add_argument("--json", action="store_true")
    check.add_argument("--limit", type=int, default=20)
    check.add_argument("--grouped", action="store_true")
    check.add_argument("--areas", action="store_true", help="영역별 집계")
    check.add_argument("--docs", action="store_true", help="문서 목록")

    lint = sub.add_parser("lint", help="점수 없이 걸린 것만")
    lint.add_argument("path")
    lint.add_argument("--json", action="store_true")
    lint.add_argument("--limit", type=int, default=20)
    lint.add_argument("--area", choices=AREA_ORDER)
    lint.add_argument("--severity", choices=[BLOCK, WARN, NOTE, HOLD])

    file_p = sub.add_parser("file", help="문서 하나를 검사")
    file_p.add_argument("path")
    file_p.add_argument("--json", action="store_true")
    file_p.add_argument("--limit", type=int, default=30)

    catalog = sub.add_parser("catalog", help="규칙 목록")
    catalog.add_argument("--area", choices=AREA_ORDER)
    catalog.add_argument("--json", action="store_true")

    explain = sub.add_parser("explain", help="규칙 하나 설명")
    explain.add_argument("rule")

    sub.add_parser("overview", help="이 도구가 무엇을 하고 무엇을 하지 않는지")

    graph = sub.add_parser("graph", help="의존성 그래프 요약")
    graph.add_argument("path")
    graph.add_argument("--json", action="store_true")

    licenses = sub.add_parser("licenses", help="라이선스 id·갈래 집계")
    licenses.add_argument("path")
    licenses.add_argument("--json", action="store_true")

    comp = sub.add_parser("completeness", help="컴포넌트가 채운 비율(버전·식별자·해시·라이선스·공급자·그래프)")
    comp.add_argument("path")
    comp.add_argument("--json", action="store_true")

    fix = sub.add_parser("fix", help="고칠 수 있는 것만 새 폴더에 쓰고 다시 잰다 (원본 불변)")
    fix.add_argument("path")
    fix.add_argument("--out", required=True)
    fix.add_argument("--json", action="store_true")

    compare = sub.add_parser("compare", help="before/after 폴더의 점수·규칙을 견준다")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--json", action="store_true")

    diff = sub.add_parser("diff", help="기준 SBOM 과 새 SBOM 의 컴포넌트·간선·취약점 변화")
    diff.add_argument("base")
    diff.add_argument("current")
    diff.add_argument("--json", action="store_true")

    purl = sub.add_parser("purl", help="Package URL 하나를 읽는다")
    purl.add_argument("value")
    purl.add_argument("--json", action="store_true")

    expr = sub.add_parser("expr", help="SPDX 라이선스 식 하나를 읽는다")
    expr.add_argument("value")
    expr.add_argument("--json", action="store_true")
    return parser


def _exit_code(verdict: str) -> int:
    return {"pass": 0, "warn": 1, "hold": 2}[verdict]


def _load_one(target: str):
    p = Path(target).expanduser().resolve()
    if not p.exists():
        raise SystemExit(f"경로가 없습니다: {p}")
    if p.is_dir():
        return load_bundle_dir(p)
    bundle = Bundle()
    bundle.add_file(p)
    return bundle


def cmd_check(args) -> int:
    bundle = _load_one(args.path)
    result = audit_bundle(bundle)
    if args.json:
        payload = {"header": report_mod.header(bundle, result), **result.to_dict()}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return _exit_code(result.verdict)
    lines = [report_mod.header(bundle, result), result.summary_line()]
    if args.docs:
        lines.append("")
        lines.append("## 문서")
        lines.extend(report_mod.documents_lines(bundle))
    if args.areas:
        lines.append("")
        lines.append("## 영역")
        lines.extend(report_mod.area_lines(result))
    lines.append("")
    if args.grouped:
        lines.extend(report_mod.grouped_lines(result, limit=args.limit))
    else:
        lines.extend(report_mod.finding_lines(result, limit=args.limit))
    print("\n".join(lines))
    return _exit_code(result.verdict)


def cmd_lint(args) -> int:
    bundle = _load_one(args.path)
    findings = lint_bundle(bundle)
    result = summarize(findings, {})
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return _exit_code(result.verdict)
    lines = [report_mod.header(bundle, result), result.summary_line()]
    lines.extend(report_mod.finding_lines(findings, limit=args.limit, area=args.area,
                                          severity=args.severity))
    print("\n".join(lines))
    return _exit_code(result.verdict)


def cmd_file(args) -> int:
    p = Path(args.path).expanduser().resolve()
    doc = load_file(p)
    findings = sorted(lint_doc(doc), key=lambda f: f.sort_key())
    result = summarize(findings, {})
    if args.json:
        print(json.dumps({"document": doc.to_dict(), **result.to_dict()},
                         ensure_ascii=False, indent=2))
        return _exit_code(result.verdict)
    lines = [f"{doc.file} — {doc.format} {doc.spec_version or '-'} · {doc.size}바이트",
             result.summary_line()]
    lines.extend(report_mod.finding_lines(result, limit=args.limit))
    print("\n".join(lines))
    return _exit_code(result.verdict)


def cmd_catalog(args) -> int:
    if args.json:
        from .rule_defs import RULES
        out = [{"id": r.id, "area": r.area, "severity": r.severity, "summary": r.summary,
                "fixable": r.fixable} for r in RULES.values() if not args.area or r.area == args.area]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print("\n".join(report_mod.catalog_lines(args.area)))
    return 0


def cmd_explain(args) -> int:
    print("\n".join(report_mod.explain_lines(args.rule)))
    return 0


def cmd_overview(_args) -> int:
    print("\n".join(report_mod.overview_lines()))
    return 0


def cmd_graph(args) -> int:
    from .lint_cdx import _component_items, _Ctx, _known_refs
    bundle = _load_one(args.path)
    printed = False
    for doc in bundle.all_docs():
        if not doc.is_cyclonedx:
            continue
        ctx = _Ctx(doc)
        items = _component_items(ctx)
        root = None
        meta = (doc.data or {}).get("metadata")
        if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
            r = meta["component"].get("bom-ref")
            root = r if isinstance(r, str) and r else None
        rep = analyze_graph(_known_refs(ctx, items), (doc.data or {}).get("dependencies") or [], root)
        if args.json:
            print(json.dumps({"file": doc.file, "known": len(rep.known),
                              "edges": sum(len(v) for v in rep.adjacency.values()),
                              "max_depth": rep.max_depth, "root": rep.root,
                              "cycles": rep.cycles, "unknown_refs": rep.unknown_refs,
                              "dangling": rep.dangling, "unlisted": rep.unlisted,
                              "unreachable": rep.unreachable, "root_missing": rep.root_missing,
                              "duplicate_edges": rep.duplicate_edges,
                              "duplicate_entries": rep.duplicate_entries},
                             ensure_ascii=False, indent=2))
        else:
            print(f"# {doc.file}")
            print("\n".join(report_mod.graph_lines(rep)))
        printed = True
    if not printed:
        print("CycloneDX 문서가 없습니다")
    return 0


def cmd_licenses(args) -> int:
    bundle = _load_one(args.path)
    stats = license_stats(bundle)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    print(f"컴포넌트·패키지 {stats['total']} · 라이선스 없음 {stats['missing']} · "
          f"카피레프트 {stats['copyleft']}")
    print("갈래: " + ", ".join(f"{k} {v}" for k, v in stats["by_class"].items()))
    for k, v in list(stats["by_id"].items())[:30]:
        print(f"  {k:40} {v}")
    return 0


def cmd_completeness(args) -> int:
    bundle = _load_one(args.path)
    stats = completeness_stats(bundle)
    n = stats["components"]
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    print(f"컴포넌트 {n}")
    for key in ("version", "identifier", "hash", "license", "supplier", "author", "dependency_listed"):
        pct = (100.0 * stats[key] / n) if n else 0.0
        print(f"  {key:18} {stats[key]:5}/{n} ({pct:.1f}%)")
    return 0


def cmd_fix(args) -> int:
    bundle = _load_one(args.path)
    before = audit_bundle(bundle)
    try:
        out = write_fixed(bundle, args.out)
    except FileExistsError as exc:
        print(f"오류: {exc}")
        return 2
    after_bundle = load_bundle_dir(out["out_dir"])
    after = audit_bundle(after_bundle)
    comp = compare_audits(before, after)
    if args.json:
        print(json.dumps({"fix": out, "compare": comp}, ensure_ascii=False, indent=2))
        return _exit_code(after.verdict)
    lines = [f"고쳤습니다 — {out['out_dir']} · 문서 {len(out['written'])}개 · 자동 수정 {out['action_count']}건"]
    for a in out["actions"]:
        lines.append(f"  [{a['rule']}] {a['description']} ({a['file']} · {a['path']})")
    lines.append("")
    lines.extend(report_mod.compare_lines(comp))
    print("\n".join(lines))
    return _exit_code(after.verdict)


def cmd_compare(args) -> int:
    before = audit_bundle(_load_one(args.before))
    after = audit_bundle(_load_one(args.after))
    comp = compare_audits(before, after)
    if args.json:
        print(json.dumps(comp, ensure_ascii=False, indent=2))
        return 0
    print("\n".join(report_mod.compare_lines(comp)))
    return 0


def cmd_diff(args) -> int:
    base_bundle, new_bundle = _load_one(args.base), _load_one(args.current)
    def first_cdx(b: Bundle):
        for doc in b.all_docs():
            if doc.is_cyclonedx:
                return doc
        raise SystemExit("CycloneDX 문서가 없습니다")
    d = diff_sboms(first_cdx(base_bundle), first_cdx(new_bundle))
    if args.json:
        print(json.dumps(d.to_dict(), ensure_ascii=False, indent=2))
        return 0
    print(d.summary_line())
    for k in d.added[:20]:
        print(f"  + {k}")
    for k in d.removed[:20]:
        print(f"  - {k}")
    for v in d.version_changed[:20]:
        print(f"  ~ {v['key']}: {v['from']} → {v['to']}")
    for l in d.license_changed[:20]:
        print(f"  L {l['key']}: {l['from']} → {l['to']}")
    for h in d.hash_changed[:20]:
        print(f"  H {h['key']}: {h['from']} → {h['to']}")
    for v in d.vulns_added[:20]:
        print(f"  V+ {v}")
    for v in d.vulns_removed[:20]:
        print(f"  V- {v}")
    return 0


def cmd_purl(args) -> int:
    try:
        p = parse_purl(args.value)
    except PurlError as exc:
        if args.json:
            print(json.dumps({"valid": False, "kind": exc.kind, "error": exc.message},
                             ensure_ascii=False, indent=2))
        else:
            print(f"문법 오류({exc.kind}): {exc.message}")
        return 2
    out = {"valid": True, **p.to_dict(), "type_case_ok": p.type_case_ok,
           "qualifiers_sorted": p.qualifiers_sorted, "canonical": p.canonical()}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"type {p.type} · namespace {p.namespace} · name {p.name} · version {p.version}")
        print(f"qualifiers {p.qualifiers} · subpath {p.subpath}")
        print(f"canonical {p.canonical()}")
    return 0


def cmd_expr(args) -> int:
    res = parse_expression(args.value)
    if args.json:
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"valid={res.valid}" + (f" · {res.error}" if res.error else ""))
        print(f"ids {res.ids} · exceptions {res.exceptions} · deprecated {res.deprecated}")
        if res.unknown_ids:
            print(f"unknown ids {res.unknown_ids}")
        if res.unknown_exceptions:
            print(f"unknown exceptions {res.unknown_exceptions}")
        if res.valid:
            print(f"classes {sorted(res.classes())}")
    return 0 if res.valid else 2


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "check": cmd_check, "lint": cmd_lint, "file": cmd_file, "catalog": cmd_catalog,
        "explain": cmd_explain, "overview": cmd_overview, "graph": cmd_graph,
        "licenses": cmd_licenses, "completeness": cmd_completeness, "fix": cmd_fix,
        "compare": cmd_compare, "diff": cmd_diff, "purl": cmd_purl, "expr": cmd_expr,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
