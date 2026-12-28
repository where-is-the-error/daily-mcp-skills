#!/usr/bin/env python3
"""Corpus probe — read public schemas and operations (kept outside the repo).

    python3 tools/corpus_probe.py --corpus /workspace/.tmp-day42/corpus/collected \
        --out work/corpus-report.json

The corpus is NOT stored in this repository. Where it came from (2026-12-28 KST):
  · schemas/github.graphql   — octokit/graphql-schema `schema.graphql` (GitHub GraphQL API)
  · schemas/gitlab.graphql   — GitLab.com /api/graphql anonymous introspection → SDL
  · schemas/saleor.graphql   — saleor/saleor `saleor/graphql/schema.graphql`
  · schemas/hive-*.graphql   — graphql-hive/console integration-tests fixtures
  · schemas/inspector-*.graphql — graphql-hive/graphql-inspector example/integration fixtures
  · operations/gitlab/*.graphql — gitlabhq/gitlabhq `**/*.graphql` (1,216 operation/fragment files)
"""

from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))

import argparse
import glob
import json
import os
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from graphql_guard.audit import audit_bundle
from graphql_guard.bundle import Bundle, OperationFile
from graphql_guard.diff import compare_schemas
from graphql_guard.errors import GraphQLError
from graphql_guard.parser import parse_document
from graphql_guard.schema import build_schema

