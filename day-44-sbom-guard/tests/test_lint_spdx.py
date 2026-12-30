"""SPDX 2.2/2.3 린트 동작."""

from __future__ import annotations

import copy

from helpers import HEX64, SPDX_BASE, as_json, pkg, spdx


def _lint(d_or_text):
    from sbom_guard.lint import lint_doc
    from sbom_guard.sbom import load_text
    text = d_or_text if isinstance(d_or_text, str) else as_json(d_or_text)
    return lint_doc(load_text("t.json", text))


def test_clean_base_has_no_findings():
    assert _lint(SPDX_BASE) == []


def test_spdx_22_accepted():
    d = spdx(spdxVersion="SPDX-2.2")
    assert _lint(d) == []


def test_document_describes_legacy_array():
    d = spdx(relationships=[])
    assert "spdx-describes-missing" in {f.rule for f in _lint(d)}
    d["documentDescribes"] = ["SPDXRef-Package-demo"]
    assert "spdx-describes-missing" not in {f.rule for f in _lint(d)}


def test_relationship_to_none_allowed():
    d = spdx()
    d["relationships"].append({"spdxElementId": "SPDXRef-Package-demo",
                               "relationshipType": "DEPENDS_ON", "relatedSpdxElement": "NONE"})
    assert _lint(d) == []


def test_deprecated_license_rewrite_targets():
    d = spdx()
    d["packages"][0]["licenseDeclared"] = "GPL-2.0+ OR MIT"
    fs = _lint(d)
    assert [f.rule for f in fs] == ["spdx-license-deprecated"]
    from sbom_guard.rule_defs import RULES
    assert RULES["spdx-license-deprecated"].fixable


def test_checksum_lengths_and_hex():
    d = spdx()
    d["packages"][0]["checksums"] = [{"algorithm": "SHA256", "checksumValue": "abcd"}]
    assert "spdx-checksum-invalid" in {f.rule for f in _lint(d)}
    d["packages"][0]["checksums"] = [{"algorithm": "SHA256", "checksumValue": "z" * 64}]
    assert "spdx-checksum-invalid" in {f.rule for f in _lint(d)}
    d["packages"][0]["checksums"] = [{"algorithm": "SHA256", "checksumValue": HEX64}]
    assert _lint(d) == []


def test_external_ref_purl_must_parse():
    d = spdx()
    d["packages"][0]["externalRefs"] = [{"referenceCategory": "PACKAGE-MANAGER",
                                         "referenceType": "purl",
                                         "referenceLocator": "pkg:npm/demo@1.0.0?b=1&a=2"}]
    assert _lint(d) == []
    d["packages"][0]["externalRefs"][0]["referenceLocator"] = "npm:demo@1.0.0"
    assert "spdx-externalref-purl-invalid" in {f.rule for f in _lint(d)}


def test_id_format_checks():
    d = spdx()
    d["packages"][0]["SPDXID"] = "Package-demo"
    assert "spdx-id-format" in {f.rule for f in _lint(d)}
    d = spdx()
    d["packages"][0]["SPDXID"] = ""
    rules = {f.rule for f in _lint(d)}
    assert "spdx-id-missing" in rules


def test_unknown_license_in_declared_is_block():
    d = spdx()
    d["packages"][0]["licenseDeclared"] = "MIT OR NotARealLicense-9.9"
    fs = _lint(d)
    assert any(f.rule == "spdx-license-invalid" and f.severity == "block" for f in fs)


def test_duplicate_ids_across_packages_and_files():
    d = spdx()
    d["files"] = [{"SPDXID": "SPDXRef-Package-demo", "fileName": "./demo.js"}]
    assert "spdx-id-duplicate" in {f.rule for f in _lint(d)}


def test_multiple_describes_note():
    d = spdx()
    d["packages"].append(pkg(SPDXID="SPDXRef-Package-other", name="other"))
    d["relationships"].append({"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                               "relatedSpdxElement": "SPDXRef-Package-other"})
    fs = _lint(d)
    assert [f.rule for f in fs] == ["spdx-describes-multiple"]
    assert fs[0].severity == "note"


def test_duplicate_json_key_in_spdx_detected():
    text = '{"spdxVersion": "SPDX-2.3", "spdxVersion": "SPDX-2.3"}'
    assert "doc-duplicate-key" in {f.rule for f in _lint(text)}
