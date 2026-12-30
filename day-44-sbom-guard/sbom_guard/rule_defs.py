"""규칙 정의 — sbom-guard 의 규칙 141종.

영역 9개: doc(문서 머리) · meta(metadata) · comp(컴포넌트·신원) · dep(의존성 그래프) ·
lic(라이선스·SPDX 식) · hash(해시) · vex(취약점·VEX) · complete(완전성) · spdx(SPDX 2.x 문서).
심각도: block(막음) · warn(주의) · note(참고) · hold(확인).
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
SEVERITY_LABEL = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}
SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}

AREA_ORDER = ("doc", "meta", "comp", "dep", "lic", "hash", "vex", "complete", "spdx")
AREA_LABEL = {
    "doc": "문서 머리",
    "meta": "metadata",
    "comp": "컴포넌트·신원",
    "dep": "의존성 그래프",
    "lic": "라이선스·SPDX 식",
    "hash": "해시",
    "vex": "취약점·VEX",
    "complete": "완전성",
    "spdx": "SPDX 2.x 문서",
}

# CycloneDX 사양이 버전별로 허용하는 최상위 필드 (공식 스키마 bom-1.2 .. bom-1.7 의 properties)
TOP_FIELDS_BY_VERSION = {
    "1.2": {"bomFormat", "components", "dependencies", "externalReferences", "metadata",
            "serialNumber", "services", "specVersion", "version"},
    "1.3": {"bomFormat", "components", "compositions", "dependencies", "externalReferences",
            "metadata", "serialNumber", "services", "specVersion", "version"},
    "1.4": {"$schema", "bomFormat", "components", "compositions", "dependencies",
            "externalReferences", "metadata", "serialNumber", "services", "signature",
            "specVersion", "version", "vulnerabilities"},
    "1.5": {"$schema", "annotations", "bomFormat", "components", "compositions", "dependencies",
            "externalReferences", "formulation", "metadata", "properties", "serialNumber",
            "services", "signature", "specVersion", "version", "vulnerabilities"},
    "1.6": {"$schema", "annotations", "bomFormat", "components", "compositions", "declarations",
            "definitions", "dependencies", "externalReferences", "formulation", "metadata",
            "properties", "serialNumber", "services", "signature", "specVersion", "version",
            "vulnerabilities"},
    "1.7": {"$schema", "annotations", "bomFormat", "citations", "components", "compositions",
            "declarations", "definitions", "dependencies", "externalReferences", "formulation",
            "metadata", "properties", "serialNumber", "services", "signature", "specVersion",
            "version", "vulnerabilities"},
}

SUPPORTED_SPEC_VERSIONS = ("1.2", "1.3", "1.4", "1.5", "1.6", "1.7")
SCHEMA_URL = "http://cyclonedx.org/schema/bom-{v}.schema.json"


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    summary: str
    fixable: bool = False


def _r(id: str, area: str, severity: str, summary: str, fixable: bool = False) -> Rule:
    return Rule(id=id, area=area, severity=severity, summary=summary, fixable=fixable)


_RULES: list[Rule] = [
    # ------------------------------------------------------------------ doc (17)
    _r("doc-json-invalid", "doc", BLOCK, "JSON 을 읽지 못했다 — 문서가 아니다"),
    _r("doc-format-unknown", "doc", HOLD, "CycloneDX·SPDX JSON 이 아니다(예: XML·tag-value) — 판정하지 않음"),
    _r("doc-spdx3-unsupported", "doc", HOLD, "SPDX 3.x JSON-LD 는 읽지 않는다 — 확인(hold)"),
    _r("doc-bomformat-missing", "doc", BLOCK, "bomFormat 이 없거나 CycloneDX 가 아니다", True),
    _r("doc-specversion-missing", "doc", BLOCK, "specVersion 이 없다"),
    _r("doc-specversion-unknown", "doc", BLOCK, "specVersion 이 1.2~1.7 밖이다"),
    _r("doc-serialnumber-missing", "doc", WARN, "serialNumber 가 없다 — 개정을 같은 BOM 으로 이을 수 없다"),
    _r("doc-serialnumber-invalid", "doc", BLOCK, "serialNumber 가 urn:uuid:<UUID> 형식이 아니다"),
    _r("doc-serialnumber-not-v4", "doc", NOTE, "serialNumber UUID 가 버전 4 가 아니다"),
    _r("doc-version-missing", "doc", WARN, "version(정수) 이 없다", True),
    _r("doc-version-invalid", "doc", BLOCK, "version 이 1 이상의 정수가 아니다"),
    _r("doc-schema-missing", "doc", NOTE, "$schema 가 없다", True),
    _r("doc-schema-mismatch", "doc", WARN, "$schema 의 버전과 specVersion 이 다르다", True),
    _r("doc-top-field-unknown", "doc", WARN, "모르는 최상위 필드 — 오타이거나 사양 밖"),
    _r("doc-top-field-version", "doc", WARN, "이 specVersion 에 없는 최상위 필드다"),
    _r("doc-empty", "doc", WARN, "컴포넌트·서비스·취약점·구성 어느 것도 없다"),
    _r("doc-duplicate-key", "doc", BLOCK, "같은 JSON 객체에 같은 키가 두 번 있다 — 뒤 값이 앞 값을 덮는다"),

    # ------------------------------------------------------------------ meta (12)
    _r("meta-missing", "meta", WARN, "metadata 가 없다 — 만든 시각·도구·대상을 모른다"),
    _r("meta-timestamp-missing", "meta", WARN, "metadata.timestamp 가 없다"),
    _r("meta-timestamp-invalid", "meta", BLOCK, "metadata.timestamp 가 RFC 3339 시각이 아니다"),
    _r("meta-timestamp-not-utc", "meta", NOTE, "metadata.timestamp 가 UTC(Z) 가 아니다"),
    _r("meta-tools-missing", "meta", WARN, "metadata.tools 가 없다 — 무엇이 만들었는지 모른다"),
    _r("meta-tools-empty", "meta", WARN, "metadata.tools 가 빈 목록이다"),
    _r("meta-tool-name-missing", "meta", WARN, "tool 항목에 name 이 없다"),
    _r("meta-tool-version-missing", "meta", NOTE, "tool 항목에 version 이 없다"),
    _r("meta-component-missing", "meta", NOTE, "metadata.component 이 없다 — 이 BOM 이 무엇을 설명하는지 모른다"),
    _r("meta-component-bomref-missing", "meta", WARN, "metadata.component 에 bom-ref 가 없다 — 그래프의 뿌리를 못 잡는다"),
    _r("meta-supplier-missing", "meta", NOTE, "metadata.supplier 가 없다"),
    _r("meta-lifecycle-unknown", "meta", WARN, "metadata.lifecycles 의 phase 가 사양 밖이다"),

    # ------------------------------------------------------------------ comp (24)
    _r("comp-type-missing", "comp", BLOCK, "component.type 이 없다"),
    _r("comp-type-unknown", "comp", BLOCK, "component.type 이 사양 enum 밖이다"),
    _r("comp-name-missing", "comp", BLOCK, "component.name 이 없다"),
    _r("comp-version-missing", "comp", WARN, "component.version 이 없다 — 어느 버전인지 모른다"),
    _r("comp-bomref-missing", "comp", WARN, "component 에 bom-ref 가 없다", True),
    _r("comp-bomref-duplicate", "comp", BLOCK, "같은 bom-ref 가 두 컴포넌트에 있다"),
    _r("comp-bomref-whitespace", "comp", WARN, "bom-ref 앞뒤에 공백이 있다", True),
    _r("comp-bomref-empty", "comp", BLOCK, "bom-ref 가 빈 문자열이다"),
    _r("comp-purl-invalid", "comp", BLOCK, "purl 이 Package URL 문법이 아니다"),
    _r("comp-purl-type-case", "comp", WARN, "purl type 이 대문자다 — 소문자가 정본", True),
    _r("comp-purl-version-mismatch", "comp", WARN, "purl 의 버전과 component.version 이 다르다"),
    _r("comp-purl-name-mismatch", "comp", WARN, "purl 의 이름과 component.name 이 다르다"),
    _r("comp-purl-qualifier-order", "comp", NOTE, "purl qualifier 가 키 순서대로 정렬돼 있지 않다", True),
    _r("comp-purl-subpath-traversal", "comp", BLOCK, "purl subpath 에 . · .. · 빈 칸이 있다"),
    _r("comp-purl-percent-invalid", "comp", BLOCK, "purl 에 잘못된 퍼센트 인코딩이 있다"),
    _r("comp-cpe-invalid", "comp", WARN, "cpe 가 CPE 2.3 formatted string 이 아니다"),
    _r("comp-no-identifier", "comp", WARN, "purl·cpe·swid·omniborId·swhid 어느 식별자도 없다"),
    _r("comp-scope-unknown", "comp", BLOCK, "component.scope 가 required·optional·excluded 밖이다"),
    _r("comp-extref-type-unknown", "comp", BLOCK, "externalReference.type 이 사양 enum 밖이다"),
    _r("comp-extref-url-invalid", "comp", WARN, "externalReference.url 이 절대 주소가 아니다"),
    _r("comp-extref-url-credentials", "comp", BLOCK, "externalReference.url 에 계정·비밀이 들어 있다"),
    _r("comp-extref-duplicate", "comp", NOTE, "같은 (type, url) externalReference 가 두 번 있다"),
    _r("comp-duplicate", "comp", WARN, "같은 신원(purl 또는 name@version)의 컴포넌트가 두 번 있다"),
    _r("comp-property-dup", "comp", NOTE, "같은 이름의 property 가 두 번 있다"),
    _r("comp-swid-invalid", "comp", BLOCK, "swid 에 tagId 가 없다"),
    _r("comp-property-invalid", "comp", BLOCK, "property 에 name 이 없거나 모르는 키가 있다"),
    _r("comp-pedigree-type-unknown", "comp", BLOCK, "pedigree 의 patch type·issue type 이 사양 enum 밖이다"),

    # ------------------------------------------------------------------ dep (14)
    _r("dep-ref-missing", "dep", BLOCK, "dependencies 항목에 ref 가 없다"),
    _r("dep-ref-unknown", "dep", BLOCK, "dependencies 의 ref 가 아무 컴포넌트·서비스의 bom-ref 도 아니다"),
    _r("dep-alias-ref", "dep", WARN, "ref/dependsOn 이 bom-ref 대신 purl·name@version 을 쓴다", True),
    _r("dep-dangling", "dep", BLOCK, "dependsOn 이 가리키는 bom-ref 가 없다"),
    _r("dep-self-loop", "dep", WARN, "컴포넌트가 자기 자신에 의존한다", True),
    _r("dep-cycle", "dep", WARN, "의존성 그래프에 순환이 있다"),
    _r("dep-duplicate-edge", "dep", NOTE, "한 dependsOn 목록에 같은 대상이 두 번 있다", True),
    _r("dep-duplicate-entry", "dep", WARN, "같은 ref 의 dependencies 항목이 두 번 있다"),
    _r("dep-unlisted-component", "dep", WARN, "bom-ref 가 있는 컴포넌트가 dependencies 어디에도 없다"),
    _r("dep-unreachable", "dep", NOTE, "뿌리(metadata.component)에서 닿지 않는 컴포넌트다"),
    _r("dep-no-root", "dep", WARN, "metadata.component 의 bom-ref 가 dependencies 에 없다"),
    _r("dep-graph-empty", "dep", WARN, "컴포넌트는 있는데 dependencies 가 비어 있다 — 그래프가 없다"),
    _r("dep-provides-unknown", "dep", WARN, "dependsOn.provides 가 모르는 ref 를 가리킨다"),
    _r("dep-deep-chain", "dep", NOTE, "의존 사슬이 12단을 넘는다"),

    # ------------------------------------------------------------------ lic (21)
    _r("lic-missing", "lic", WARN, "컴포넌트에 licenses 가 없다 — 라이선스를 모른다"),
    _r("lic-entry-invalid", "lic", BLOCK, "licenses 항목이 {license} 도 {expression} 도 아니다"),
    _r("lic-expression-multiple", "lic", BLOCK, "expression 항목이 두 개 이상이다 — 사양은 정확히 하나만 허용"),
    _r("lic-expression-mixed", "lic", BLOCK, "expression 과 license 목록을 섞었다 — 사양은 한쪽만 허용"),
    _r("lic-expression-invalid", "lic", BLOCK, "SPDX 라이선스 식을 읽지 못했다"),
    _r("lic-expression-unknown-id", "lic", BLOCK, "SPDX 식에 SPDX 목록에 없는 라이선스 id 가 있다"),
    _r("lic-expression-deprecated", "lic", WARN, "SPDX 식에 폐기된 라이선스 id 가 있다", True),
    _r("lic-expression-exception-unknown", "lic", BLOCK, "WITH 뒤 예외 id 가 SPDX 예외 목록에 없다"),
    _r("lic-expression-mixed-ops", "lic", NOTE, "AND 와 OR 을 괄호 없이 섞었다 — 읽는 순서가 헷갈린다"),
    _r("lic-id-unknown", "lic", BLOCK, "license.id 가 SPDX 라이선스 목록에 없다"),
    _r("lic-id-case", "lic", WARN, "license.id 의 대소문자가 SPDX 정본과 다르다", True),
    _r("lic-id-deprecated", "lic", WARN, "license.id 가 폐기된 SPDX id 다", True),
    _r("lic-id-plus", "lic", BLOCK, "license.id 에 '+' 가 붙어 있다 — id 필드에는 정확한 id 만", True),
    _r("lic-both-id-and-name", "lic", BLOCK, "license 에 id 와 name 이 둘 다 있다 — oneOf 위반"),
    _r("lic-neither-id-nor-name", "lic", BLOCK, "license 에 id 도 name 도 없다"),
    _r("lic-name-only", "lic", NOTE, "SPDX id 없이 이름만 적었다 — 기계가 라이선스를 비교할 수 없다"),
    _r("lic-text-encoding", "lic", BLOCK, "license.text.encoding 이 사양 enum(base64) 밖이다"),
    _r("lic-name-too-long", "lic", WARN, "license.name 이 256자를 넘는다"),
    _r("lic-noassertion", "lic", NOTE, "NOASSERTION·NONE — 라이선스를 확인하지 않았다"),
    _r("lic-multiple-choices", "lic", NOTE, "license 항목이 여러 개다 — AND 인지 OR 인지 expression 으로 적어야 한다"),
    _r("lic-copyleft-strong", "lic", WARN, "GPL·EUPL 등 강한 카피레프트 라이선스다 — 소스 제공 의무를 확인"),
    _r("lic-copyleft-network", "lic", WARN, "AGPL·SSPL — 네트워크로 제공만 해도 소스 공개 의무가 걸린다"),

    # ------------------------------------------------------------------ hash (10)
    _r("hash-alg-unknown", "hash", BLOCK, "해시 알고리즘이 사양 enum 밖이다"),
    _r("hash-alg-case", "hash", WARN, "해시 알고리즘 이름의 표기가 정본과 다르다", True),
    _r("hash-alg-weak", "hash", WARN, "MD5·SHA-1 은 충돌 공격이 알려져 있다"),
    _r("hash-alg-not-in-spec", "hash", BLOCK, "이 specVersion 의 해시 enum 에 없는 알고리즘이다"),
    _r("hash-content-missing", "hash", BLOCK, "해시 값이 없다"),
    _r("hash-content-nonhex", "hash", BLOCK, "해시 값에 16진수가 아닌 글자가 있다"),
    _r("hash-content-length", "hash", BLOCK, "해시 값의 길이가 알고리즘과 맞지 않는다"),
    _r("hash-content-case", "hash", NOTE, "해시 값이 대문자 16진수다 — 소문자가 정본", True),
    _r("hash-duplicate-alg", "hash", WARN, "한 컴포넌트에 같은 알고리즘 해시가 두 번 있다"),
    _r("hash-missing", "hash", WARN, "컴포넌트에 해시가 없다 — 무결성을 확인할 수 없다"),

    # ------------------------------------------------------------------ vex (11)
    _r("vex-id-missing", "vex", BLOCK, "vulnerability 에 id 가 없다"),
    _r("vex-duplicate-id", "vex", WARN, "같은 취약점 id 가 두 번 있다"),
    _r("vex-affects-missing", "vex", WARN, "vulnerability 에 affects 가 없다 — 무엇이 영향을 받는지 모른다"),
    _r("vex-affects-ref-unknown", "vex", WARN, "affects.ref 가 아무 컴포넌트·서비스의 bom-ref 도 아니다"),
    _r("vex-analysis-missing", "vex", WARN, "VEX analysis.state 가 없다 — 판단을 말하지 않았다"),
    _r("vex-analysis-state-unknown", "vex", BLOCK, "analysis.state 가 사양 enum 밖이다"),
    _r("vex-justification-unknown", "vex", BLOCK, "analysis.justification 이 사양 enum 밖이다"),
    _r("vex-justification-missing", "vex", WARN, "not_affected 인데 justification 이 없다"),
    _r("vex-rating-method-unknown", "vex", BLOCK, "rating.method 가 사양 enum 밖이다"),
    _r("vex-rating-vector-invalid", "vex", WARN, "rating.vector 가 method 의 CVSS 형식이 아니다"),
    _r("vex-source-missing", "vex", NOTE, "vulnerability 에 source 가 없다 — 출처를 확인할 수 없다"),

    # ------------------------------------------------------------------ complete (7)
    _r("complete-empty-components", "complete", WARN, "컴포넌트도 서비스도 없다 — BOM 이 비어 있다"),
    _r("complete-no-compositions", "complete", NOTE, "compositions 가 없다 — 이 목록이 완전한지 말하지 않았다"),
    _r("complete-aggregate-unknown", "complete", BLOCK, "composition.aggregate 가 사양 enum 밖이다"),
    _r("complete-aggregate-incomplete", "complete", NOTE, "composition 이 incomplete·unknown — 목록이 완전하지 않다"),
    _r("complete-supplier-missing", "complete", NOTE, "supplier 가 없다 — NTIA 최소 요소(공급자)가 빈다"),
    _r("complete-author-missing", "complete", NOTE, "author·authors 가 없다"),
    _r("complete-service-no-endpoints", "complete", NOTE, "service 에 endpoints 가 없다"),
    _r("svc-data-flow-unknown", "complete", BLOCK, "service.data 의 flow·classification 이 사양 밖이다"),

    # ------------------------------------------------------------------ spdx (25)
    _r("spdx-version-unknown", "spdx", BLOCK, "spdxVersion 이 SPDX-2.2·SPDX-2.3 이 아니다"),
    _r("spdx-id-missing", "spdx", BLOCK, "문서 SPDXID 가 없다"),
    _r("spdx-id-format", "spdx", WARN, "SPDXID 가 SPDXRef-… 형식이 아니다"),
    _r("spdx-datalicense-invalid", "spdx", BLOCK, "dataLicense 가 CC0-1.0 이 아니다"),
    _r("spdx-namespace-invalid", "spdx", BLOCK, "documentNamespace 가 절대 URI 가 아니거나 # 을 포함한다"),
    _r("spdx-name-missing", "spdx", WARN, "문서 name 이 없다"),
    _r("spdx-creation-info-missing", "spdx", WARN, "creationInfo 가 없다"),
    _r("spdx-created-invalid", "spdx", BLOCK, "creationInfo.created 가 RFC 3339 UTC 시각이 아니다"),
    _r("spdx-creator-format", "spdx", WARN, "creator 가 Tool:·Organization:·Person: 로 시작하지 않는다"),
    _r("spdx-id-duplicate", "spdx", BLOCK, "SPDXID 가 두 번 나온다"),
    _r("spdx-package-name-missing", "spdx", BLOCK, "package name 이 없다"),
    _r("spdx-package-download-missing", "spdx", WARN, "package 에 downloadLocation 이 없다"),
    _r("spdx-license-concluded-missing", "spdx", WARN, "package 에 licenseConcluded 가 없다"),
    _r("spdx-license-declared-missing", "spdx", NOTE, "package 에 licenseDeclared 가 없다"),
    _r("spdx-license-invalid", "spdx", BLOCK, "licenseConcluded·licenseDeclared 가 SPDX 식이 아니다"),
    _r("spdx-license-deprecated", "spdx", WARN, "SPDX 라이선스 필드에 폐기된 id 가 있다", True),
    _r("spdx-license-noassertion", "spdx", NOTE, "licenseConcluded 가 NOASSERTION·NONE 이다"),
    _r("spdx-relationship-type-unknown", "spdx", WARN, "relationshipType 이 SPDX 2.3 enum 밖이다"),
    _r("spdx-relationship-ref-unknown", "spdx", WARN, "relationship 이 모르는 SPDXID 를 가리킨다"),
    _r("spdx-describes-missing", "spdx", WARN, "DESCRIBES 관계가 없다 — 이 문서가 무엇을 설명하는지 모른다"),
    _r("spdx-describes-multiple", "spdx", NOTE, "DESCRIBES 대상이 여러 개다"),
    _r("spdx-relationship-duplicate", "spdx", NOTE, "같은 relationship 이 두 번 있다"),
    _r("spdx-checksum-invalid", "spdx", WARN, "checksum 알고리즘·값이 맞지 않는다"),
    _r("spdx-checksum-weak", "spdx", NOTE, "checksum 에 MD5·SHA1 을 썼다"),
    _r("spdx-externalref-purl-invalid", "spdx", WARN, "externalRefs 의 purl 이 문법이 아니다"),
]

RULES: dict[str, Rule] = {r.id: r for r in _RULES}
RULE_COUNT = len(RULES)


def count_by_severity() -> dict[str, int]:
    out = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    for r in RULES.values():
        out[r.severity] += 1
    return out


def count_by_area() -> dict[str, int]:
    out = {a: 0 for a in AREA_ORDER}
    for r in RULES.values():
        out[r.area] += 1
    return out


def fixable_rules() -> list[str]:
    return sorted(r.id for r in RULES.values() if r.fixable)