DIFF_PAIRS = [
    ("inspector-integration_tests_2027_schema-before.graphql", "inspector-integration_tests_2027_schema-after.graphql"),
    ("inspector-integration_tests_2088_old.graphql", "inspector-integration_tests_2088_new.graphql"),
    ("inspector-integration_tests_2239_oldSchema.graphql", "inspector-integration_tests_2239_newSchema.graphql"),
    ("inspector-integration_tests_2961_old.graphql", "inspector-integration_tests_2961_new.graphql"),
    ("inspector-example_schemas_schema.graphql", "inspector-example_schemas_new.graphql"),
    ("inspector-example_schemas_schema.graphql", "inspector-example_schemas_new-valid.graphql"),
    ("hive-integration-tests_fixtures_init-schema.graphql", "hive-integration-tests_fixtures_breaking-schema.graphql"),
    ("hive-integration-tests_fixtures_init-schema.graphql", "hive-integration-tests_fixtures_breaking-schema-detailed.graphql"),
    ("hive-integration-tests_fixtures_init-schema.graphql", "hive-integration-tests_fixtures_nonbreaking-schema.graphql"),
    ("hive-integration-tests_fixtures_init-schema-detailed.graphql", "hive-integration-tests_fixtures_comments-to-descriptions.graphql"),
    ("hive-integration-tests_fixtures_enum-with-deprecation-init.graphql", "hive-integration-tests_fixtures_enum-with-deprecation-change.graphql"),
    ("hive-integration-tests_fixtures_interface-extension-init.graphql", "hive-integration-tests_fixtures_interface-extension-change.graphql"),
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _classify(path: Path) -> str:
    """'schema' if the file has any SDL definition, else 'operation'."""
    try:
        doc = parse_document(_read(path), path.name)
    except GraphQLError:
        return "unparseable"
    return "schema" if doc.schema_definitions() else "operation"


def probe_schema(path: Path) -> dict:
    text = _read(path)
    started = time.perf_counter()
    try:
        doc = parse_document(text, path.name)
        parse_ms = (time.perf_counter() - started) * 1000
    except GraphQLError as exc:
        return {"name": path.name, "bytes": len(text.encode()), "parse_ok": False,
                "error": f"[{exc.code}] {exc.message} (줄 {exc.line}, 열 {exc.col})",
                "ms": round((time.perf_counter() - started) * 1000, 1)}
    started = time.perf_counter()
    model = build_schema([(path.name, doc)])
    build_ms = (time.perf_counter() - started) * 1000
    result = audit_bundle(Bundle(schema_text=text, schema_file=path.name))
    sev = Counter(f.severity for f in result.findings)
    stats = result.schema_stats
    return {
        "name": path.name, "bytes": len(text.encode()), "parse_ok": True,
        "parse_ms": round(parse_ms, 1), "build_ms": round(build_ms, 1),
        "types": stats.get("types", 0), "fields": stats.get("fields", 0),
        "args": stats.get("args", 0), "enum_values": stats.get("enum_values", 0),
        "structural_issues": len(model.issues),
        "block": sev["block"], "warn": sev["warn"], "note": sev["note"],
        "rules_hit": len(result.by_rule),
        "top_rules": Counter(result.by_rule).most_common(6),
        "issues_rules": dict(Counter(i.rule for i in model.issues).most_common(8)),
    }


def probe_operation_bundle(schema_path: Path, op_paths: list[Path]) -> dict:
    started = time.perf_counter()
    bundle = Bundle(schema_text=_read(schema_path), schema_file=schema_path.name)
    for path in op_paths:
        bundle.operations.append(OperationFile(name=path.name, text=_read(path)))
    load_s = time.perf_counter() - started
    started = time.perf_counter()
    result = audit_bundle(bundle)
    audit_ms = (time.perf_counter() - started) * 1000
    depths = [m.depth for m in result.metrics]
    costs = sorted(m.complexity for m in result.metrics)
    return {
        "schema": schema_path.name, "files": len(op_paths),
        "parsed": result.operations_parsed, "operations": len(result.metrics),
        "load_s": round(load_s, 2), "audit_ms": round(audit_ms, 1),
        "counts": result.counts, "rules_hit": len(result.by_rule),
        "by_rule": Counter(result.by_rule).most_common(40),
        "depth_median": statistics.median(depths) if depths else None,
        "depth_max": max(depths) if depths else None,
        "complexity_median": statistics.median(costs) if costs else None,
        "complexity_p90": costs[int(len(costs) * 0.9)] if costs else None,
        "complexity_max": max(costs) if costs else None,
        "introspection_ops": sum(1 for m in result.metrics if m.introspection),
        "aliases_total": sum(m.aliases for m in result.metrics),
        "fragment_unknown": result.by_rule.get("op-fragment-unknown", 0),
        "fragment_duplicate": result.by_rule.get("op-fragment-duplicate", 0),
    }


def probe_diff_pairs(corpus_dir: Path) -> list[dict]:
    schema_dir = corpus_dir / "schemas"
    out: list[dict] = []
    for base, new in DIFF_PAIRS:
        a, b = schema_dir / base, schema_dir / new
        if not (a.is_file() and b.is_file()):
            continue
        ma = build_schema([(base, parse_document(_read(a), base))])
        mb = build_schema([(new, parse_document(_read(b), new))])
        changes = compare_schemas(ma, mb)
        counts = Counter(c.kind for c in changes)
        out.append({
            "baseline": base.replace("inspector-", "").replace("hive-", ""),
            "current": new.replace("inspector-", "").replace("hive-", ""),
            "breaking": counts["breaking"], "dangerous": counts["dangerous"],
            "compatible": counts["compatible"],
            "breaking_rules": sorted({c.rule for c in changes if c.kind == "breaking"}),
        })
    return out


def run_probe(corpus_dir: Path, out: Path | None = None) -> dict:
    corpus_dir = Path(corpus_dir)
    schema_files = sorted((corpus_dir / "schemas").glob("*.graphql"))
    classification = {p.name: _classify(p) for p in schema_files}
    schema_probes = [probe_schema(p) for p in schema_files if classification[p.name] == "schema"]
    schema_probes.extend(probe_schema(p) for p in schema_files if classification[p.name] == "unparseable")
    main_names = {"github.graphql", "gitlab.graphql", "saleor.graphql"}
    op_dir = corpus_dir / "operations" / "gitlab"
    op_paths = sorted(op_dir.glob("*.graphql")) if op_dir.is_dir() else []
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_dir": str(corpus_dir),
        "schema_files": len(schema_files),
        "schema_classification": Counter(classification.values()),
        "schemas_main": [s for s in schema_probes if s["name"] in main_names],
        "schemas_other": [s for s in schema_probes if s["name"] not in main_names and s.get("parse_ok")],
        "schema_parse_failures": [s for s in schema_probes if not s.get("parse_ok")],
        "design_top": Counter(
            (rule, count) for s in schema_probes if s["name"] in main_names
            for rule, count in s.get("top_rules", [])).most_common(12),
        "diff_pairs": probe_diff_pairs(corpus_dir),
    }
    if op_paths and (corpus_dir / "schemas" / "gitlab.graphql").is_file():
        report["operations_gitlab"] = probe_operation_bundle(corpus_dir / "schemas" / "gitlab.graphql", op_paths)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day42/corpus/collected")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "work" / "corpus-report.json"))
    args = parser.parse_args()
    report = run_probe(Path(args.corpus), Path(args.out))
    ops = report.get("operations_gitlab", {})
    print("schemas:", report["schema_files"], "classified:", dict(report["schema_classification"]))
    for s in report["schemas_main"]:
        print(f"  {s['name']}: types {s['types']} fields {s['fields']} warn {s['warn']} note {s['note']} "
              f"parse {s['parse_ms']}ms build {s['build_ms']}ms")
    if ops:
        print(f"  gitlab ops: {ops['files']} files parsed {ops['parsed']} operations {ops['operations']} "
              f"audit {ops['audit_ms']}ms counts {ops['counts']} rules {ops['rules_hit']}")
        print(f"  depth med {ops['depth_median']} max {ops['depth_max']} · complexity med {ops['complexity_median']} "
              f"p90 {ops['complexity_p90']} max {ops['complexity_max']} · introspection {ops['introspection_ops']}")
    for p in report["diff_pairs"]:
        print(f"  diff {p['baseline']} → {p['current']}: B={p['breaking']} D={p['dangerous']} C={p['compatible']}")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
