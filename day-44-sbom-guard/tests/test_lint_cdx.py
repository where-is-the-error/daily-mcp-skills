"""CycloneDX 린트 동작 — 점수·판정·문맥 의존 규칙."""

from __future__ import annotations

import copy
import json

from helpers import CDX_BASE, HEX64, VULN_BASE, as_json, cdx, comp
from sbom_guard.audit import score_of, verdict_of, summarize


def _lint(text):
    from sbom_guard.lint import lint_doc
    from sbom_guard.sbom import load_text
    return lint_doc(load_text("t.json", text))


def test_clean_base_scores_100():
    fs = _lint(as_json(CDX_BASE))
    assert fs == []
    r = summarize(fs)
    assert r.score == 100 and r.verdict == "pass"


def test_score_and_verdict_math():
    assert score_of({"block": 0, "warn": 0, "note": 9, "hold": 0}) == 100
    assert score_of({"block": 0, "warn": 1, "note": 0, "hold": 0}) == 92
    assert score_of({"block": 1, "warn": 0, "note": 0, "hold": 0}) == 75
    assert score_of({"block": 9, "warn": 9, "note": 0, "hold": 0}) == 0
    assert verdict_of({"block": 0, "warn": 0, "note": 5, "hold": 0}) == "pass"
    assert verdict_of({"block": 0, "warn": 1, "note": 0, "hold": 0}) == "warn"
    assert verdict_of({"block": 1, "warn": 0, "note": 0, "hold": 0}) == "hold"
    assert verdict_of({"block": 0, "warn": 0, "note": 0, "hold": 1}) == "hold"


def test_xml_and_spdx3_are_hold():
    xml = "<?xml version='1.0'?><bom xmlns='http://cyclonedx.org/schema/bom/1.6'></bom>"
    fs = _lint(xml)
    assert [f.rule for f in fs] == ["doc-format-unknown"]
    assert fs[0].severity == "hold"
    spdx3 = json.dumps({"@context": "https://spdx.org/rdf/3.0.1/spdx-context.jsonld", "type": "SpdxDocument"})
    fs = _lint(spdx3)
    assert [f.rule for f in fs] == ["doc-spdx3-unsupported"] and fs[0].severity == "hold"
    # SPDX-3.0.1 이 spdxVersion 에 오면
    fs = _lint(json.dumps({"spdxVersion": "SPDX-3.0.1"}))
    assert [f.rule for f in fs] == ["doc-spdx3-unsupported"]


def test_invalid_json():
    fs = _lint("{not json")
    assert [f.rule for f in fs] == ["doc-json-invalid"]
    assert fs[0].severity == "block"


def test_license_choice_17_allows_mixed_and_multiple():
    d = copy.deepcopy(CDX_BASE)
    d["specVersion"] = "1.7"
    d["$schema"] = "http://cyclonedx.org/schema/bom-1.7.schema.json"
    d["components"][0]["licenses"] = [{"expression": "MIT"}, {"expression": "Apache-2.0"},
                                      {"license": {"id": "ISC"}}]
    rules = {f.rule for f in _lint(as_json(d))}
    assert "lic-expression-multiple" not in rules and "lic-expression-mixed" not in rules


def test_license_choice_16_rejects_mixed_and_multiple():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["licenses"] = [{"expression": "MIT"}, {"expression": "Apache-2.0"}]
    rules = {f.rule for f in _lint(as_json(d))}
    assert "lic-expression-multiple" in rules
    d["components"][0]["licenses"] = [{"expression": "MIT"}, {"license": {"id": "ISC"}}]
    rules = {f.rule for f in _lint(as_json(d))}
    assert "lic-expression-mixed" in rules


def test_or_choice_avoids_copyleft_warning():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["licenses"] = [{"expression": "GPL-3.0-only OR MIT"}]
    rules = {f.rule for f in _lint(as_json(d))}
    assert "lic-copyleft-strong" not in rules
    d["components"][0]["licenses"] = [{"expression": "GPL-3.0-only AND MIT"}]
    rules = {f.rule for f in _lint(as_json(d))}
    assert "lic-copyleft-strong" in rules


def test_or_all_copyleft_still_warns():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["licenses"] = [{"expression": "GPL-2.0-only OR GPL-3.0-only"}]
    assert "lic-copyleft-strong" in {f.rule for f in _lint(as_json(d))}


def test_url_credentials_rules():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["externalReferences"] = [
        {"type": "vcs", "url": "git+ssh://git@github.com/acme/demo.git"}]
    assert "comp-extref-url-credentials" not in {f.rule for f in _lint(as_json(d))}
    d["components"][0]["externalReferences"] = [
        {"type": "vcs", "url": "https://x-access-token@github.com/acme/demo.git"}]
    assert "comp-extref-url-credentials" in {f.rule for f in _lint(as_json(d))}
    d["components"][0]["externalReferences"] = [
        {"type": "website", "url": "https://user:hunter2@example.com"}]
    assert "comp-extref-url-credentials" in {f.rule for f in _lint(as_json(d))}


