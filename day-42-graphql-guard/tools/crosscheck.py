#!/usr/bin/env python3
"""Independent cross-check against graphql-core (pip install graphql-core).

    python3 tools/crosscheck.py --corpus /workspace/.tmp-day42/corpus/collected \
        --out work/crosscheck.json

Compares, without storing the corpus in the repo:
  1. SDL parse success (ours vs graphql.parse)
  2. schema counts for github/gitlab/saleor (types, fields, args, enum values)
  3. operation parse success for the 1,216 GitLab operation files
  4. per-document validation: "does any SPEC rule fire" vs "graphql.validate() reports errors"
  5. our examples (before/after) validation against graphql-core
"""

from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))

import argparse
import glob
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from graphql_guard.errors import GraphQLError
from graphql_guard.parser import parse_document
from graphql_guard.policy import Policy
from graphql_guard.schema import build_schema
from graphql_guard.validate import SPEC_RULES, validate_document

try:
    from graphql import build_schema as gql_build_schema
    from graphql import parse as gql_parse
    from graphql import validate as gql_validate
except Exception as exc:  # pragma: no cover
    raise SystemExit(f"graphql-core 가 필요합니다: pip install graphql-core ({exc})")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def count_schema(sdl: str) -> dict:
    """Counts from graphql-core: user types (excluding __ and the 5 built-in scalars)."""
    schema = gql_build_schema(sdl)
    builtin_scalars = {"Int", "Float", "String", "Boolean", "ID"}
    user = [t for t in schema.type_map.values()
            if not t.name.startswith("__") and t.name not in builtin_scalars]
    fields = args = enum_values = 0
    for t in user:
        kind = type(t).__name__
        if kind in ("GraphQLObjectType", "GraphQLInterfaceType"):
            for f in t.fields.values():
                fields += 1
                args += len(f.args)
        elif kind == "GraphQLInputObjectType":
            fields += len(t.fields)
        elif kind == "GraphQLEnumType":
            enum_values += len(t.values)
    return {"types": len(user), "fields": fields, "args": args, "enum_values": enum_values}


def compare_schema_counts(ours_model, sdl: str) -> dict:
    ours = ours_model.stats()
    gql = count_schema(sdl)
    return {"ours": {"types": ours["types"], "fields": ours["fields"], "args": ours["args"],
                     "enum_values": ours["enum_values"]},
            "graphql_core": gql,
            "match": (ours["types"], ours["fields"], ours["args"], ours["enum_values"])
            == (gql["types"], gql["fields"], gql["args"], gql["enum_values"])}


def compare_operations(ours_schema, gql_schema, files: list[Path]) -> dict:
    ours_parse = gql_parse_ok = parse_diff = 0
    agree = disagree = 0
    mismatches: list[dict] = []
    rule_hits: Counter = Counter()
    started = time.perf_counter()
    for path in files:
        text = _read(path)
        name = path.name
        try:
            doc = parse_document(text, name)
            o_ok = True
        except GraphQLError as exc:
            o_ok = False
            doc = None
            o_err = f"[{exc.code}] {exc.message}"
        try:
            gdoc = gql_parse(text)
            g_ok = True
        except Exception as exc:
            g_ok = False
            gdoc = None
            g_err = str(exc).split("\n")[0]
        ours_parse += o_ok
        gql_parse_ok += g_ok
        if o_ok != g_ok:
            parse_diff += 1
            mismatches.append({"file": name, "kind": "parse", "ours": o_ok, "graphql_core": g_ok,
                               "detail": o_err if not o_ok else g_err})
        if not (o_ok and g_ok):
            continue
        findings = validate_document(doc, ours_schema, name, policy=Policy())
        for f in findings:
            rule_hits[f.rule] += 1
        o_invalid = any(f.rule in SPEC_RULES for f in findings)
        errors = gql_validate(gql_schema, gdoc)
        g_invalid = len(errors) > 0
        if o_invalid == g_invalid:
            agree += 1
        else:
            disagree += 1
            mismatches.append({
                "file": name, "kind": "validate", "ours_invalid": o_invalid,
                "graphql_core_invalid": g_invalid,
                "our_rules": sorted({f.rule for f in findings if f.rule in SPEC_RULES})[:5],
                "gql_errors": [str(e.message)[:120] for e in errors[:3]],
            })
    return {
        "files": len(files), "ours_parse_ok": ours_parse, "graphql_core_parse_ok": gql_parse_ok,
        "parse_agreement": len(files) - parse_diff, "parse_diff": parse_diff,
        "validation_compared": agree + disagree, "validation_agree": agree, "validation_disagree": disagree,
        "mismatches": mismatches[:20], "mismatch_count": len(mismatches),
        "rule_hits": dict(rule_hits.most_common(25)),
        "seconds": round(time.perf_counter() - started, 1),
    }


