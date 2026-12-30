"""테스트 도우미 — 규칙 배터리가 쓰는 최소 유효 문서와 변형 함수."""

from __future__ import annotations

import copy
import json
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
HEX64 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
HEX64B = "2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae"
HEX40 = "e6b1000b94e835ffd37f4c6dcbdad43f4b48a02a"

CDX_BASE: dict = {
    "$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
    "bomFormat": "CycloneDX",
    "specVersion": "1.6",
    "serialNumber": "urn:uuid:3e671687-395b-41f5-a30f-a58921a69b79",
    "version": 1,
    "metadata": {
        "timestamp": "2026-12-30T00:00:00Z",
        "lifecycles": [{"phase": "build"}],
        "tools": [{"vendor": "Acme", "name": "demo-sbom", "version": "1.0.0"}],
        "supplier": {"name": "Acme"},
        "component": {
            "type": "application",
            "bom-ref": "app",
            "name": "app",
            "version": "1.0.0",
            "purl": "pkg:generic/app@1.0.0",
            "supplier": {"name": "Acme"},
            "authors": [{"name": "Acme Engineering"}],
        },
    },
    "components": [
        {
            "type": "library",
            "bom-ref": "pkg:npm/demo@1.0.0",
            "name": "demo",
            "version": "1.0.0",
            "purl": "pkg:npm/demo@1.0.0",
            "licenses": [{"license": {"id": "MIT"}}],
            "hashes": [{"alg": "SHA-256", "content": HEX64}],
            "supplier": {"name": "Acme"},
            "authors": [{"name": "Acme Engineering"}],
        }
    ],
    "dependencies": [
        {"ref": "app", "dependsOn": ["pkg:npm/demo@1.0.0"]},
        {"ref": "pkg:npm/demo@1.0.0", "dependsOn": []},
    ],
    "compositions": [
        {"aggregate": "complete", "assemblies": ["pkg:npm/demo@1.0.0"]}
    ],
}

SPDX_BASE: dict = {
    "spdxVersion": "SPDX-2.3",
    "dataLicense": "CC0-1.0",
    "SPDXID": "SPDXRef-DOCUMENT",
    "name": "demo SBOM",
    "documentNamespace": "https://example.com/sbom/demo-1.0.0",
    "creationInfo": {
        "created": "2026-12-30T00:00:00Z",
        "creators": ["Tool: demo-sbom-1.0.0"],
    },
    "packages": [
        {
            "SPDXID": "SPDXRef-Package-demo",
            "name": "demo",
            "versionInfo": "1.0.0",
            "downloadLocation": "https://example.com/demo-1.0.0.tgz",
            "licenseConcluded": "MIT",
            "licenseDeclared": "MIT",
            "checksums": [{"algorithm": "SHA256", "checksumValue": HEX64}],
            "externalRefs": [
                {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
                 "referenceLocator": "pkg:npm/demo@1.0.0"}
            ],
        }
    ],
    "relationships": [
        {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
         "relatedSpdxElement": "SPDXRef-Package-demo"}
    ],
}

VULN_BASE: dict = {
    "id": "CVE-2024-0001",
    "source": {"name": "NVD", "url": "https://nvd.nist.gov/vuln/detail/CVE-2024-0001"},
    "ratings": [
        {"method": "CVSSv31", "score": 7.5, "severity": "high",
         "vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H"}
    ],
    "analysis": {"state": "not_affected", "justification": "code_not_reachable",
                 "response": ["will_not_fix"]},
    "affects": [{"ref": "pkg:npm/demo@1.0.0"}],
}


def cdx(**over) -> dict:
    d = copy.deepcopy(CDX_BASE)
    d.update(over)
    return d


def spdx(**over) -> dict:
    d = copy.deepcopy(SPDX_BASE)
    d.update(over)
    return d


def comp(**over) -> dict:
    c = copy.deepcopy(CDX_BASE["components"][0])
    c.update(over)
    return c


def pkg(**over) -> dict:
    p = copy.deepcopy(SPDX_BASE["packages"][0])
    p.update(over)
    return p


def with_component(d: dict, **over) -> dict:
    d["components"][0] = comp(**over)
    return d


def as_json(d) -> str:
    return json.dumps(d, ensure_ascii=False)
