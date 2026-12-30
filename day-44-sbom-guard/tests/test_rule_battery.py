"""규칙 141종 배터리 — 규칙마다 정확히 한 번씩 걸리는 최소 문서를 만든다."""

from __future__ import annotations

import copy
import json

import pytest

from helpers import (CDX_BASE, HEX40, HEX64, SPDX_BASE, VULN_BASE, as_json, cdx, comp, pkg,
                     spdx)
from sbom_guard.lint import lint_doc
from sbom_guard.rule_defs import RULES
from sbom_guard.sbom import load_text


def _cdx(fn):
    def build():
        d = copy.deepcopy(CDX_BASE)
        fn(d)
        return as_json(d)
    return build


def _spdx(fn):
    def build():
        d = copy.deepcopy(SPDX_BASE)
        fn(d)
        return as_json(d)
    return build


def _comp(**kw):
    def fn(d):
        c = comp()
        for k, v in kw.items():
            if v is _DEL:
                c.pop(k, None)
            else:
                c[k] = v
        d["components"][0] = c
    return fn


_DEL = object()


def _no_ident(d):
    c = comp(**{"bom-ref": "x"}, name="x")
    c.pop("purl")
    d["components"][0] = c


def _dupe_bomref(d):
    d["components"].append(comp(**{"bom-ref": "pkg:npm/demo@1.0.0"}, name="other",
                                purl="pkg:npm/other@1.0.0"))


def _deep_chain(d):
    prev = "pkg:npm/demo@1.0.0"
    for i in range(1, 14):
        ref = f"c{i}"
        d["components"].append(comp(**{"bom-ref": ref}, name=ref, version="1.0.0",
                                    purl=f"pkg:npm/{ref}@1.0.0"))
        d["dependencies"].append({"ref": prev, "dependsOn": [ref]})
        prev = ref
    d["dependencies"].append({"ref": prev, "dependsOn": []})


def _vuln_with(fn):
    def fn_(d):
        v = copy.deepcopy(VULN_BASE)
        fn(v)
        d["vulnerabilities"] = [v]
    return fn_


def _vulns_two(second_fn):
    def fn_(d):
        v1 = copy.deepcopy(VULN_BASE)
        v2 = copy.deepcopy(VULN_BASE)
        second_fn(v2)
        d["vulnerabilities"] = [v1, v2]
    return fn_


def _spdx_pkg(**kw):
    def fn(d):
        p = pkg()
        for k, v in kw.items():
            if v is _DEL:
                p.pop(k, None)
            else:
                p[k] = v
        d["packages"] = [p]
    return fn