def compare_sdl_parse(files: list[Path]) -> dict:
    agree = diff = 0
    mismatches = []
    for path in files:
        text = _read(path)
        try:
            parse_document(text, path.name)
            o = True
        except GraphQLError:
            o = False
        try:
            gql_parse(text)
            g = True
        except Exception:
            g = False
        if o == g:
            agree += 1
        else:
            diff += 1
            mismatches.append({"file": path.name, "ours": o, "graphql_core": g})
    return {"files": len(files), "agree": agree, "diff": diff, "mismatches": mismatches[:10]}


def crosscheck(corpus_dir: Path, out: Path | None = None,
               examples_dir: Path | None = None) -> dict:
    corpus_dir = Path(corpus_dir)
    schema_dir = corpus_dir / "schemas"
    schema_files = sorted(schema_dir.glob("*.graphql"))
    report: dict = {"generated_at": datetime.now(timezone.utc).isoformat(), "corpus_dir": str(corpus_dir)}

    # 1) SDL parse agreement over every .graphql under schemas/
    report["sdl_parse"] = compare_sdl_parse(schema_files)

    # 2) schema counts for the big three
    counts = {}
    for name in ("github.graphql", "gitlab.graphql", "saleor.graphql"):
        path = schema_dir / name
        if not path.is_file():
            continue
        sdl = _read(path)
        started = time.perf_counter()
        ours_model = build_schema([(name, parse_document(sdl, name))])
        ours_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        result = compare_schema_counts(ours_model, sdl)
        result["ours_ms"] = round(ours_ms, 1)
        result["graphql_core_ms"] = round((time.perf_counter() - started) * 1000, 1)
        counts[name] = result
    report["schema_counts"] = counts

    # 3+4) GitLab operations against the GitLab schema
    gitlab_sdl = schema_dir / "gitlab.graphql"
    op_dir = corpus_dir / "operations" / "gitlab"
    if gitlab_sdl.is_file() and op_dir.is_dir():
        ours_schema = build_schema([("gitlab.graphql", parse_document(_read(gitlab_sdl), "gitlab.graphql"))])
        gql_schema = gql_build_schema(_read(gitlab_sdl))
        report["gitlab_operations"] = compare_operations(ours_schema, gql_schema,
                                                         sorted(op_dir.glob("*.graphql")))

    # 5) our own examples
    if examples_dir is None:
        examples_dir = Path(__file__).resolve().parent.parent / "examples"
    examples_dir = Path(examples_dir)
    if (examples_dir / "after" / "schema.graphql").is_file():
        ex = {}
        for side in ("before", "after"):
            schema_text = _read(examples_dir / side / "schema.graphql")
            ours_schema = build_schema([("schema.graphql", parse_document(schema_text))])
            files = sorted((examples_dir / side / "operations").glob("*.graphql"))
            try:
                gql_schema = gql_build_schema(schema_text)
            except Exception as exc:
                ex[side] = {"files": len(files), "graphql_core_build_error": str(exc)[:240],
                            "note": "graphql-core refuses to build the broken schema; our structural rules flag it instead"}
                continue
            ex[side] = compare_operations(ours_schema, gql_schema, files)
        report["examples"] = ex

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="/workspace/.tmp-day42/corpus/collected")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "work" / "crosscheck.json"))
    args = parser.parse_args()
    report = crosscheck(Path(args.corpus), Path(args.out))
    print("SDL parse:", report["sdl_parse"]["agree"], "/", report["sdl_parse"]["files"])
    for name, c in report.get("schema_counts", {}).items():
        print(f"  {name}: match={c['match']} ours={c['ours']} gql={c['graphql_core']}")
    ops = report.get("gitlab_operations")
    if ops:
        print(f"  gitlab ops: parse {ops['parse_agreement']}/{ops['files']} · validation "
              f"{ops['validation_agree']}/{ops['validation_compared']} agree ({ops['validation_disagree']} disagree)")
    for side, ex in report.get("examples", {}).items():
        if "validation_agree" in ex:
            print(f"  example {side}: validation {ex['validation_agree']}/{ex['validation_compared']} agree")
        else:
            print(f"  example {side}: graphql-core build refused — {ex.get('graphql_core_build_error','')[:120]}")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