def test_metadata_component_skips_hash_missing():
    d = copy.deepcopy(CDX_BASE)
    rules = {f.rule for f in _lint(as_json(d))}
    assert "hash-missing" not in rules          # metadata.component 는 해시를 요구하지 않는다
    d["metadata"]["component"].pop("purl")
    rules = {f.rule for f in _lint(as_json(d))}
    assert "comp-no-identifier" in rules


def test_nested_components_are_linted():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["components"] = [comp(**{"bom-ref": "nested", "name": "nested",
                                               "purl": "pkg:npm/nested@1.0.0",
                                               "licenses": [{"license": {"id": "Foobar"}}]})]
    fs = _lint(as_json(d))
    assert any(f.rule == "lic-id-unknown" and "components[0].components[0]" in f.path for f in fs)


def test_bomref_duplicate_across_component_and_service():
    d = copy.deepcopy(CDX_BASE)
    d["services"] = [{"bom-ref": "pkg:npm/demo@1.0.0", "name": "svc",
                      "endpoints": ["https://s.example"],
                      "data": [{"flow": "inbound", "classification": "public"}]}]
    rules = {f.rule for f in _lint(as_json(d))}
    assert "comp-bomref-duplicate" in rules


def test_metadata_licenses_are_checked():
    d = copy.deepcopy(CDX_BASE)
    d["metadata"]["licenses"] = [{"license": {"id": "Apache-2"}}]
    fs = _lint(as_json(d))
    assert any(f.rule == "lic-id-unknown" and f.path.startswith("metadata.licenses") for f in fs)


def test_extref_type_depends_on_spec_version():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["externalReferences"] = [{"type": "citation", "url": "https://example.com/c"}]
    assert "comp-extref-type-unknown" in {f.rule for f in _lint(as_json(d))}   # 1.6 에는 없다
    d["specVersion"] = "1.7"
    d["$schema"] = "http://cyclonedx.org/schema/bom-1.7.schema.json"
    assert "comp-extref-type-unknown" not in {f.rule for f in _lint(as_json(d))}


def test_findings_sorted_block_first():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["licenses"] = [{"license": {"id": "Foobar"}}]      # block
    d["components"][0]["supplier"] = None                                  # note
    d["components"][0].pop("authors", None)                                # note
    fs = _lint(as_json(d))
    sevs = [f.severity for f in fs]
    order = {"block": 0, "hold": 1, "warn": 2, "note": 3}
    assert sevs == sorted(sevs, key=lambda s: order[s])


def test_bomref_empty_and_whitespace_different():
    d = copy.deepcopy(CDX_BASE)
    d["components"][0]["bom-ref"] = ""
    fs = _lint(as_json(d))
    assert any(f.rule == "comp-bomref-empty" for f in fs)
    d["components"][0]["bom-ref"] = " x "
    fs = _lint(as_json(d))
    assert any(f.rule == "comp-bomref-whitespace" for f in fs)


def test_dep_deep_chain_threshold():
    d = copy.deepcopy(CDX_BASE)
    prev = "pkg:npm/demo@1.0.0"
    for i in range(1, 12):
        ref = f"c{i}"
        d["components"].append(comp(**{"bom-ref": ref}, name=ref, purl=f"pkg:npm/{ref}@1.0.0"))
        d["dependencies"].append({"ref": prev, "dependsOn": [ref]})
        prev = ref
    # app → demo → c1 … c11 = 12단 (초과 아님)
    d["dependencies"].append({"ref": prev, "dependsOn": []})
    assert "dep-deep-chain" not in {f.rule for f in _lint(as_json(d))}
    d["components"].append(comp(**{"bom-ref": "c12"}, name="c12", purl="pkg:npm/c12@1.0.0"))
    d["dependencies"].append({"ref": prev, "dependsOn": ["c12"]})
    d["dependencies"].append({"ref": "c12", "dependsOn": []})
    assert "dep-deep-chain" in {f.rule for f in _lint(as_json(d))}


def test_vex_vectors():
    d = copy.deepcopy(CDX_BASE)
    v = copy.deepcopy(VULN_BASE)
    v["ratings"] = [{"method": "CVSSv4", "vector": "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H"}]
    d["vulnerabilities"] = [v]
    assert "vex-rating-vector-invalid" not in {f.rule for f in _lint(as_json(d))}
    v["ratings"] = [{"method": "CVSSv2", "vector": "AV:N/AC:L/Au:N/C:P/I:P/A:P"}]
    assert "vex-rating-vector-invalid" not in {f.rule for f in _lint(as_json(d))}
    v["ratings"] = [{"method": "CVSSv4", "vector": "CVSS:3.1/AV:N/AC:L"}]
    assert "vex-rating-vector-invalid" in {f.rule for f in _lint(as_json(d))}
