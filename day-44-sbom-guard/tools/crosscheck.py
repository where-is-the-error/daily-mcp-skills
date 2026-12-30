#!/usr/bin/env python3
"""독립 도구 대조 — 공식 스키마(jsonschema) · cyclonedx-python-lib · packageurl-python ·
license-expression · spdx-tools 와 우리 판정을 견준다.

    PYTHONPATH=<의존성> python3 tools/crosscheck.py --corpus <corpus> --schemas <schemas> --out work/crosscheck.json

필요한 선택 의존성(측정용 — 런타임 아님):
  jsonschema · cyclonedx-python-lib · packageurl-python · license-expression · spdx-tools
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sbom_guard.lint import lint_doc  # noqa: E402
from sbom_guard.rule_defs import BLOCK  # noqa: E402
from sbom_guard.sbom import load_file, load_text  # noqa: E402
from sbom_guard.purl import parse_purl  # noqa: E402
from sbom_guard.spdx_data import LICENSE_IDS  # noqa: E402
from sbom_guard.spdx_expr import parse_expression  # noqa: E402
from sbom_guard.errors import PurlError  # noqa: E402


def _all_json(corpus: Path) -> list[Path]:
    out: list[Path] = []
    for sub in (corpus / "bom-examples", corpus / "snaps" / "core-java" / "src" / "test" / "resources",
                corpus / "snaps" / "spdx-examples"):
        if sub.is_dir():
            out.extend(sorted(sub.rglob("*.json")))
    return out


# ---------------------------------------------------------------- 공식 스키마

def _build_registry(schemas_dir: Path):
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT7
    resources = []
    base = "http://cyclonedx.org/schema/"
    for f in sorted(schemas_dir.glob("*.schema.json")):
        resources.append((base + f.name, Resource.from_contents(
            json.loads(f.read_text(encoding="utf-8")), default_specification=DRAFT7)))
    return Registry().with_resources(resources)


def crosscheck_schema(files: list[Path], schemas_dir: Path) -> dict:
    from jsonschema import Draft7Validator
    registry = _build_registry(schemas_dir)
    validators: dict[str, Draft7Validator] = {}
    out = {
        "files": 0, "evaluated": 0, "errors": 0,
        "official_valid": 0, "official_invalid": 0,
        "our_block_free": 0, "our_blocked": 0,
        "agree": 0, "false_block": [], "missed_invalid": [],
        "false_block_total": 0, "missed_invalid_total": 0,
        "lib_evaluated": 0, "lib_valid": 0, "lib_errors": 0,
        "lib_vs_official_agree": 0, "lib_vs_official_disagree": 0,
        "our_vs_lib_agree": 0, "our_vs_lib_disagree": 0,
        "error_samples": [],
        "labeled": {"valid_files": 0, "valid_official_valid": 0, "valid_we_block": 0,
                    "invalid_files": 0, "invalid_official_invalid": 0,
                    "invalid_we_block": 0, "invalid_we_block_rate": 0.0,
                    "invalid_we_miss": [], "valid_we_block_samples": []},
    }
    try:
        from cyclonedx.schema import SchemaVersion
        from cyclonedx.validation.json import JsonStrictValidator
        lib = {v: JsonStrictValidator(SchemaVersion.from_version(v)) for v in
               ("1.2", "1.3", "1.4", "1.5", "1.6", "1.7")}
    except Exception:  # pragma: no cover
        lib = None

    for p in files:
        try:
            raw = p.read_text(encoding="utf-8-sig", errors="replace")
            doc = load_text(p.name, raw)
        except Exception:
            continue
        if doc.format != "cyclonedx" or not isinstance(doc.data, dict):
            continue
        sv = str(doc.data.get("specVersion") or "")
        out["files"] += 1
        if sv not in (f"bom-{v}.schema.json" for v in ("1.2", "1.3", "1.4", "1.5", "1.6", "1.7")):
            pass
        try:
            if sv not in validators:
                if sv not in ("1.2", "1.3", "1.4", "1.5", "1.6", "1.7"):
                    raise ValueError(f"모르는 specVersion {sv}")
                schema = json.loads((schemas_dir / f"bom-{sv}.schema.json").read_text(encoding="utf-8"))
                validators[sv] = Draft7Validator(
                    schema, registry=registry, format_checker=Draft7Validator.FORMAT_CHECKER)
            official_valid = validators[sv].is_valid(doc.data)
        except Exception as exc:
            out["errors"] += 1
            if len(out["error_samples"]) < 15:
                out["error_samples"].append({"file": p.name, "spec": sv, "error": str(exc)[:120]})
            continue
        out["evaluated"] += 1
        findings = lint_doc(doc)
        blocks = [f for f in findings if f.severity == BLOCK]
        our_valid = len(blocks) == 0
        if official_valid:
            out["official_valid"] += 1
        else:
            out["official_invalid"] += 1
        if our_valid:
            out["our_block_free"] += 1
        else:
            out["our_blocked"] += 1
        if official_valid == our_valid:
            out["agree"] += 1
        elif official_valid and not our_valid:
            out["false_block_total"] += 1
            if len(out["false_block"]) < 25:
                out["false_block"].append({"file": p.name, "spec": sv,
                                           "rules": sorted({f.rule for f in blocks})})
        else:
            out["missed_invalid_total"] += 1
            if len(out["missed_invalid"]) < 25:
                out["missed_invalid"].append({"file": p.name, "spec": sv})
        # 이름표
        if p.name.startswith("valid-"):
            out["labeled"]["valid_files"] += 1
            out["labeled"]["valid_official_valid"] += 1 if official_valid else 0
            if not our_valid:
                out["labeled"]["valid_we_block"] += 1
                if len(out["labeled"]["valid_we_block_samples"]) < 15:
                    out["labeled"]["valid_we_block_samples"].append(
                        {"file": p.name, "rules": sorted({f.rule for f in blocks})})
        elif p.name.startswith("invalid-"):
            out["labeled"]["invalid_files"] += 1
            out["labeled"]["invalid_official_invalid"] += 1 if not official_valid else 0
            if not our_valid:
                out["labeled"]["invalid_we_block"] += 1
            elif len(out["labeled"]["invalid_we_miss"]) < 25:
                out["labeled"]["invalid_we_miss"].append(p.name)
        # cyclonedx-python-lib
        if lib and sv in lib:
            try:
                err = lib[sv].validate_str(raw)
                lib_valid = err is None
                out["lib_evaluated"] += 1
                out["lib_valid"] += 1 if lib_valid else 0
                if lib_valid == official_valid:
                    out["lib_vs_official_agree"] += 1
                else:
                    out["lib_vs_official_disagree"] += 1
                if lib_valid == our_valid:
                    out["our_vs_lib_agree"] += 1
                else:
                    out["our_vs_lib_disagree"] += 1
            except Exception:
                out["lib_errors"] += 1
    inv = out["labeled"]["invalid_files"]
    out["labeled"]["invalid_we_block_rate"] = round(
        100.0 * out["labeled"]["invalid_we_block"] / max(1, inv), 1)
    if out["evaluated"]:
        out["agreement_rate"] = round(100.0 * out["agree"] / out["evaluated"], 2)
    return out


# ---------------------------------------------------------------- purl

def crosscheck_purl(files: list[Path]) -> dict:
    from packageurl import PackageURL
    purls: list[tuple[str, str]] = []
    for p in files:
        try:
            doc = load_file(p)
        except Exception:
            continue
        d = doc.data or {}
        if doc.format == "cyclonedx":
            stack = list(d.get("components") or [])
            meta = d.get("metadata")
            if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
                stack.append(meta["component"])
            while stack:
                c = stack.pop()
                if not isinstance(c, dict):
                    continue
                stack.extend(c.get("components") or [])
                if isinstance(c.get("purl"), str) and c["purl"]:
                    purls.append((c["purl"], p.name))
        elif doc.format == "spdx":
            for pkg in d.get("packages") or []:
                if isinstance(pkg, dict):
                    for r in pkg.get("externalRefs") or []:
                        if isinstance(r, dict) and r.get("referenceType") == "purl":
                            loc = r.get("referenceLocator")
                            if isinstance(loc, str):
                                purls.append((loc, p.name))
    uniq = sorted(set(p for p, _ in purls))
    out = {"purls_total": len(purls), "unique": len(uniq), "both_ok": 0, "fields_match": 0,
           "field_mismatch": [], "ours_rejected_ref_ok": Counter(), "ours_ok_ref_rejected": [],
           "both_rejected": 0, "ours_rejected_samples": []}
    for s in uniq:
        try:
            ours = parse_purl(s)
            ours_err = None
        except PurlError as exc:
            ours = None
            ours_err = exc
        try:
            ref = PackageURL.from_string(s)
            ref_err = None
        except Exception as exc:
            ref = None
            ref_err = exc
        if ours is not None and ref is not None:
            out["both_ok"] += 1
            same = (ours.type == ref.type and (ours.namespace or None) == (ref.namespace or None)
                    and ours.name.casefold() == ref.name.casefold()
                    and (ours.version or None) == (ref.version or None)
                    and ours.qualifiers == dict(ref.qualifiers or {})
                    and (ours.subpath or None) == (ref.subpath or None))
            if same:
                out["fields_match"] += 1
            elif len(out["field_mismatch"]) < 20:
                out["field_mismatch"].append({"purl": s, "ours": ours.to_dict(),
                                              "ref": str(ref)})
        elif ours is not None and ref is None:
            if len(out["ours_ok_ref_rejected"]) < 20:
                out["ours_ok_ref_rejected"].append(s)
        elif ours is None and ref is not None:
            out["ours_rejected_ref_ok"][ours_err.kind] += 1
            if len(out["ours_rejected_samples"]) < 15:
                out["ours_rejected_samples"].append({"purl": s, "kind": ours_err.kind,
                                                     "error": ours_err.message})
        else:
            out["both_rejected"] += 1
    out["ours_rejected_ref_ok"] = dict(out["ours_rejected_ref_ok"])
    return out


# ---------------------------------------------------------------- 라이선스 식

def crosscheck_license(files: list[Path]) -> dict:
    import license_expression
    licensing = license_expression.get_spdx_licensing()
    exprs: set[str] = set()
    ids: set[str] = set()
    for p in files:
        try:
            doc = load_file(p)
        except Exception:
            continue
        d = doc.data or {}
        if doc.format == "cyclonedx":
            stack = list(d.get("components") or [])
            meta = d.get("metadata")
            if isinstance(meta, dict) and isinstance(meta.get("component"), dict):
                stack.append(meta["component"])
            while stack:
                c = stack.pop()
                if not isinstance(c, dict):
                    continue
                stack.extend(c.get("components") or [])
                for e in c.get("licenses") or []:
                    if not isinstance(e, dict):
                        continue
                    if isinstance(e.get("expression"), str) and e["expression"].strip():
                        exprs.add(e["expression"].strip())
                    lic = e.get("license")
                    if isinstance(lic, dict) and isinstance(lic.get("id"), str):
                        ids.add(lic["id"])
        elif doc.format == "spdx":
            for pkg in d.get("packages") or []:
                if not isinstance(pkg, dict):
                    continue
                for f in ("licenseConcluded", "licenseDeclared"):
                    v = pkg.get(f)
                    if isinstance(v, str) and v.strip() and v not in ("NONE", "NOASSERTION"):
                        exprs.add(v.strip())
    def ref_ok(s: str) -> bool:
        try:
            licensing.parse(s, validate=True)
            return True
        except Exception:
            return False

    def ref_ok_syntax(s: str) -> bool:
        try:
            licensing.parse(s, validate=False)
            return True
        except Exception:
            return False

    out = {"expressions": len(exprs), "expr_agree": 0, "expr_mismatch": [],
           "licenseref_expressions": 0, "licenseref_syntax_agree": 0,
           "ids_total": 0, "id_agree": 0, "id_mismatch": []}
    for s in sorted(exprs):
        ours = parse_expression(s).valid
        if "LicenseRef-" in s:
            # license-expression 의 validate=True 는 등록 안 된 LicenseRef 를 모르는 기호로 거부한다
            # (SPDX 는 허용) — 문법만 견준다.
            out["licenseref_expressions"] += 1
            if ours == ref_ok_syntax(s):
                out["licenseref_syntax_agree"] += 1
            elif len(out["expr_mismatch"]) < 20:
                out["expr_mismatch"].append({"expr": s, "ours": ours, "ref": "syntax",
                                             "ref_ok": ref_ok_syntax(s)})
            continue
        ref = ref_ok(s)
        if ours == ref:
            out["expr_agree"] += 1
        elif len(out["expr_mismatch"]) < 20:
            out["expr_mismatch"].append({"expr": s, "ours": ours, "ref": ref})
    for i in sorted(ids):
        out["ids_total"] += 1
        ours = i in LICENSE_IDS
        ref = ref_ok(i)
        if ours == ref:
            out["id_agree"] += 1
        elif len(out["id_mismatch"]) < 20:
            out["id_mismatch"].append({"id": i, "ours": ours, "ref": ref})
    return out


# ---------------------------------------------------------------- SPDX

def crosscheck_spdx(files: list[Path]) -> dict:
    from spdx_tools.spdx.parser.parse_anything import parse_file
    from spdx_tools.spdx.validation.document_validator import validate_full_spdx_document
    out = {"files": 0, "parsed": 0, "parse_errors": 0,
           "pkg_match": 0, "pkg_mismatch": [], "rel_match": 0, "rel_mismatch": [],
           "validator_valid": 0, "validator_invalid": 0,
           "our_block_free": 0, "our_blocked": 0, "agree": 0,
           "validator_errors_samples": []}
    for p in files:
        try:
            doc = load_file(p)
        except Exception:
            continue
        if doc.format != "spdx":
            continue
        out["files"] += 1
        try:
            sd = parse_file(str(p))
            out["parsed"] += 1
        except Exception as exc:
            out["parse_errors"] += 1
            continue
        d = doc.data or {}
        ours_pk = len(d.get("packages") or [])
        ours_rel = len(d.get("relationships") or [])
        if len(sd.packages) == ours_pk:
            out["pkg_match"] += 1
        elif len(out["pkg_mismatch"]) < 10:
            out["pkg_mismatch"].append({"file": p.name, "ours": ours_pk, "spdx_tools": len(sd.packages)})
        if len(sd.relationships) == ours_rel:
            out["rel_match"] += 1
        elif len(out["rel_mismatch"]) < 10:
            out["rel_mismatch"].append({"file": p.name, "ours": ours_rel,
                                        "spdx_tools": len(sd.relationships)})
        msgs = validate_full_spdx_document(sd)
        valid = len(msgs) == 0
        out["validator_valid"] += 1 if valid else 0
        out["validator_invalid"] += 0 if valid else 1
        if not valid and len(out["validator_errors_samples"]) < 10:
            out["validator_errors_samples"].append({"file": p.name,
                                                    "errors": [str(m)[:120] for m in msgs[:2]]})
        blocks = [f for f in lint_doc(doc) if f.severity == BLOCK]
        our_valid = len(blocks) == 0
        out["our_block_free"] += 1 if our_valid else 0
        out["our_blocked"] += 0 if our_valid else 1
        out["agree"] += 1 if our_valid == valid else 0
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--schemas", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    corpus = Path(args.corpus).expanduser().resolve()
    schemas = Path(args.schemas).expanduser().resolve()
    files = _all_json(corpus)
    report = {}
    print("== 공식 스키마 (jsonschema) × cyclonedx-python-lib ...")
    report["schema"] = crosscheck_schema(files, schemas)
    s = report["schema"]
    print("  ", {k: v for k, v in s.items() if not isinstance(v, (list, dict))})
    print("   labeled:", {k: v for k, v in s["labeled"].items() if not isinstance(v, list)})
    print("== purl × packageurl-python ...")
    report["purl"] = crosscheck_purl(files)
    pu = report["purl"]
    print("  ", {k: v for k, v in pu.items() if not isinstance(v, (list, dict))})
    print("   rejected:", pu["ours_rejected_ref_ok"])
    print("== 라이선스 식 × license-expression ...")
    report["license"] = crosscheck_license(files)
    li = report["license"]
    print("  ", {k: v for k, v in li.items() if not isinstance(v, (list, dict))})
    print("== SPDX × spdx-tools ...")
    report["spdx"] = crosscheck_spdx(files)
    print("  ", report["spdx"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
