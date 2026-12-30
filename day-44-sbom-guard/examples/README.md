# examples — before → after

`before/` 는 일부러 망가뜨린 SBOM 두 개(CycloneDX 1.6 `cyclonedx/bom.json` · SPDX-2.1 `spdx/sbom.spdx.json`),
`after/` 는 고친 두 개(CycloneDX 1.6 · SPDX-2.3)다.

```bash
sbom-guard check examples/before   # 0/100 · 보류 (막음 31 · 주의 49 · 참고 42) · 규칙 91종 · 지적 122건
sbom-guard check examples/after    # 100/100 · 통과 (막음 0 · 주의 0 · 참고 1)
sbom-guard compare examples/before examples/after   # 해결 90종(121건) · 새로 생김 0
sbom-guard fix examples/before --out /tmp/sbom-fixed # 자동 17건 → 막음 31→28 · 주의 49→35
```

## before 에 걸린 규칙 91종 (지적 122건)

| 심각도 | 규칙 | 건수 | 요약 |
|---|---|---|---|
| block | `comp-extref-type-unknown` | 1 | externalReference.type 이 사양 enum 밖이다 |
| block | `comp-extref-url-credentials` | 1 | externalReference.url 에 계정·비밀이 들어 있다 |
| block | `comp-purl-percent-invalid` | 1 | purl 에 잘못된 퍼센트 인코딩이 있다 |
| block | `comp-purl-subpath-traversal` | 1 | purl subpath 에 . · .. · 빈 칸이 있다 |
| block | `comp-scope-unknown` | 1 | component.scope 가 required·optional·excluded 밖이다 |
| block | `comp-swid-invalid` | 1 | swid 에 tagId 가 없다 |
| block | `comp-type-unknown` | 1 | component.type 이 사양 enum 밖이다 |
| block | `complete-aggregate-unknown` | 1 | composition.aggregate 가 사양 enum 밖이다 |
| block | `dep-dangling` | 2 | dependsOn 이 가리키는 bom-ref 가 없다 |
| block | `dep-ref-unknown` | 1 | dependencies 의 ref 가 아무 컴포넌트·서비스의 bom-ref 도 아니다 |
| block | `doc-duplicate-key` | 1 | 같은 JSON 객체에 같은 키가 두 번 있다 — 뒤 값이 앞 값을 덮는다 |
| block | `doc-serialnumber-invalid` | 1 | serialNumber 가 urn:uuid:<UUID> 형식이 아니다 |
| block | `doc-version-invalid` | 1 | version 이 1 이상의 정수가 아니다 |
| block | `hash-alg-not-in-spec` | 1 | 이 specVersion 의 해시 enum 에 없는 알고리즘이다 |
| block | `hash-content-length` | 1 | 해시 값의 길이가 알고리즘과 맞지 않는다 |
| block | `hash-content-nonhex` | 1 | 해시 값에 16진수가 아닌 글자가 있다 |
| block | `lic-both-id-and-name` | 1 | license 에 id 와 name 이 둘 다 있다 — oneOf 위반 |
| block | `meta-timestamp-invalid` | 1 | metadata.timestamp 가 RFC 3339 시각이 아니다 |
| block | `spdx-created-invalid` | 1 | creationInfo.created 가 RFC 3339 UTC 시각이 아니다 |
| block | `spdx-datalicense-invalid` | 1 | dataLicense 가 CC0-1.0 이 아니다 |
| block | `spdx-id-duplicate` | 1 | SPDXID 가 두 번 나온다 |
| block | `spdx-id-missing` | 1 | 문서 SPDXID 가 없다 |
| block | `spdx-license-invalid` | 1 | licenseConcluded·licenseDeclared 가 SPDX 식이 아니다 |
| block | `spdx-namespace-invalid` | 1 | documentNamespace 가 절대 URI 가 아니거나 # 을 포함한다 |
| block | `spdx-package-name-missing` | 1 | package name 이 없다 |
| block | `spdx-version-unknown` | 1 | spdxVersion 이 SPDX-2.2·SPDX-2.3 이 아니다 |
| block | `vex-analysis-state-unknown` | 1 | analysis.state 가 사양 enum 밖이다 |
| block | `vex-id-missing` | 1 | vulnerability 에 id 가 없다 |
| block | `vex-justification-unknown` | 1 | analysis.justification 이 사양 enum 밖이다 |
| block | `vex-rating-method-unknown` | 1 | rating.method 가 사양 enum 밖이다 |
| warn | `comp-bomref-missing` | 2 | component 에 bom-ref 가 없다 |
| warn | `comp-bomref-whitespace` | 1 | bom-ref 앞뒤에 공백이 있다 |
| warn | `comp-cpe-invalid` | 1 | cpe 가 CPE 2.3 formatted string 이 아니다 |
| warn | `comp-duplicate` | 1 | 같은 신원(purl 또는 name@version)의 컴포넌트가 두 번 있다 |
| warn | `comp-extref-url-invalid` | 1 | externalReference.url 이 절대 주소가 아니다 |
| warn | `comp-no-identifier` | 2 | purl·cpe·swid·omniborId·swhid 어느 식별자도 없다 |
| warn | `comp-purl-name-mismatch` | 1 | purl 의 이름과 component.name 이 다르다 |
| warn | `comp-purl-type-case` | 1 | purl type 이 대문자다 — 소문자가 정본 |
| warn | `comp-purl-version-mismatch` | 1 | purl 의 버전과 component.version 이 다르다 |
| warn | `comp-version-missing` | 1 | component.version 이 없다 — 어느 버전인지 모른다 |
| warn | `dep-alias-ref` | 1 | ref/dependsOn 이 bom-ref 대신 purl·name@version 을 쓴다 |
| warn | `dep-cycle` | 1 | 의존성 그래프에 순환이 있다 |
| warn | `dep-duplicate-entry` | 1 | 같은 ref 의 dependencies 항목이 두 번 있다 |
| warn | `dep-provides-unknown` | 1 | dependsOn.provides 가 모르는 ref 를 가리킨다 |
| warn | `dep-self-loop` | 1 | 컴포넌트가 자기 자신에 의존한다 |
| warn | `dep-unlisted-component` | 3 | bom-ref 가 있는 컴포넌트가 dependencies 어디에도 없다 |
| warn | `doc-schema-mismatch` | 1 | $schema 의 버전과 specVersion 이 다르다 |
| warn | `doc-top-field-unknown` | 1 | 모르는 최상위 필드 — 오타이거나 사양 밖 |
| warn | `doc-top-field-version` | 1 | 이 specVersion 에 없는 최상위 필드다 |
| warn | `hash-alg-case` | 1 | 해시 알고리즘 이름의 표기가 정본과 다르다 |
| warn | `hash-alg-weak` | 2 | MD5·SHA-1 은 충돌 공격이 알려져 있다 |
| warn | `hash-duplicate-alg` | 1 | 한 컴포넌트에 같은 알고리즘 해시가 두 번 있다 |
| warn | `lic-copyleft-network` | 1 | AGPL·SSPL — 네트워크로 제공만 해도 소스 공개 의무가 걸린다 |
| warn | `lic-copyleft-strong` | 1 | GPL·EUPL 등 강한 카피레프트 라이선스다 — 소스 제공 의무를 확인 |
| warn | `lic-expression-deprecated` | 1 | SPDX 식에 폐기된 라이선스 id 가 있다 |
| warn | `lic-id-case` | 1 | license.id 의 대소문자가 SPDX 정본과 다르다 |
| warn | `lic-id-deprecated` | 1 | license.id 가 폐기된 SPDX id 다 |
| warn | `lic-missing` | 1 | 컴포넌트에 licenses 가 없다 — 라이선스를 모른다 |
| warn | `meta-component-bomref-missing` | 1 | metadata.component 에 bom-ref 가 없다 — 그래프의 뿌리를 못 잡는다 |
| warn | `meta-lifecycle-unknown` | 1 | metadata.lifecycles 의 phase 가 사양 밖이다 |
| warn | `spdx-checksum-invalid` | 1 | checksum 알고리즘·값이 맞지 않는다 |
| warn | `spdx-creator-format` | 1 | creator 가 Tool:·Organization:·Person: 로 시작하지 않는다 |
| warn | `spdx-externalref-purl-invalid` | 1 | externalRefs 의 purl 이 문법이 아니다 |
| warn | `spdx-id-format` | 1 | SPDXID 가 SPDXRef-… 형식이 아니다 |
| warn | `spdx-license-deprecated` | 2 | SPDX 라이선스 필드에 폐기된 id 가 있다 |
| warn | `spdx-package-download-missing` | 1 | package 에 downloadLocation 이 없다 |
| warn | `spdx-relationship-ref-unknown` | 1 | relationship 이 모르는 SPDXID 를 가리킨다 |
| warn | `spdx-relationship-type-unknown` | 1 | relationshipType 이 SPDX 2.3 enum 밖이다 |
| warn | `vex-affects-missing` | 1 | vulnerability 에 affects 가 없다 — 무엇이 영향을 받는지 모른다 |
| warn | `vex-affects-ref-unknown` | 1 | affects.ref 가 아무 컴포넌트·서비스의 bom-ref 도 아니다 |
| warn | `vex-duplicate-id` | 1 | 같은 취약점 id 가 두 번 있다 |
| warn | `vex-justification-missing` | 1 | not_affected 인데 justification 이 없다 |
| warn | `vex-rating-vector-invalid` | 1 | rating.vector 가 method 의 CVSS 형식이 아니다 |
| note | `comp-extref-duplicate` | 1 | 같은 (type, url) externalReference 가 두 번 있다 |
| note | `comp-property-dup` | 1 | 같은 이름의 property 가 두 번 있다 |
| note | `comp-purl-qualifier-order` | 1 | purl qualifier 가 키 순서대로 정렬돼 있지 않다 |
| note | `complete-author-missing` | 11 | author·authors 가 없다 |
| note | `complete-service-no-endpoints` | 1 | service 에 endpoints 가 없다 |
| note | `complete-supplier-missing` | 11 | supplier 가 없다 — NTIA 최소 요소(공급자)가 빈다 |
| note | `dep-duplicate-edge` | 1 | 한 dependsOn 목록에 같은 대상이 두 번 있다 |
| note | `hash-content-case` | 1 | 해시 값이 대문자 16진수다 — 소문자가 정본 |
| note | `lic-expression-mixed-ops` | 1 | AND 와 OR 을 괄호 없이 섞었다 — 읽는 순서가 헷갈린다 |
| note | `lic-name-only` | 1 | SPDX id 없이 이름만 적었다 — 기계가 라이선스를 비교할 수 없다 |
| note | `meta-supplier-missing` | 1 | metadata.supplier 가 없다 |
| note | `meta-tool-version-missing` | 1 | tool 항목에 version 이 없다 |
| note | `spdx-checksum-weak` | 2 | checksum 에 MD5·SHA1 을 썼다 |
| note | `spdx-describes-multiple` | 1 | DESCRIBES 대상이 여러 개다 |
| note | `spdx-license-declared-missing` | 2 | package 에 licenseDeclared 가 없다 |
| note | `spdx-license-noassertion` | 1 | licenseConcluded 가 NOASSERTION·NONE 이다 |
| note | `spdx-relationship-duplicate` | 1 | 같은 relationship 이 두 번 있다 |
| note | `vex-source-missing` | 3 | vulnerability 에 source 가 없다 — 출처를 확인할 수 없다 |

## after

- 점수 100/100 · 판정 통과 · 막음 0 · 주의 0 · 참고 1 (`spdx-describes-multiple`)
- 컴포넌트 5 · 간선 7 · 취약점 1 · SPDX 패키지 2

## 자동 수정이 한 일 (`fix`)

before 에 17건 적용 → 막음 31→28 · 주의 49→35 · 참고 42→46 · 규칙 91종→75종 · 해결 17종(21건) · 새로 생김 1종(8건: `dep-unreachable`).
새로 생긴 `dep-unreachable` 은 고침이 아니라 **드러난 것**이다 — `metadata.component` 에 bom-ref 가 생기면서 뿌리에서 닿지 않는 컴포넌트 8개가 보이게 됐다.

자동 수정은 기계적으로 정해지는 것만 한다: `$schema`·bom-ref 생성·공백 제거·purl 소문자/정렬·
폐기 SPDX id 교체·해시 표기·자기 참조/중복 간선 제거·별칭 참조 해소. 없는 timestamp·supplier·license 는 지어내지 않는다.
사람이 남긴 것은 `after` 에서 손으로 고쳤다(예: AGPL 컴포넌트를 MIT 라이브러리로 교체, 중복 컴포넌트 삭제, 깨진 purl 고침).
