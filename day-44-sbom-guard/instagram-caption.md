# Day 44 인스타그램 캡션 — sbom-guard

- 영상: `reels-day44.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15.1 LUFS 부근 · 피크 -3.2 dBTP · faststart)
- 커버: `reels-day44-poster.png`
- 해시태그·본문에 학교명 없음

## 복사용 본문

```text
컴포넌트 다 있죠? 그래프가 끊겼다 🔥

SBOM 은 필드 목록이 아니라 그래프입니다.

dependsOn: "lodash@4.17.21" ← bom-ref 가 아니라 purl·이름 별칭
→ 그래프가 안 이어짐 (dep-alias-ref)

pkg:npm/legacy-utils@0.9.0#../../etc
→ purl subpath 탈출 = 막음

{"id":"MIT","name":"MIT License"} ← license oneOf 위반
→ id 와 name 둘 다 있으면 안 된다 (lic-both-id-and-name)

CVSSv31 vector: AV:N/AC:L… ← CVSS:3.1/ 접두가 빠졌다
→ not_affected 인데 justification 도 없다

Day 44 · sbom-guard — SBOM(CycloneDX·SPDX)을 내보내기 전에 읽는 MCP
(읽기 전용 · 네트워크 없음 · 실행 없음 · 런타임 의존성 mcp 뿐)

무엇을 보나 — 규칙 146종 (9영역)
· 문서 머리 17 (중복 키 · serialNumber UUID v4 · $schema↔specVersion · 버전별 최상위 필드)
· metadata 12 (timestamp RFC3339 UTC · tools · 뿌리 metadata.component bom-ref · lifecycle)
· 컴포넌트·신원 27 (type·scope·extref enum · purl 직접 파서 · CPE 2.3 13칸 · URL 자격증명 · swid)
· 의존성 그래프 14 (끊긴 ref · 순환 · 자기 참조 · 별칭 참조 자동수정 · 닿지 않음 · 12단 초과)
· 라이선스 22 (SPDX 식 직접 파서 · OR 가지 중 permissive 면 copyleft 아님 · 폐기 id 32개 교체표 · 1.7 통합 배열)
· 해시 10 (버전별 enum — Streebog 는 1.7 · SHA-1/MD5 약함 · 길이·16진수)
· VEX 11 (analysis.state·justification · CVSS method 별 vector 접두 · affects ref)
· 완전성 8 (compositions aggregate · supplier·author · service.data.flow)
· SPDX 2.2/2.3 문서 25 (CC0-1.0 · namespace # 금지 · SPDXID · DESCRIBES · checksum · purl externalRef)
· 확인(hold) 2 — XML·tag-value·SPDX 3.x 는 판정하지 않고 보류로 남김

점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류(exit 2)

실측 (2026-12-30, 원문은 저장소에 넣지 않음)
· 공개 SBOM 496개 — bom-examples 66 · core-java 386 · spdx-examples 44
· 파싱 실패 0 · 컴포넌트 11,955 · 간선 14,615 · 취약점 112
· SHA-1·MD5 해시 6,882개 — 공개 SBOM 이 아직 옛 해시를 쓴다
· supplier 없음 11,947 · author 없음 5,928 · 뿌리에서 닿지 않음 2,880 · 이름만 license 470
· invalid 이름표 140개 중 막음 135개 (96.4%) · valid 225개 중 막음 6개(끊긴 그래프 참조)

독립 도구 대조
· 공식 스키마(jsonschema, format 검사 포함) 451개 평가 → 일치 427/451 (94.68%)
· cyclonedx-python-lib: 공식 스키마와 451/451 일치(100%) · 우리와 427/451
· purl 3,226/3,226 필드 일치 (100.0%) · 라이선스 식 19/19 · license id 31/31
· spdx-tools: 파싱 18/18 · 패키지 수 18/18 일치
· 차이 24 = 끊긴 그래프 참조 10 · 서명 픽스처 9(jsf oneOf) · 1.7 전용 5 — 그대로 적었다

before → after
· before 0/100 보류 (막음 31·주의 49·참고 42, 규칙 91종·지적 122건)
· after 100/100 통과 (참고 1건 — DESCRIBES 대상 2개)
· 해결 90종(121건) · 새로 생김 0
· 자동 수정 17건: $schema · bom-ref 생성 · purl 소문자/정렬 · 폐기 id · 해시 표기 · 자기 참조/중복 간선 · 별칭 참조
  → 막음 31→28 · 주의 49→35 · 해결 17종(21건) · 새로 생김 1종(8건: dep-unreachable — 고침이 아니라 드러남)

판정하지 않는 것
· XML·tag-value·SPDX 3.x 는 통과가 아니라 확인(hold)
· CVE 조회·OSV 매칭 없음(네트워크 없음) · 해시를 다시 계산하지 않음(문서 값을 검사)
· 서명(JSF)·attestation 은 보지 않음 · 1.7 전용 규칙(citations·versionRange·distribution)은 아직 없음
· 법률 해석이 아니다 — copyleft 갈래 표시만

SBOM 은 내보내는 순간 남에게 가는 약속입니다.
모르는 것은 통과로 바꾸지 않습니다.

#1일1스킬 #SBOM #CycloneDX #SPDX #공급망보안 #소프트웨어공급망 #MCP #ModelContextProtocol #개발자 #보안 #오픈소스 #개발도구 #프로그래밍 #코딩 #데브옵스 #DevSecOps #1일1스킬Day44
```

## 업로드 체크리스트

- [ ] `reels-day44.mp4` 업로드 (20.5초 · 1080×1920 · 커버는 `reels-day44-poster.png`)
- [ ] 캡션 붙여넣기 — 학교명·학교 해시태그 없음 확인
- [ ] 공개 범위 확인
