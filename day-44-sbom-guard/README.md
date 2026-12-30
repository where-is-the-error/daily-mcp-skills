# sbom-guard — SBOM을 내보내기 전에 읽는 MCP

**필드가 다 있다고 SBOM 이 아니다.** CycloneDX JSON(1.2~1.7)·SPDX JSON(2.2·2.3)을 읽어
**의존성 그래프가 닫혀 있는지 · 라이선스 식이 기계가 읽는 말인지 · 해시가 그 알고리즘의 길이인지 ·
VEX 가 판단을 말하는지**를 재고, 고칠 수 있는 것만 새 폴더에 고쳐 다시 재는 MCP 서버입니다.

```
$ sbom-guard check examples/before
문서 2개 (CycloneDX 1 · SPDX 1 · 기타 0) · 컴포넌트 11 · 간선 10 · 취약점 3 · SPDX 패키지 4
점수 0/100 · 판정 보류 (막음 31 · 주의 49 · 참고 42 · 확인 0)

## 영역
  doc      문서 머리          막음   3 · 주의   3 · 참고   0 · 확인   0 (합 6)
  meta     metadata       막음   1 · 주의   2 · 참고   2 · 확인   0 (합 5)
  comp     컴포넌트·신원        막음   7 · 주의  12 · 참고   3 · 확인   0 (합 22)
  dep      의존성 그래프        막음   3 · 주의   8 · 참고   1 · 확인   0 (합 12)
  lic      라이선스·SPDX 식    막음   1 · 주의   6 · 참고   2 · 확인   0 (합 9)
  hash     해시             막음   3 · 주의   4 · 참고   1 · 확인   0 (합 8)
  vex      취약점·VEX        막음   4 · 주의   5 · 참고   3 · 확인   0 (합 12)
  complete 완전성            막음   1 · 주의   0 · 참고  23 · 확인   0 (합 24)
  spdx     SPDX 2.x 문서    막음   8 · 주의   9 · 참고   7 · 확인   0 (합 24)
  ...
■ [doc-duplicate-key] 같은 객체에 키 'bomFormat' 가 두 번 있다 — 뒤 값이 앞 값을 덮는다
■ [comp-purl-subpath-traversal] subpath 에 . · .. · 빈 칸이 있다: 'pkg:npm/legacy-utils@0.9.0#../../etc'
■ [lic-both-id-and-name] license 에 id 'MIT' 와 name 'MIT License' 이 둘 다 있다 — oneOf 위반
■ [hash-alg-not-in-spec] alg 'Streebog-256' 는 specVersion 1.6 의 enum 에 없다
■ [dep-self-loop] 'pkg:npm/lodash@4.17.20' 가 자기 자신에 의존한다
■ [vex-id-missing] vulnerability 에 id 가 없다
```

```
$ sbom-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 1 · 확인 0)
  [spdx-describes-multiple] DESCRIBES 대상이 2개다
```

```
$ sbom-guard fix examples/before --out /tmp/fixed
고쳤습니다 — /tmp/fixed · 문서 2개 · 자동 수정 17건
  [doc-schema-mismatch] $schema → http://cyclonedx.org/schema/bom-1.6.schema.json
  [comp-bomref-missing] bom-ref 생성: 'pkg:NPM/express@4.17.1'
  [lic-expression-deprecated] GPL-2.0+ → GPL-2.0-or-later OR MIT
  [dep-self-loop] 'pkg:npm/lodash@4.17.20' 자기 참조 제거
  ...
점수 0 → 0 · 판정 보류 → 보류
규칙 91종 → 75종 · 해결 17종(21건) · 새로 생김 1종(8건)
```

