"""fix — 고칠 수 있는 것만 새 폴더에, 원본은 그대로."""

from __future__ import annotations

import hashlib
import json

import pytest

from helpers import EXAMPLES, HEX64
from sbom_guard.audit import audit_bundle, compare_audits
from sbom_guard.fix import fix_document, write_fixed
from sbom_guard.sbom import load_bundle_dir, load_text


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_write_fixed_before(tmp_path):
    before_dir = EXAMPLES / "before"
    originals = {str(p): _sha(p) for p in before_dir.rglob("*") if p.is_file()}
    bundle = load_bundle_dir(before_dir)
    before_audit = audit_bundle(bundle)
    out = tmp_path / "fixed"
    info = write_fixed(bundle, out)
    assert info["action_count"] == 17
    assert sorted(info["written"]) == ["cyclonedx/bom.json", "spdx/sbom.spdx.json"]
    # 원본 불변
    for k, h in originals.items():
        from pathlib import Path
        assert _sha(Path(k)) == h

    fixed = json.loads((out / "cyclonedx/bom.json").read_text(encoding="utf-8"))
    assert fixed["$schema"] == "http://cyclonedx.org/schema/bom-1.6.schema.json"
    by_name = {c["name"]: c for c in fixed["components"]}
    assert by_name["express"]["bom-ref"] == "pkg:NPM/express@4.17.1"
    assert by_name["express"]["purl"] == "pkg:npm/express@4.17.1"
    assert by_name["express"]["licenses"][0]["license"]["id"] == "MIT"
    assert by_name["lodash"]["licenses"][0]["expression"] == "GPL-2.0-or-later OR MIT"
    assert by_name["lodash"]["purl"] == "pkg:npm/lodash@4.17.20?a=1&b=2"
    assert by_name["lodash"]["hashes"][0]["alg"] == "SHA-256"
    assert by_name["lodash"]["hashes"][0]["content"] == HEX64
    assert by_name["legacy-utils"]["licenses"][0]["license"]["id"] == "GPL-3.0-only"
    dup = [c for c in fixed["components"] if c.get("name") == "left-pad"][1]
    assert dup["bom-ref"] == "dup"
    assert fixed["metadata"]["component"]["bom-ref"] == "mochi-notes@2.4.0"
    # 자기 참조·중복 간선 제거, 별칭 참조 해소
    deps = {d["ref"]: d.get("dependsOn") for d in fixed["dependencies"]}
    lodash_ref = "pkg:npm/lodash@4.17.20"
    assert lodash_ref not in deps[lodash_ref]
    assert deps[lodash_ref].count("pkg:npm/left-pad@1.3.0") == 1
    # 원래 lodash@4.17.21 별칭은 bom-ref 로
    root_entry = next(d for d in fixed["dependencies"] if d["ref"] == "mochi-notes@2.4.0"
                      and "pkg:NPM/express@4.17.1" in (d.get("dependsOn") or []))
    assert lodash_ref in root_entry["dependsOn"]
    assert "lodash@4.17.21" not in root_entry["dependsOn"]

    spdx_fixed = json.loads((out / "spdx/sbom.spdx.json").read_text(encoding="utf-8"))
    p0 = spdx_fixed["packages"][0]
    assert p0["licenseConcluded"] == "GPL-2.0-or-later"
    assert spdx_fixed["packages"][2]["licenseDeclared"] == "GPL-3.0-only"

    # 다시 채점 — 해결 17종, 새로 생긴 규칙 1종(dep-unreachable)
    after_audit = audit_bundle(load_bundle_dir(out))
    comp = compare_audits(before_audit, after_audit)
    assert comp["resolved_rule_count"] == 17
    assert comp["new_rules"] == ["dep-unreachable"]
    assert comp["new_findings"] == 8
    assert comp["counts_before"]["block"] == 31
    assert comp["counts_after"]["block"] == 28


def test_write_fixed_refuses_existing_dir(tmp_path):
    bundle = load_bundle_dir(EXAMPLES / "before")
    out = tmp_path / "exists"
    out.mkdir()
    with pytest.raises(FileExistsError):
        write_fixed(bundle, out)


def test_fix_after_has_nothing_to_do():
    bundle = load_bundle_dir(EXAMPLES / "after")
    for doc in bundle.all_docs():
        _, acts = fix_document(doc)
        assert acts == [], f"{doc.file}: {acts}"


def test_fix_unknown_documents_return_none():
    for text in ["{oops", "hello", "<?xml version='1.0'?><bom/>"]:
        doc = load_text("x", text)
        data, acts = fix_document(doc)
        assert data is None and acts == []


def test_fix_license_with_exception_becomes_expression(tmp_path):
    from helpers import CDX_BASE
    import copy
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["licenses"] = [{"license": {"id": "GPL-2.0-with-classpath-exception"}}]
    doc = load_text("c.json", json.dumps(d))
    data, acts = fix_document(doc)
    assert data["components"][0]["licenses"] == [
        {"expression": "GPL-2.0-only WITH Classpath-exception-2.0"}]
    assert [a.rule for a in acts] == ["lic-id-deprecated"]


def test_fix_is_idempotent_for_applied_things(tmp_path):
    bundle = load_bundle_dir(EXAMPLES / "before")
    out = tmp_path / "f1"
    write_fixed(bundle, out)
    fixed_bundle = load_bundle_dir(out)
    _, acts = fix_document(fixed_bundle.docs["cyclonedx/bom.json"])
    # 이미 고친 것들은 다시 고치지 않는다
    rules = {a.rule for a in acts}
    assert not (rules & {"doc-schema-mismatch", "comp-bomref-missing", "comp-purl-type-case",
                         "lic-id-case", "lic-expression-deprecated", "hash-alg-case",
                         "dep-self-loop", "dep-duplicate-edge", "dep-alias-ref"})
