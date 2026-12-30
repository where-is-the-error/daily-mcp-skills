"""릴리스 전후 SBOM diff."""

from __future__ import annotations

import copy

import pytest

from helpers import CDX_BASE, HEX64, HEX64B, VULN_BASE, as_json
from sbom_guard.diff import diff_sboms
from sbom_guard.sbom import load_text


def _doc(d):
    return load_text("bom.json", as_json(d))


def test_unchanged():
    a, b = copy.deepcopy(CDX_BASE), copy.deepcopy(CDX_BASE)
    d = diff_sboms(_doc(a), _doc(b))
    assert d.verdict == "UNCHANGED"
    assert not d.added and not d.removed and not d.version_changed


def test_added_and_removed():
    a = copy.deepcopy(CDX_BASE)
    b = copy.deepcopy(CDX_BASE)
    newc = copy.deepcopy(b["components"][0])
    newc.update({"bom-ref": "pkg:npm/new@1.0.0", "name": "new", "purl": "pkg:npm/new@1.0.0"})
    b["components"].append(newc)
    d = diff_sboms(_doc(a), _doc(b))
    assert d.added == ["pkg:npm/new@1.0.0"]
    b2 = copy.deepcopy(CDX_BASE)
    b2["components"] = []
    d2 = diff_sboms(_doc(a), _doc(b2))
    assert d2.removed == ["pkg:npm/demo@1.0.0"] and d2.verdict == "DECREASED"


def test_version_change():
    a = copy.deepcopy(CDX_BASE)
    b = copy.deepcopy(CDX_BASE)
    b["components"][0]["version"] = "2.0.0"
    d = diff_sboms(_doc(a), _doc(b))
    assert d.version_changed == [{"key": "pkg:npm/demo@1.0.0", "from": "1.0.0", "to": "2.0.0"}]


def test_license_change_to_copyleft_increases_risk():
    a = copy.deepcopy(CDX_BASE)
    b = copy.deepcopy(CDX_BASE)
    b["components"][0]["licenses"] = [{"license": {"id": "GPL-3.0-only"}}]
    d = diff_sboms(_doc(a), _doc(b))
    assert d.license_changed and d.new_copyleft
    assert d.verdict == "INCREASED"


def test_hash_change_and_weak():
    a = copy.deepcopy(CDX_BASE)
    b = copy.deepcopy(CDX_BASE)
    b["components"][0]["hashes"] = [{"alg": "SHA-256", "content": HEX64B}]
    d = diff_sboms(_doc(a), _doc(b))
    assert d.hash_changed and d.verdict == "INCREASED"   # 해시가 바뀌면 내용이 바뀐 것
    c = copy.deepcopy(CDX_BASE)
    c["components"][0]["hashes"] = [{"alg": "SHA-1", "content": "e6b1000b94e835ffd37f4c6dcbdad43f4b48a02a"}]
    d2 = diff_sboms(_doc(a), _doc(c))
    assert d2.new_weak_hash and d2.verdict == "INCREASED"


def test_vuln_added_and_removed():
    a = copy.deepcopy(CDX_BASE)
    b = copy.deepcopy(CDX_BASE)
    b["vulnerabilities"] = [copy.deepcopy(VULN_BASE)]
    d = diff_sboms(_doc(a), _doc(b))
    assert d.vulns_added == ["CVE-2024-0001"] and d.verdict == "INCREASED"
    d2 = diff_sboms(_doc(b), _doc(a))
    assert d2.vulns_removed == ["CVE-2024-0001"] and d2.verdict == "DECREASED"


def test_edges_changed():
    a = copy.deepcopy(CDX_BASE)
    b = copy.deepcopy(CDX_BASE)
    b["dependencies"][1]["dependsOn"] = ["app"]
    d = diff_sboms(_doc(a), _doc(b))
    assert ("pkg:npm/demo@1.0.0", "app") in d.edges_added


def test_non_cyclonedx_raises():
    from helpers import SPDX_BASE
    s = load_text("s.json", as_json(SPDX_BASE))
    with pytest.raises(ValueError):
        diff_sboms(s, _doc(CDX_BASE))