## 원본 2개 (실제 공개 저장소, 2026-12-30 확인)

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-30) | 가져온 설계 |
|---|---|---|---|
| [CycloneDX/skills](https://github.com/CycloneDX/skills) — 공식 CycloneDX(ECMA-424) 스킬 `cyclonedx-spec` (SKILL.md + `references/`: 스키마 1.6/1.7 · conventions · version-diff · capabilities/sbom · SBOM 가이드) | **Apache-2.0** | ★33 · 2026-04-16 | **BOM 은 목록이 아니라 그래프다.** 필드가 아니라 관계를 본다 — 정체성(`purl`·`cpe`·`swid`·`omniborId`·`swhid`), `dependencies` 의 `ref`→`dependsOn`, `compositions.aggregate` 로 말하는 완전성, VEX 의 `affects`·`analysis.state`, 버전별로 다른 enum(해시 `Streebog` 는 1.7, extref type 은 1.5→1.7 에서 39→47), **1.7 의 라이선스 선택 통합 배열**(1.6 이하에서는 expression 하나만·섞기 금지). 이 도구는 그 규칙을 그대로 구현했다. |
| [voni1004-png/sbom-gate-mcp](https://github.com/voni1004-png/sbom-gate-mcp) — 오프라인 SBOM 게이트 MCP + CLI + `skills/sbom-gate/SKILL.md` (sbom_validate·sbom_check_licenses·sbom_diff_release·sbom_generate_stub 등 5툴) | **MIT** | ★0 · 2026-12-21 | **레지스트리·네트워크 없이 문서만으로 판정하고, 점수와 '다음에 고칠 것'만 돌려준다.** 이 도구는 그 게이트 태도를 SBOM 문서 검증에 옮겼다: PASS/WARN/FAIL 판정, 0~100 점수, SPDX 라이선스 식의 AND/OR/WITH·copyleft 갈래, 릴리스 전후 diff(추가·삭제·버전·라이선스·해시·간선·취약점). `sbom_validate` 처럼 구조·중복 ref·PURL·순환·끊긴 ref 를 본다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(스펙을 그래프·버전별 규칙으로 읽기 · 오프라인 점수 게이트)만
가져와, 어느 쪽도 하지 않던 **146종 규칙 + 자동 수정(새 폴더만) + MCP 26툴**을 새로 만들었습니다.
런타임 의존성은 `mcp` 하나이며, 네트워크를 쓰지 않고 아무것도 실행하지 않습니다.

## 무엇을 재는가 — 규칙 146종 (막음 55 · 주의 61 · 참고 28 · 확인 2)

점수는 `100 − 25×막음 − 8×주의`. **막음이나 확인(hold)이 하나라도 있으면 `보류`(exit 2)**, 주의만 있으면 `주의`(exit 1), 아니면 `통과`(exit 0)입니다.
막음은 **스키마·계약이 거부하거나 문서가 스스로 모순되는 것**, 주의는 **정책·품질 위험**입니다.

| 영역 | 수 | 보는 것 | 예 |
|---|---|---|---|
| doc (17) | 17 | 문서 머리·버전·중복 키 | JSON 중복 키(뒤 값이 앞 값을 덮음) · `serialNumber` UUID v4 · `$schema`↔`specVersion` 불일치 · 버전에 없는 최상위 필드 · 1.2~1.7 밖 |
| meta (12) | 12 | metadata | `timestamp` RFC 3339 UTC · tools 이름/버전 · `metadata.component` bom-ref(그래프 뿌리) · lifecycle phase enum |
| comp (27) | 27 | 컴포넌트·신원 | `type`·`scope`·extref type enum(버전별) · `purl` 직접 파서(type 소문자·qualifier 정렬·`..` subpath·퍼센트 인코딩) · purl↔name/version 불일치 · CPE 2.3 13칸 · URL 자격증명은 토큰 모양만 · swid tagId · property 모양 · pedigree patch/issue type |
| dep (14) | 14 | 의존성 그래프 | 모르는 ref·끊긴 dependsOn·purl 별칭 참조(자동) · 자기 참조 · 순환 · 중복 간선/항목 · 그래프에 없는 컴포넌트 · 뿌리에서 닿지 않음 · 12단 초과 사슬 |
| lic (22) | 22 | 라이선스·SPDX 식 | 직접 파서(AND/OR/WITH·괄호·`+`·LicenseRef) · OR 가지 중 하나라도 permissive 면 copyleft 아님 · 폐기 id 교체표 32개 · `id`+`name` 동시(oneOf 위반) · `text.encoding` · 1.7 통합 배열 예외 |
| hash (10) | 10 | 해시 | 알고리즘 정본 이름·버전별 enum(`Streebog` 1.7) · MD5/SHA-1 약함 · 길이 불일치 · 16진수 아님 · 대문자 · 중복 alg · 빠진 해시 |
| vex (11) | 11 | 취약점·VEX | id·중복 id · affects ref · `analysis.state`/`justification` enum · `not_affected` 인데 justification 없음 · CVSS method·vector 접두(`CVSS:3.1/`·`CVSS:4.0/`) · source |
| complete (8) | 8 | 완전성 | 빈 BOM · compositions 없음/미완 · supplier·author(NTIA 최소 요소) · service endpoints · `service.data.flow` enum |
| spdx (25) | 25 | SPDX 2.2/2.3 | 문서 머리(`CC0-1.0`·namespace `#` 금지·created UTC) · SPDXID 형식/중복/누락 · 패키지 name·downloadLocation·licenseConcluded/Declared 식 · checksum 알고리즘·길이·약함 · externalRefs purl · relationship type·ref·DESCRIBES |
| 확인 (hold) | 2 | 판정하지 않음 | CycloneDX XML·SPDX tag-value · SPDX 3.x JSON-LD → **보류**로 남긴다(통과로 바꾸지 않는다) |

**자동 수정 18종** — 사실을 지어내지 않고 기계적으로 정해지는 것만 새 폴더에 씁니다:
`$schema`·`bomFormat`·`version` 보충, 빠진/빈 bom-ref 생성, 공백 제거, purl type 소문자·qualifier 정렬,
license.id 대소문자·폐기 id 교체(예외가 붙은 id 는 expression 으로 전환), expression 의 폐기 id 교체,
해시 alg 정본 이름·소문자, 자기 참조·중복 간선 제거, purl/name@version 별칭 참조를 bom-ref 로.
**없는 timestamp·supplier·license·해시는 지어내지 않습니다.** 원본은 건드리지 않고 `--out` 이 이미 있으면 거부합니다.

## 실측 — 공개 SBOM 496개 (2026-12-30, 원문은 저장소에 넣지 않음)

코퍼스(각각 다른 라이선스라 저장소에 넣지 않습니다):
[CycloneDX/bom-examples](https://github.com/CycloneDX/bom-examples)(CC0-1.0) ·
[CycloneDX/cyclonedx-core-java](https://github.com/CycloneDX/cyclonedx-core-java) 테스트 BOM(Apache-2.0) ·
[spdx/spdx-examples](https://github.com/spdx/spdx-examples)(GPL-3.0, 읽기만).

| 코퍼스 | 파일 | 파싱 | 무엇이 걸렸나 | 판정 | 속도 |
|---|---|---|---|---|---|
| bom-examples | 66 (1.2·1.3·1.4·1.6·1.7) | 66/66 | 컴포넌트 **11,955** · 간선 14,615 · 취약점 112 · 막음 8 · 주의 8,352 · 참고 21,852 · 규칙 40종 | 주의 65 · 보류 1 | 14.9ms/파일 |
| core-java 테스트 BOM | 386 | 386/386 | 막음 202 · 주의 2,582 · 참고 1,598 · 규칙 66종 | 보류 149 · 주의 237 | 0.09ms/파일 |
| spdx-examples | 44 (SPDX 2.x 18 · 3.0 26) | 44/44 | 패키지 50 · SPDX 3.0 26개는 확인(hold) · 막음 0 · 주의 13 · 참고 50 | 통과 11 · 주의 7 · 보류 26 | 0.2ms/파일 |

- **bom-examples 상위 규칙**: `complete-supplier-missing` 11,947 · **`hash-alg-weak` 6,882**(공개 SBOM 이 아직 SHA-1·MD5 를 쓴다) ·
  `complete-author-missing` 5,928 · `dep-unreachable` 2,880 · `lic-name-only` 470 · `lic-multiple-choices` 432 · `comp-duplicate` 413 · `lic-missing` 277.
- **이름표(core-java `valid-*` 225 / `invalid-*` 140)**: `invalid-*` 중 우리가 막음 **135/140 = 96.4%**.
  놓친 5개는 전부 1.7 전용 규칙이다 — `invalid-citations-1.7` · `invalid-component-external-version-and-range` ·
  `invalid-component-versionRange-non-external-{explicit,implicit}` · `invalid-metadata-distribution-1.7` (한계 절 참고).
  `valid-*` 중 막음 6개(2.7%)는 모두 **그래프 참조가 문서 밖 개체를 가리키는** 경우다 —
  `valid-compositions-1.3/1.4/1.5`(acme-application-1.0) · `valid-saasbom-1.5/1.6/1.7`(ms-1.example.com 등).

## 독립 도구 대조 (`tools/crosscheck.py`, 2026-12-30)

| 대조 | 도구 | 결과 |
|---|---|---|
| CycloneDX 공식 스키마(draft-07, format 검사 포함) | `jsonschema` 4.26 + 공식 `bom-1.2..1.7`·`spdx`·`jsf-0.82`·`cryptography-defs` 스키마 | 451개 평가(1개는 `${specVersion}` 템플릿) · 공식 통과 298 · 거부 153 · **우리와 일치 427/451 = 94.68%** · 우리가 막은 공식-통과 10(전부 끊긴 그래프 참조) · 우리가 놓친 공식-거부 14(서명 픽스처 9 + 1.7 전용 5) |
| 같은 451개 | `cyclonedx-python-lib` 11.14.0 `JsonStrictValidator` | 공식 스키마와 **451/451 일치(100%)** · 우리와 일치 427/451(94.68%, 같음) |
| purl 3,226개(중복 제거, 총 12,021회) | `packageurl-python` 0.17.6 | 양쪽 파싱 성공 **3,226/3,226** · type·namespace·name·version·qualifiers·subpath **3,226/3,226 필드 일치(100.0%)** · 우리 단독 거부 0 |
| 라이선스 식 25개 · id 31개 | `license-expression` 30.4.4 | LicenseRef 없는 식 **19/19 일치** · LicenseRef 6개는 문법 6/6 일치(라이브러리 `validate=True` 는 미등록 LicenseRef 를 거부 — SPDX 는 허용) · id **31/31 일치** |
| SPDX 2.x 문서 18개 | `spdx-tools` 0.8.5 | 파싱 18/18 · **패키지 수 18/18 일치** · relationship 수 6/18 일치(spdx-tools 는 역관계·파일 관계를 만들어 넣는다) · 문서 검증 통과 16/18 vs 우리 막음 0 → 일치 16/18 (차이 2: `filesAnalyzed=false` 인데 files/licenseInfoFromFiles 가 있는 경우 — 우리 규칙 없음) |

공식 `valid-*` 5개(`valid-signatures-1.4/1.5/1.6`, `valid-attestation-1.6`, `valid-standard-1.6`)와 1.7 의 4개는
`jsf-0.82` 스키마의 `oneOf` 모호함 때문에 **두 독립 검증기 모두 거부**합니다(우리는 통과). 이는 픽스처/스키마 쪽
사정이라서 대조표에 그대로 적었습니다.

## 예제 before → after (`examples/before` → `examples/after`)

**before**: CycloneDX 1.6 `bom.json`(컴포넌트 11) + SPDX-2.1 `sbom.spdx.json`(패키지 4)
→ **0/100 보류** (막음 31 · 주의 49 · 참고 42 · 규칙 91종 · 지적 122건)

- 문서: 중복 키 `bomFormat` · `serialNumber` 형식 · `version: 0` · `$schema` 1.5↔1.6 · 1.6 에 없는 `citations` · 모르는 필드 `componets`
- 신원: `pkg:NPM/express@4.17.1`(type 대문자) · `pkg:npm/legacy-utils@0.9.0#../../etc`(subpath 탈출) · `pkg:npm/ghost pkg@1.0.0`(공백) · purl↔version/name 불일치 · CPE 2.2 형식 · swid 빈 객체 · 자격증명 URL(`svc:hunter2@`)
- 라이선스: `id`+`name` 동시(MIT) · `mit` 소문자 · `GPL-3.0` 폐기 · `GPL-2.0+ OR MIT` 폐기 식 · `NOASSERTION` 은 참고 · AGPL 네트워크 카피레프트
- 해시: `Streebog-256`(1.6 에 없음) · `sha256` 표기 · SHA-1/MD5 · 6자 해시 · `zz`(비16진수)
- 그래프: 자기 참조 lodash · ghost↔legacy-utils 순환 · 끊긴 dependsOn(`not-there@1.0.0`) · purl 별칭 참조(`lodash@4.17.21`) · 중복 항목/간선
- VEX: id 없는 취약점 · 중복 CVE · affects 없음 · state `wat` · justification `because` · CVSSv31 인데 `AV:` 로 시작 · method `BOGUS`
- SPDX: 2.1 · `CC-BY-4.0` · namespace 에 `#` · created `+09:00` · creator 형식 · SPDXID 중복/누락 · `MIT/Apache-2.0` · `CONTAINS_X` 관계

**after** → **100/100 통과** (막음 0 · 주의 0 · 참고 1 — `DESCRIBES` 대상 2개)
비교: **해결 90종(지적 121건) · 새로 생김 0**.

**자동 수정(fix)** 은 before 에 17건을 적용합니다 → 막음 31→28, 주의 49→35, 해결 17종(지적 21건), 새로 생김 1종(8건:
뿌리 bom-ref 가 생기면서 닿지 않는 컴포넌트가 드러남). 사람이 고쳐야 하는 것은 그대로 남습니다 — 지어내지 않습니다.

## 한계 (판정하지 않는 것)

- **XML·SPDX tag-value·SPDX 3.x JSON-LD** 는 읽지 않습니다 — 통과가 아니라 `확인(hold)`(exit 2)으로 남깁니다.
- **CVE 조회·OSV 매칭 없음**(네트워크를 쓰지 않습니다). 라이선스의 법률 해석도 아닙니다 — 갈래(copyleft 등) 표시만.
- 파일의 실제 해시를 다시 계산하지 않습니다(문서 안 값을 검사만). 서명(JSF)·attestation 은 보지 않습니다.
- CycloneDX **1.2~1.6 의 일부 깊은 객체**(pedigree·evidence·formulation 내부)는 보지 않습니다.
  1.7 전용 규칙(`citations`, `component.versionRange`, `metadata.distributionConstraints`)은 아직 없습니다 —
  이름표 invalid 5개를 놓친 이유입니다.
- SPDX 2.x 의 `filesAnalyzed`↔`files`/`licenseInfoFromFiles` 정합성은 보지 않습니다(spdx-tools 검증이 잡는 2건).
- SPDX relationship 수는 **명시된 `relationships` 배열만** 셉니다(spdx-tools 는 역관계를 만들어 넣음).
- `hash-alg-weak`·`complete-supplier-missing` 같은 정책 규칙은 공개 SBOM 에서 수천 건이 걸립니다 — 공식 스키마와는
  무관한 품질 지적이므로 대조표의 "일치" 는 **막음(block) 없음 ↔ 공식 스키마 통과** 로만 셌습니다.

## 설치·사용

```bash
cd day-44-sbom-guard
pip install -e ".[dev]"          # mcp, pytest (+ 대조용 선택: jsonschema·cyclonedx-python-lib·packageurl-python·license-expression·spdx-tools)
sbom-guard catalog                # 규칙 146종
sbom-guard check examples/before  # 0/100 · 보류 (exit 2)
sbom-guard check examples/after   # 100/100 · 통과 (exit 0)
sbom-guard check examples/before --areas --docs --grouped
sbom-guard file examples/before/cyclonedx/bom.json
sbom-guard graph examples/before  # 순환·끊긴 참조·닿지 않음
sbom-guard licenses examples/before        # 라이선스 id·갈래
sbom-guard completeness examples/before    # 버전·식별자·해시·라이선스·공급자·작성자·그래프 비율
sbom-guard fix examples/before --out /tmp/sbom-fixed   # 새 폴더에만, 원본 불변
sbom-guard compare examples/before examples/after
sbom-guard diff examples/before examples/after         # 릴리스 전후 컴포넌트·간선·취약점
sbom-guard purl "pkg:npm/%40angular/animation@12.3.1?b=2&a=1"
sbom-guard expr "GPL-2.0+ OR MIT"
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"sbom-guard": {
  "command": "python", "args": ["-m", "sbom_guard.server"],
  "env": {"SBOM_GUARD_DIR": "/path/to/sbom-bundle"}}}}
```

### MCP 서버 (26 툴)

불러오기 — `reset` · `load_bundle` · `load_document`
보기 — `list_documents` · `stats` · `components_report` · `dependency_graph` · `license_report` · `completeness_report` · `vex_report` · `hash_report` · `doc_report`
채점 — `audit` · `release_gate` · `findings` · `audit_file` · `compare_bundles` · `compare_audits` · `plan_fixes` · `write_fixed` · `diff_sboms`
한 조각 — `check_purl` · `check_spdx_expression`
카탈로그 — `rule_catalog` · `explain_rule` · `overview`

`SBOM_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 밖으로 나가지 않습니다. 네트워크 없음 · 실행 없음 · 원본 불변.

## 테스트

```bash
python -m pytest                  # 324 passed, 2 skipped (선택 라이브러리 없을 때)
PYTHONPATH=<선택 deps> python -m pytest   # 326 passed
```

구성: 규칙 배터리 148(규칙 146종 1:1 트리거 + 케이스 누락 확인 + 기본 문서 깨끗함) ·
purl 23 · spdx_expr 46 · hash 13 · cpe 9 · graph 10 · lint_cdx 18 · lint_spdx 12 · fix 6 · diff 8 ·
cli 13 · examples 4 · server 10(in-memory + **stdio 서브프로세스**) · tools 6.
`git archive` 로 뽑은 클린 트리에서도 같은 결과입니다.

## 파일 구조

```
day-44-sbom-guard/
├── sbom_guard/
│   ├── rule_defs.py      규칙 146종 + 버전별 최상위 필드
│   ├── jsonload.py       JSON 중복 키 찾기
│   ├── sbom.py           문서 판별·묶음 적재
│   ├── purl.py           Package URL 파서
│   ├── cpe.py            CPE 2.3 검사
│   ├── spdx_expr.py      SPDX 라이선스 식 파서(OR 의무 계산·교체)
│   ├── spdx_data.py      SPDX License List 745 id·예외 86·폐기 교체표 32 (생성 데이터)
│   ├── hashes.py         해시 알고리즘·길이(버전별)
│   ├── graph.py          의존성 그래프(순환·깊이·별칭)
│   ├── lint_cdx.py       CycloneDX 규칙
│   ├── lint_spdx.py      SPDX 규칙
│   ├── lint.py           문서 → Finding
│   ├── audit.py          점수·판정·통계·비교
│   ├── fix.py            자동 수정(새 폴더만)
│   ├── diff.py           릴리스 전후 diff
│   ├── report.py · cli.py · server.py
├── tests/                14 파일 · 326 테스트
├── tools/                corpus_probe.py · crosscheck.py
├── examples/             before/ · after/ · README.md
├── work/                 corpus-report.json · crosscheck.json (실측 결과)
├── reels/                build_reels.py · build_audio.py · verify.py
├── reels-day44.mp4 · reels-day44-poster.png · instagram-caption.md
└── README.md · pyproject.toml
```

## 데이터 출처

- [CycloneDX/skills](https://github.com/CycloneDX/skills) — Apache-2.0. 스키마(1.6/1.7)의 enum·버전 차이는 이 스킬의 references 를 근거로 했다.
- [voni1004-png/sbom-gate-mcp](https://github.com/voni1004-png/sbom-gate-mcp) — MIT. 게이트 점수·판정·라이선스 식 정책·릴리스 diff 태도.
- [spdx/license-list-data](https://github.com/spdx/license-list-data) — SPDX License List(2026-12 기준, 745 id·86 예외)를 `sbom_guard/spdx_data.py` 에 표로 옮겼다(판정용 데이터).
- 실측 코퍼스는 각 저장소의 라이선스(CC0-1.0 · Apache-2.0 · GPL-3.0)를 따르며 **저장소에 넣지 않았다**.