CASES = {
    # ------------------------------------------------------------------ doc
    "doc-json-invalid": lambda: "{not json",
    "doc-format-unknown": lambda: "<?xml version='1.0'?><bom xmlns='http://cyclonedx.org/schema/bom/1.6'></bom>",
    "doc-spdx3-unsupported": lambda: json.dumps(
        {"@context": ["https://spdx.org/rdf/3.0.1/spdx-context.jsonld"], "type": "SpdxDocument"}),
    "doc-bomformat-missing": _cdx(lambda d: d.update(bomFormat="SPDX")),
    "doc-specversion-missing": _cdx(lambda d: d.pop("specVersion")),
    "doc-specversion-unknown": _cdx(lambda d: d.update(specVersion="9.9")),
    "doc-serialnumber-missing": _cdx(lambda d: d.pop("serialNumber")),
    "doc-serialnumber-invalid": _cdx(lambda d: d.update(serialNumber="urn:uuid:xyz")),
    "doc-serialnumber-not-v4": _cdx(
        lambda d: d.update(serialNumber="urn:uuid:3e671687-395b-11f5-a30f-a58921a69b79")),
    "doc-version-missing": _cdx(lambda d: d.pop("version")),
    "doc-version-invalid": _cdx(lambda d: d.update(version=0)),
    "doc-schema-missing": _cdx(lambda d: d.pop("$schema")),
    "doc-schema-mismatch": _cdx(
        lambda d: d.update({"$schema": "http://cyclonedx.org/schema/bom-1.5.schema.json"})),
    "doc-top-field-unknown": _cdx(lambda d: d.update(foo=1)),
    "doc-top-field-version": _cdx(lambda d: d.update(citations=[])),
    "doc-empty": _cdx(lambda d: d.update(components=[], dependencies=[], compositions=[])),
    "doc-duplicate-key": lambda: '{"bomFormat": "CycloneDX", "bomFormat": "CycloneDX", "specVersion": "1.6"}',

    # ------------------------------------------------------------------ meta
    "meta-missing": _cdx(lambda d: d.pop("metadata")),
    "meta-timestamp-missing": _cdx(lambda d: d["metadata"].pop("timestamp")),
    "meta-timestamp-invalid": _cdx(lambda d: d["metadata"].update(timestamp="yesterday")),
    "meta-timestamp-not-utc": _cdx(
        lambda d: d["metadata"].update(timestamp="2026-12-30T00:00:00+09:00")),
    "meta-tools-missing": _cdx(lambda d: d["metadata"].pop("tools")),
    "meta-tools-empty": _cdx(lambda d: d["metadata"].update(tools=[])),
    "meta-tool-name-missing": _cdx(lambda d: d["metadata"].update(tools=[{"version": "1"}])),
    "meta-tool-version-missing": _cdx(lambda d: d["metadata"].update(tools=[{"name": "t"}])),
    "meta-component-missing": _cdx(lambda d: d["metadata"].pop("component")),
    "meta-component-bomref-missing": _cdx(lambda d: d["metadata"]["component"].pop("bom-ref")),
    "meta-supplier-missing": _cdx(lambda d: d["metadata"].pop("supplier")),
    "meta-lifecycle-unknown": _cdx(
        lambda d: d["metadata"].update(lifecycles=[{"phase": "deploy"}])),

    # ------------------------------------------------------------------ comp
    "comp-type-missing": _cdx(_comp(type=_DEL)),
    "comp-type-unknown": _cdx(_comp(type="libary")),
    "comp-name-missing": _cdx(_comp(name=_DEL)),
    "comp-version-missing": _cdx(_comp(version=_DEL)),
    "comp-bomref-missing": _cdx(_comp(**{"bom-ref": _DEL})),
    "comp-bomref-duplicate": _cdx(_dupe_bomref),
    "comp-bomref-whitespace": _cdx(_comp(**{"bom-ref": " pkg:npm/demo@1.0.0 "})),
    "comp-bomref-empty": _cdx(_comp(**{"bom-ref": ""})),
    "comp-purl-invalid": _cdx(_comp(purl="http://example.com/demo")),
    "comp-purl-type-case": _cdx(_comp(purl="pkg:NPM/demo@1.0.0")),
    "comp-purl-version-mismatch": _cdx(_comp(purl="pkg:npm/demo@2.0.0")),
    "comp-purl-name-mismatch": _cdx(_comp(purl="pkg:npm/other@1.0.0")),
    "comp-purl-qualifier-order": _cdx(_comp(purl="pkg:npm/demo@1.0.0?b=2&a=1")),
    "comp-purl-subpath-traversal": _cdx(_comp(purl="pkg:npm/demo@1.0.0#../x")),
    "comp-purl-percent-invalid": _cdx(_comp(purl="pkg:npm/demo%ZZ@1.0.0")),
    "comp-cpe-invalid": _cdx(_comp(cpe="cpe:/a:acme:demo:1.0.0")),
    "comp-no-identifier": _cdx(_no_ident),
    "comp-scope-unknown": _cdx(_comp(scope="runtime")),
    "comp-extref-type-unknown": _cdx(
        _comp(externalReferences=[{"type": "weird", "url": "https://example.com"}])),
    "comp-extref-url-invalid": _cdx(
        _comp(externalReferences=[{"type": "website", "url": "/relative"}])),
    "comp-extref-url-credentials": _cdx(
        _comp(externalReferences=[{"type": "website", "url": "https://user:pw@example.com"}])),
    "comp-extref-duplicate": _cdx(_comp(externalReferences=[
        {"type": "website", "url": "https://example.com"},
        {"type": "website", "url": "https://example.com"}])),
    "comp-duplicate": _cdx(lambda d: d["components"].append(
        comp(**{"bom-ref": "demo2"}, name="demo", purl="pkg:npm/demo@1.0.0"))),
    "comp-property-dup": _cdx(_comp(properties=[
        {"name": "tier", "value": "a"}, {"name": "tier", "value": "b"}])),
    "comp-swid-invalid": _cdx(_comp(swid={})),
    "comp-property-invalid": _cdx(_comp(properties=[{"value": "x"}])),
    "comp-pedigree-type-unknown": _cdx(_comp(pedigree={"patches": [{"type": "foo"}]})),

    # ------------------------------------------------------------------ dep
    "dep-ref-missing": _cdx(lambda d: d["dependencies"].append({"dependsOn": []})),
    "dep-ref-unknown": _cdx(lambda d: d["dependencies"].append({"ref": "nope", "dependsOn": []})),
    "dep-alias-ref": _cdx(lambda d: d["dependencies"].append({"ref": "demo@1.0.0", "dependsOn": []})),
    "dep-dangling": _cdx(lambda d: d["dependencies"][1].update(dependsOn=["missing"])),
    "dep-self-loop": _cdx(
        lambda d: d["dependencies"][1].update(dependsOn=["pkg:npm/demo@1.0.0"])),
    "dep-cycle": _cdx(lambda d: d["dependencies"][1].update(dependsOn=["app"])),
    "dep-duplicate-edge": _cdx(
        lambda d: d["dependencies"][0].update(dependsOn=["pkg:npm/demo@1.0.0", "pkg:npm/demo@1.0.0"])),
    "dep-duplicate-entry": _cdx(lambda d: d["dependencies"].append(
        {"ref": "pkg:npm/demo@1.0.0", "dependsOn": []})),
    "dep-unlisted-component": _cdx(lambda d: d["components"].append(
        comp(**{"bom-ref": "solo"}, name="solo", purl="pkg:npm/solo@1.0.0"))),
    "dep-unreachable": _cdx(lambda d: (
        d["components"].append(comp(**{"bom-ref": "island"}, name="island", purl="pkg:npm/island@1.0.0")),
        d["dependencies"].append({"ref": "island", "dependsOn": []}))),
    "dep-no-root": _cdx(lambda d: d["dependencies"].pop(0)),
    "dep-graph-empty": _cdx(lambda d: d.pop("dependencies")),
    "dep-provides-unknown": _cdx(lambda d: d["dependencies"][0].update(provides=["ghost"])),
    "dep-deep-chain": _cdx(_deep_chain),

    # ------------------------------------------------------------------ lic
    "lic-missing": _cdx(_comp(licenses=_DEL)),
    "lic-entry-invalid": _cdx(_comp(licenses=[{"foo": 1}])),
    "lic-expression-multiple": _cdx(_comp(licenses=[{"expression": "MIT"}, {"expression": "Apache-2.0"}])),
    "lic-expression-mixed": _cdx(_comp(licenses=[{"expression": "MIT"}, {"license": {"id": "MIT"}}])),
    "lic-expression-invalid": _cdx(_comp(licenses=[{"expression": "MIT OR"}])),
    "lic-expression-unknown-id": _cdx(_comp(licenses=[{"expression": "MIT OR FooBar-1.0"}])),
    "lic-expression-deprecated": _cdx(_comp(licenses=[{"expression": "GPL-2.0+ OR MIT"}])),
    "lic-expression-exception-unknown": _cdx(
        _comp(licenses=[{"expression": "GPL-2.0-only WITH Bogus-exception"}])),
    "lic-expression-mixed-ops": _cdx(
        _comp(licenses=[{"expression": "MIT OR Apache-2.0 AND GPL-3.0-only"}])),
    "lic-id-unknown": _cdx(_comp(licenses=[{"license": {"id": "Foobar"}}])),
    "lic-id-case": _cdx(_comp(licenses=[{"license": {"id": "mit"}}])),
    "lic-id-deprecated": _cdx(_comp(licenses=[{"license": {"id": "GPL-2.0"}}])),
    "lic-id-plus": _cdx(_comp(licenses=[{"license": {"id": "MIT+"}}])),
    "lic-both-id-and-name": _cdx(_comp(licenses=[{"license": {"id": "MIT", "name": "MIT License"}}])),
    "lic-neither-id-nor-name": _cdx(_comp(licenses=[{"license": {"url": "https://x"}}])),
    "lic-name-only": _cdx(_comp(licenses=[{"license": {"name": "Custom License"}}])),
    "lic-name-too-long": _cdx(_comp(licenses=[{"license": {"name": "x" * 300}}])),
    "lic-noassertion": _cdx(_comp(licenses=[{"expression": "NOASSERTION"}])),
    "lic-multiple-choices": _cdx(_comp(licenses=[
        {"license": {"id": "MIT"}}, {"license": {"id": "Apache-2.0"}}])),
    "lic-copyleft-strong": _cdx(_comp(licenses=[{"license": {"id": "GPL-3.0-only"}}])),
    "lic-copyleft-network": _cdx(_comp(licenses=[{"license": {"id": "AGPL-3.0-only"}}])),
    "lic-text-encoding": _cdx(_comp(licenses=[{"license": {
        "id": "MIT", "text": {"content": "abc", "encoding": "base85"}}}])),

    # ------------------------------------------------------------------ hash
    "hash-alg-unknown": _cdx(_comp(hashes=[{"alg": "SHA-999", "content": HEX64}])),
    "hash-alg-case": _cdx(_comp(hashes=[{"alg": "sha256", "content": HEX64}])),
    "hash-alg-weak": _cdx(_comp(hashes=[{"alg": "SHA-1", "content": HEX40}])),
    "hash-alg-not-in-spec": _cdx(_comp(hashes=[{"alg": "Streebog-256", "content": HEX64}])),
    "hash-content-missing": _cdx(_comp(hashes=[{"alg": "SHA-256"}])),
    "hash-content-nonhex": _cdx(_comp(hashes=[{"alg": "SHA-256", "content": "zz" * 32}])),
    "hash-content-length": _cdx(_comp(hashes=[{"alg": "SHA-256", "content": "abcd"}])),
    "hash-content-case": _cdx(_comp(hashes=[{"alg": "SHA-256", "content": HEX64.upper()}])),
    "hash-duplicate-alg": _cdx(_comp(hashes=[
        {"alg": "SHA-256", "content": HEX64}, {"alg": "SHA-256", "content": HEX64}])),
    "hash-missing": _cdx(_comp(hashes=[])),

    # ------------------------------------------------------------------ vex
    "vex-id-missing": _cdx(_vuln_with(lambda v: v.pop("id"))),
    "vex-duplicate-id": _cdx(_vulns_two(lambda v: None)),
    "vex-affects-missing": _cdx(_vuln_with(lambda v: v.pop("affects"))),
    "vex-affects-ref-unknown": _cdx(_vuln_with(lambda v: v.update(affects=[{"ref": "nope"}]))),
    "vex-analysis-missing": _cdx(_vuln_with(lambda v: v.pop("analysis"))),
    "vex-analysis-state-unknown": _cdx(
        _vuln_with(lambda v: v.update(analysis={"state": "wat"}))),
    "vex-justification-unknown": _cdx(
        _vuln_with(lambda v: v.update(analysis={"state": "not_affected", "justification": "because"}))),
    "vex-justification-missing": _cdx(
        _vuln_with(lambda v: v.update(analysis={"state": "not_affected"}))),
    "vex-rating-method-unknown": _cdx(
        _vuln_with(lambda v: v.update(ratings=[{"method": "BOGUS", "score": 1.0}]))),
    "vex-rating-vector-invalid": _cdx(_vuln_with(
        lambda v: v.update(ratings=[{"method": "CVSSv31", "vector": "AV:N/AC:L"}]))),
    "vex-source-missing": _cdx(_vuln_with(lambda v: v.pop("source"))),

    # ------------------------------------------------------------------ complete
    "complete-empty-components": _cdx(lambda d: d.update(components=[], dependencies=[], compositions=[])),
    "complete-no-compositions": _cdx(lambda d: d.pop("compositions")),
    "complete-aggregate-unknown": _cdx(lambda d: d.update(compositions=[{"aggregate": "weird"}])),
    "complete-aggregate-incomplete": _cdx(
        lambda d: d.update(compositions=[{"aggregate": "incomplete"}])),
    "complete-supplier-missing": _cdx(_comp(supplier=_DEL)),
    "complete-author-missing": _cdx(_comp(authors=_DEL)),
    "complete-service-no-endpoints": _cdx(
        lambda d: d.update(services=[{"bom-ref": "svc", "name": "svc"}])),
    "svc-data-flow-unknown": _cdx(lambda d: d.update(services=[
        {"bom-ref": "svc", "name": "svc", "endpoints": ["https://svc.example"],
         "data": [{"flow": "bar", "classification": "foo"}]}])),

    # ------------------------------------------------------------------ spdx
    "spdx-version-unknown": _spdx(lambda d: d.update(spdxVersion="SPDX-2.1")),
    "spdx-id-missing": _spdx(lambda d: d.pop("SPDXID")),
    "spdx-id-format": _spdx(lambda d: d.update(SPDXID="Document")),
    "spdx-datalicense-invalid": _spdx(lambda d: d.update(dataLicense="MIT")),
    "spdx-namespace-invalid": _spdx(lambda d: d.update(documentNamespace="http://example.com/x#y")),
    "spdx-name-missing": _spdx(lambda d: d.pop("name")),
    "spdx-creation-info-missing": _spdx(lambda d: d.pop("creationInfo")),
    "spdx-created-invalid": _spdx(lambda d: d["creationInfo"].update(created="2026-12-30 00:00:00")),
    "spdx-creator-format": _spdx(lambda d: d["creationInfo"].update(creators=["Mochi Works"])),
    "spdx-id-duplicate": _spdx(lambda d: d["packages"].append(pkg(name="other"))),
    "spdx-package-name-missing": _spdx(_spdx_pkg(name=_DEL)),
    "spdx-package-download-missing": _spdx(_spdx_pkg(downloadLocation=_DEL)),
    "spdx-license-concluded-missing": _spdx(_spdx_pkg(licenseConcluded=_DEL)),
    "spdx-license-declared-missing": _spdx(_spdx_pkg(licenseDeclared=_DEL)),
    "spdx-license-invalid": _spdx(_spdx_pkg(licenseConcluded="MIT/Apache-2.0")),
    "spdx-license-deprecated": _spdx(_spdx_pkg(licenseConcluded="GPL-2.0+")),
    "spdx-license-noassertion": _spdx(_spdx_pkg(licenseConcluded="NOASSERTION")),
    "spdx-relationship-type-unknown": _spdx(
        lambda d: d["relationships"][0].update(relationshipType="BOGUS")),
    "spdx-relationship-ref-unknown": _spdx(
        lambda d: d["relationships"][0].update(relatedSpdxElement="SPDXRef-Ghost")),
    "spdx-describes-missing": _spdx(lambda d: d.update(relationships=[])),
    "spdx-describes-multiple": _spdx(lambda d: (
        d["packages"].append(pkg(SPDXID="SPDXRef-Package-other", name="other")),
        d["relationships"].append({"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                                   "relatedSpdxElement": "SPDXRef-Package-other"}))),
    "spdx-relationship-duplicate": _spdx(lambda d: d["relationships"].append(
        {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
         "relatedSpdxElement": "SPDXRef-Package-demo"})),
    "spdx-checksum-invalid": _spdx(_spdx_pkg(checksums=[{"algorithm": "SHA999", "checksumValue": "zz"}])),
    "spdx-checksum-weak": _spdx(_spdx_pkg(checksums=[{"algorithm": "MD5", "checksumValue": "d41d8cd98f00b204e9800998ecf8427e"}])),
    "spdx-externalref-purl-invalid": _spdx(_spdx_pkg(externalRefs=[
        {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
         "referenceLocator": "pkg:npm/express 1.0.0"}])),
}


def test_every_rule_has_a_case():
    missing = sorted(set(RULES) - set(CASES))
    extra = sorted(set(CASES) - set(RULES))
    assert not missing, f"케이스 없는 규칙: {missing}"
    assert not extra, f"없는 규칙 케이스: {extra}"


@pytest.mark.parametrize("rule_id", sorted(RULES))
def test_rule_triggers(rule_id):
    text = CASES[rule_id]()
    doc = load_text("case.json", text)
    findings = lint_doc(doc)
    rules = {f.rule for f in findings}
    assert rule_id in rules, f"{rule_id} 가 안 걸림 — 걸린 것: {sorted(rules)}"


def test_base_documents_are_clean():
    for text in (as_json(CDX_BASE), as_json(SPDX_BASE)):
        doc = load_text("base.json", text)
        assert lint_doc(doc) == [], f"기본 문서에 걸린 것: {[f.rule for f in lint_doc(doc)]}"
