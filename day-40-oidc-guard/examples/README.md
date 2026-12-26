# examples — before(0/100 보류) → after(100/100 통과)

같은 IdP(`https://id.example.test`)를 두 벌로 둡니다. 토큰은 모두 예제용으로 만든 **합성 토큰**이고,
`expected.json` 의 `now` 는 `1797724800`(2026-12-20T00:00:00Z)로 고정해 판정이 매번 같습니다.

| 파일 | 무엇 |
|---|---|
| `openid-configuration.json` | OIDC discovery 문서 (issuer·endpoint·PKCE·response_types·서명 alg) |
| `jwks.json` | 서명 검증용 공개 키 집합 |
| `protected-resource.json` | RFC 9728 보호 리소스 메타데이터 (MCP endpoint) |
| `id_token.jwt` · `access_token.jwt` | 검사할 토큰 두 개 (ID 토큰 · `at+jwt` 액세스 토큰) |
| `expected.json` | 검증 기준 — 기대 issuer·audience·client_id·허용 alg·leeway·now·nonce·required_scopes·resource |

## before 가 일부러 가진 문제 (규칙 64종 · 막음 27 · 주의 28 · 참고 10)

- discovery — issuer 끝 슬래시(조회 URL 과 불일치) · http endpoint 8개 · PKCE `["plain","RS256"]`(S256 없음) ·
  implicit response_types · grant_types 없음(기본값이 implicit 포함) · ID 토큰 서명에 `none`·HS256·ML-DSA-44 ·
  scopes 에 openid 없음 · subject_types 없음 · token 인증 방식에 `none`·모르는 이름 · RFC 9207 iss 파라미터 없음 …
- JWKS — 공개 JWKS 에 **개인키 재료**(d·p·q·dp·dq·qi) · 대칭키(oct) · 1024비트 RSA ·
  같은 kid 중복 · alg/kty 불일치 · kid 없음 · 만료됐고 키와 다른 x5c 인증서 · 같은 키 재료 중복
- 토큰 — ID 토큰은 HS256 비밀 `secret`(단어장에서 크랙됨) · exp 지남 · iss 슬래시 불일치 ·
  `email_verified: "true"`(문자열) · typ 없음 / 액세스 토큰은 `jku` 헤더 · 1024비트 키 ·
  다른 audience · `sub: 42`(숫자) · scope 없음(profile 필요)
- 기준 — issuer 끝 슬래시 · 허용 alg 에 HS256 · leeway 600초 · 최대 수명 200,000초
- 보호 리소스 — http resource · 주소 불일치 · http 인가 서버 · `bearer_methods_supported: ["query"]` · 스코프 없음

## 실행

```bash
cd day-40-oidc-guard
python -m oidc_guard.cli check examples/before --grouped --limit 40   # 0/100 · 보류
python -m oidc_guard.cli check examples/after                         # 100/100 · 통과 (참고 4)
python -m oidc_guard.cli check examples/after --tokens --jwks --discovery --plan --verification

# 자동 수정본을 새 파일로 (원본 불변)
python -m oidc_guard.cli fix examples/before/openid-configuration.json --out /tmp/discovery.json
python -m oidc_guard.cli fix examples/before/jwks.json --out /tmp/jwks.json
```

자동 수정만 적용하면 discovery 는 **15종 해결**(막음 8→3), JWKS 는 **3종 해결**(막음 8→4)입니다.
남는 것 — S256 지원 확인 · issuer 정리 · subject_types · iss 파라미터 · 1024비트 키 교체 · 중복 kid ·
토큰 재발급 — 은 발급자·사람 몫입니다. `after/` 는 그 사람 몫까지 정리한 최종 모습입니다.
