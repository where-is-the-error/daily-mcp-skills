# oidc-guard — OIDC discovery·JWKS·JWT 를 믿기 전에, 로그인 붙이기 전에 읽는 MCP

> **Day 40** · [pipeworx-io/mcp-jwt](https://github.com/pipeworx-io/mcp-jwt) × [NovaCode37/claude-security-skills `jwt-inspector` 스킬](https://github.com/NovaCode37/claude-security-skills/tree/main/skills/jwt-inspector)

JWT 를 **읽는 것**(디코딩)은 **검증**이 아닙니다. `decoded ≠ verified`.
토큰 안의 `iss` 를 발급자라고 믿으면 안 되고, `alg: none` 이나 `jku` 헤더 하나면 누구나 토큰을 바꿔치기해
넣을 수 있으며, 공개 JWKS 에 개인키 `d` 가 실리면 서명이 통째로 새고, HS256 토큰이 RSA JWKS 를 만나면
공개키를 비밀로 읽는 알고리즘 혼동이 됩니다. 그리고 토큰이 유효한지는 토큰의 클레임과 **토큰 밖의 기준**
(기대한 issuer·audience·허용 alg·leeway·nonce)을 같이 봐야 정해집니다.

oidc-guard 는 OIDC 한 묶음 — `/.well-known/openid-configuration` 문서 · JWKS · JWT 들 · RFC 9728 보호 리소스
메타데이터 · 검증 기준 — 을 **네트워크 없이** 읽어, 서명을 확인하고 클레임을 판정하고, 발급자 설정이
말이 되는지 규칙 **180종**으로 점수·판정(통과/주의/보류)을 냅니다. 확인하지 못한 토큰은 통과가 아니라
**확인(hold)** 으로 남겨 수락하지 않습니다. 고칠 수 있는 것은 discovery·JWKS 의 **새 파일에만** 쓰고
다시 읽어 채점합니다. 토큰은 서명을 다시 만들 수 없으니 고치지 않습니다 — 발급자 몫입니다.

```
$ oidc-guard check examples/before --limit 8
discovery: issuer https://id.example.test/ · endpoint 10개 · PKCE ['plain', 'RS256'] · JWKS: 키 6개 (EC 1 · RSA 4 · oct 1) · 토큰 2개 (access_token, id_token) · protected-resource: resource http://mcp.example.test/mcp · 인가 서버 1개
점수 0/100 · 판정 보류 (막음 27 · 주의 28 · 참고 10 · 확인 0)
  [claim-aud-mismatch] 토큰 aud='https://other.example.test' · 기대 ['client-123', 'https://api.example.test'] (access_token)
  [claim-iss-mismatch] 토큰 'https://id.example.test' ≠ 기대 'https://id.example.test/' (끝 슬래시만 다르다) (id_token)
  [claim-sub-type] sub=42 (access_token)
  [disc-authz-endpoint-not-https] authorization_endpoint=http://id.example.test/authorize (discovery)
  [disc-idtoken-alg-none] ['none', 'HS256', 'RS256', 'ML-DSA-44'] (discovery)
  [disc-issuer-mismatch-source] 문서 'https://id.example.test/' ≠ 조회 URL 기준 'https://id.example.test' (discovery)
  [disc-pkce-no-s256] ['plain', 'RS256'] (discovery)
  [disc-registration-endpoint-not-https] http://id.example.test/register (discovery)
  … 외 58건

$ oidc-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 4 · 확인 0)
```

(점수는 `100 − 막음×25 − 주의×8`, 0 아래로 안 내려갑니다. `before` 는 막음 27건이라 0/100 입니다.)

## 원본 2개 (실제 공개 저장소, 2026-12-26 확인)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [pipeworx-io/mcp-jwt](https://github.com/pipeworx-io/mcp-jwt) (MCP 서버, Node 진입점 + 게이트웨이 `decode_jwt`) | MIT | 0 | 2026-11-09 | **keyless·offline 디코딩** — 서명 키 없이 헤더·페이로드를 읽고 표준 클레임(`iss`·`sub`·`aud`·`exp/iat/nbf` 를 ISO 시각으로)과 만료 여부를 정리한다 → `token_report`·`decode`. **"디코딩했지 검증한 게 아니다"를 결과에 박아 둔다** → `decoded ≠ verified` 를 보고서·CLI·캡션에 그대로. **키가 없으면 확인하지 못한 것**이라 통과로 말하지 않는다 → `sig-no-key`/확인(hold), 기준(`expected`) 없이는 토큰을 수락하지 않는다(`policy-expected-missing`). |
| [NovaCode37/claude-security-skills `jwt-inspector` 스킬](https://github.com/NovaCode37/claude-security-skills/tree/main/skills/jwt-inspector) (SKILL.md + 표준 라이브러리만 쓰는 `inspector.py`) | MIT | 14 | 2026-12-11 | **감사 기준** — `alg=none`(치명) · 대칭 HS* 와 HS/RS 혼동 · 만료 없음/과도한 수명 · 미래의 `iat` · `kid` 경로·URL 주입(`..`·`\\`·`://`·`/` 시작) · `jku`/`x5u` 키 URL · 표준 클레임 누락 → 규칙 180종의 `hdr-*`·`sig-hmac-*` 절반과 **기본 단어장** 오프라인 HMAC 대조(`sig-hmac-cracked`·`sig-hmac-not-in-wordlist`). **심각도와 "허용된 목적으로만, 디코딩 결과를 믿지 말 것"** → 심각도 4단계(막음·주의·참고·확인)·`explain_rule` 의 근거·`decode` 결과의 경고 문구. |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(라이선스 표기만). JWT 읽기, JWKS 파싱·키 매칭, 서명 검증
(RS·PS·ES·EdDSA·HS), 클레임 판정, discovery 규칙 51종, 고치기, 보고서를 직접 구현했습니다. 런타임
의존성은 `mcp` 와 `cryptography` 뿐입니다(`pytest`·`pyjwt` 는 개발·대조용).

## 무엇을 재는가 — 규칙 180종 (막음 73 · 주의 73 · 참고 25 · 확인 9)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 문법·구조 `parse` | 13 | 빈 토큰 · 3칸 아님 · JWE 5칸(확인) · `Bearer ` 접두사 · 공백·비ASCII · base64url `=` 패딩 · **중복 JSON 키(마지막이 이김 — JWT 스머글링 · 막음)** · 서명 칸 비었음 · 8KB 초과 |
| 헤더 `header` | 21 | **`alg: none`(막음)** · alg 없음/문자열 아님 · 모르는 alg · HS* 대칭 · **HS* + 비대칭 JWKS(HS/RS 혼동 · 막음)** · alg↔키 alg 불일치 · typ 없음/이상 · **kid `../` 경로 주입(막음)** · kid 가 JWKS 에 없음(확인) · **`jku`·`x5u`·`jwk`(막음)** · `crit` · `b64:false` |
| 클레임 `claims` | 36 | **exp 없음·지남(막음)** · exp 타입/밀리초 · 수명 초과 · iat 미래·exp 이후 · nbf 아직/exp 이후 · **iss 없음·불일치(막음)** · sub 타입/255자 · **aud 없음·불일치(막음)** · aud 여럿+azp 없음 · azp 불일치 · nonce 없음/불일치 · jti 없음 · auth_time 없음·오래됨 · scope 없음/타입 · email_verified 문자열·false · groups 200+ · 시각 범위 밖 |
| 서명·검증 `signature` | 14 | 서명 통과 · **실패(막음)** · 키 없음(확인) · 허용 alg 밖 · **미지원 alg(확인)** · RSA <2048 · e<65537 · 비NIST 곡선 · `use: enc` 키 · key_ops verify 없음 · **HS 비밀 단어장 크랙(막음)** · HS 비밀 없음(확인) · kid 없이 후보 여럿(확인) |
| JWKS 키 `jwks` | 24 | keys 비었음/객체 아님 · kty 없음/모름 · **공개 JWKS 에 oct 대칭키(막음)** · **개인키 재료 `d`·`p`·`q`…(막음)** · kid 없음/중복(막음) · 파라미터 없음 · **RSA <2048(막음)** · 비NIST 곡선 · use/alg 모름 · **alg↔kty 불일치(막음)** · x5c 깨짐/만료(막음)/유효 전/**인증서↔JWK 불일치(막음)** · 서명용 키 없음 · 같은 재료 중복 · key_ops 모름 |
| discovery `discovery` | 51 | **issuer≠조회 URL(막음)** · issuer http/끝 슬래시/query · jwks_uri 없음/http/다른 origin · authz·token·userinfo http · **PKCE 없음·S256 없음(막음)** · plain · `code_challenge_methods_supported` 에 alg 이름(PayPal 형) · **implicit response_types·grant(막음)** · grant_types 없음(기본값이 implicit) · password grant · **ID 토큰 `none` 서명(막음)** · HS 서명 · 모르는 alg(ML-DSA·Ed25519) · subject_types 없음 · openid 없음 · **`none` 인증 + PKCE 없음(막음)** · RFC 9207 iss 파라미터 없음 · DPoP·mTLS 바인딩 |
| MCP 리소스 `mcp` | 9 | **resource 없음/http/기대 endpoint 불일치(막음)** · **authorization_servers 없음/http(막음)** · discovery issuer 와 불일치 · bearer_methods 에 header 없음 · scopes_supported 없음 |
| 검증 기준 `policy` | 12 | **기준 없음(확인)** · issuer 없음(확인)·http·끝 슬래시 · **audience 없음(확인)** · 허용 alg 목록 없음 · **허용 alg 에 none·HS*(주의)** · leeway >300s/음수 · 최대 수명 >24h · now 없음 · **필요한 scope 없음(막음)** |

막음이나 확인이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
카탈로그 밖·묶음 밖·확인 못 한 키는 통과로 바꾸지 않습니다.

## OIDC 를 읽는다 — 어떻게

- **JWT** — `Bearer ` 접두사·공백·비ASCII·`=` 패딩을 흔적으로 남기고, base64url 을 엄격히 풀고(길이 %4=1 거부),
  JSON 을 `object_pairs_hook` 으로 읽어 **중복 키**를 잡습니다(마지막 값이 이기되 앞의 것을 표시). 5칸은 JWE 로 보고
  복호화하지 않습니다(확인).
- **JWKS** — RSA `n/e` 로 비트 수·공개지수를, EC `x/y` 로 곡선을 직접 재고(secp256k1 도 읽되 NIST 밖으로 표시),
  OKP(Ed25519·Ed448·X25519·X448)를 구분하며, `x5c` 는 cryptography 로 인증서를 열어 **유효기간과 공개키가
  JWK 와 같은지**를 봅니다. 개인키 재료(`d`·`p`·`q`·`dp`·`dq`·`qi`·`oth`·`k`)는 **이름만** 보고 값은 읽지 않습니다.
- **키 고르기** — `kid` 가 있으면 `kid` 로만(없으면 확인), 없으면 alg 의 `kty` 와 `use: sig` 로. 후보가 여럿이면
  고르지 않고 **확인(hold)**, `use: enc` 뿐이면 그 키로 확인하고 `sig-key-use-enc` 로 표시합니다.
- **서명** — RS256/384/512(PKCS#1 v1.5) · PS256/384/512(PSS, salt=해시 길이) · ES256/384/512(JWS raw r‖s → DER) ·
  EdDSA · HS256/384/512(제공한 비밀, 없으면 기본 단어장 43개로 오프라인 대조). 이 도구가 모르는 alg(ES256K,
  ML-DSA)는 **확인(hold)** 입니다.
- **클레임** — `exp·nbf·iat·iss·aud` 판정은 **PyJWT 2.x 와 같은 규칙**입니다(`exp <= now − leeway` 만료,
  `nbf/iat > now + leeway` 거부, `int()` 로 읽히는 문자열·실수는 읽음, aud 문자열/배열 교집합, iss 문자열 정확 비교).
  그 밖에 `azp`(OIDC Core 3.1.3.7) · `nonce` · `max_age`/`auth_time` · `scope` · `email_verified` 를 봅니다.
  종류(kind)는 `typ: at+jwt` → 액세스 토큰, `nonce`/`auth_time`/`email` 또는 파일 이름 → ID 토큰으로 정합니다.
- **discovery** — 조회한 URL(`source_url`)에서 `/.well-known/openid-configuration` 을 뺀 값과 문서의 `issuer` 가
  문자 하나까지 같은지(OIDC Discovery 1.0 §4.3), endpoint 의 https·절대 URL·origin, PKCE·response_types·grant_types·
  ID 토큰 서명 목록, `none` 인증 + PKCE 없음, RFC 9207 `iss` 파라미터, DPoP·mTLS 바인딩.
- **기준(expected)** — 기대 issuer·audience·client_id·허용 alg·leeway·최대 수명·now·nonce·max_age·필요 scope·resource·
  discovery_url 을 토큰 **밖**에서 줍니다. 토큰의 `iss` 를 기준으로 삼지 않습니다.

## 실측 (2026-12-26 KST, 원문은 저장소에 넣지 않음)

**공개 코퍼스** (`tools/corpus_probe.py` — 41개 issuer URL 의 `/.well-known/openid-configuration` 과 `jwks_uri` 를 GET 해 분석만):

| 대상 | 수 | 결과 |
|---|---:|---|
| issuer URL 조회 | **41** | 응답 200·문서 41 (내용 고유 **40** — `login.yahoo.com`→`api.login.yahoo.com` 중복 1쌍) · JWKS 41 · 키 **184** (RSA 143 · EC 38 · OKP 3) · x5c 인증서 **71** |
| 판정 (discovery+JWKS) | 41 | **보류 31 · 주의 8 · 통과 2** — 통과는 `mcp.linear.app` · `auth.openai.com` |
| 문서 상위 | | `disc-iss-param-missing` **31** · `disc-response-implicit` **27** · `disc-scopes-no-offline` 22 · `disc-subject-public-only` 22 · `disc-grant-types-missing` **17** · `disc-pkce-missing` **14** · `disc-token-auth-none` 11 · `disc-registration-open` 10 · `disc-pkce-plain` 9 · `disc-issuer-mismatch-source` **9** · `disc-idtoken-alg-hs` 8 · `disc-jwks-uri-cross-origin` 7 · `disc-grant-implicit` 7 · `disc-grant-password` 6 · `disc-issuer-trailing-slash` 5 |
| 눈에 띄는 실물 | | **PKCE 선언 없음 14곳**(Microsoft 5문서·Apple·Slack·LinkedIn·Dropbox·Facebook·login.live·Firefox·GitHub Actions token) · **issuer≠조회 URL 9곳**(Microsoft 멀티테넌트 `{tenantid}` 문서 6·Auth0 끝 슬래시 3) · **PayPal `code_challenge_methods_supported: ["RS256","ES256","S256"]`**(서명 alg 이름을 넣었다) · **casdoor·Heroku `"Ed25519"`/ML-DSA** · Facebook·GitHub Actions token 은 `code` 응답·token endpoint 없음 |
| JWKS 눈에 띄는 실물 | | **x5c 만료 3개**(Atlassian · Red Hat SSO · auth0.auth0.com) · **RSA 1024비트 2개**(`api.login.yahoo.com`) · **같은 kid 1쌍**(casdoor) · 같은 키 재료 3쌍 · **secp256k1**(Telegram `ES256K`) · 개인키 재료·oct 키 0 |

**독립 구현과 대조** (`tools/crosscheck.py` — PyJWT **2.15.1** + PyJWK + cryptography, 2026-12-26):

- **토큰 판정 행렬 — 1,764건 전부 일치(불일치 0)**: 6개 알고리즘(RS256·PS256·ES256·ES384·EdDSA·HS256) ×
  exp(미래·과거·leeway 밖·없음) × nbf(없음·과거·미래) × iat(없음·과거·미래·문자열) × aud(문자열·다른 값·배열 일치·불일치·
  배열 안 비문자열·없음) + iss 4종 + exp 타입 6종(`"숫자"` 문자열·`"soon"`·실수·null·true). 같은 토큰을
  `verify_token` 과 `jwt.decode(…, require=["exp"], leeway=60)` 에 넣어 수락/거부를 맞대어 셌습니다.
- **헤더 1,758/1,758** (`get_unverified_header` 와 alg·kid·typ 일치) · **1바이트 변조 서명 6/6** 양쪽이 거부.
- **JWKS 키 184개** — PyJWK 수락 179 · **필드(kty·kid·alg) 불일치 0 · 비트/곡선 불일치 0**. PyJWK 가 거부한 5개는
  모두 **암호화(enc) 전용 키**(RSA-OAEP·RSA-OAEP-256 ×4, X25519 ×1 — PyJWT 는 JWS 만 봅니다)로, 우리 파서는 읽고
  `use: enc`·X25519 로 분류합니다. x5c 인증서 71개 중 만료 3개를 cryptography 와 같이 판정.

**예제 before → after**: **0/100 보류**(막음 27 · 주의 28 · 참고 10 · 규칙 64종 지적) → **100/100 통과**(막음 0 · 주의 0 ·
참고 4) · **해결 63종**. 자동 수정만 적용하면 discovery 는 **15종 해결**(막음 8→3, 새로 참고 1 — `disc-registration-open`),
JWKS 는 **3종 해결**(막음 8→4; 대칭키를 빼면 HS256 토큰이 비대칭 JWKS 와 만나 `hdr-alg-hs-with-asymmetric-jwks` 가
새로 뜹니다 — 토큰을 다시 발급해야 한다는 경고). 남은 것 — S256 지원 확인·issuer 정리·subject_types·iss 파라미터·
키 교체·중복 kid·토큰 재발급 — 은 발급자·사람 몫입니다.

**테스트**: `pytest` **339 passed** (`rule_battery 185(규칙 180 전부 1:1 + 5) · jwks 27 · oidc_verify 24 · jwtcodec 20 ·
audit_scenarios 20 · fix 19 · report_cli 17 · server 12(in-memory + stdio 서브프로세스) · examples 10 · tools 5`).
`git archive` 클린 트리에서도 339 passed.

## 고치기 — 새 파일에만, 쓰고 다시 잰다

- **discovery**: PKCE 에서 `plain`·다른 값 제거(S256 이 있을 때만 — 없으면 서버가 지원하는지 사람이 확인해야 더합니다) ·
  implicit/hybrid response_types 제거 · `grant_types_supported` 없으면 `["authorization_code"]` · implicit·password 제거 ·
  ID 토큰 서명에서 `none`·HS*·모르는 alg 제거 · `scopes_supported` 에 `openid` 추가 · endpoint `http` → `https`(localhost 제외).
- **JWKS**: **개인키 재료 제거**(키는 폐기·재발급해야 한다고 표시) · 공개 JWKS 에서 **oct 대칭키 제거** ·
  `alg` 가 kty 와 맞지 않거나 모르는 이름이면 `alg` 만 뺀다. 같은 kid·1024비트 키·만료 x5c 는 사람 몫으로 `skipped`.
- **토큰은 고치지 않는다**(서명을 다시 만들 수 없다). 원본 덮어쓰기 거부(`FileExistsError`) · 출력은 `.json` ·
  쓰고 다시 읽어 채점한 뒤 `compare_audits` 로 **해결·새로 생김·남음**을 셉니다.
- `harden_plan` 은 자동/사람을 나누고 · `verification_plan` 은 discovery issuer 대조 → JWKS kid 대조 →
  PyJWKSet 서명 확인 → 만료 경계(±leeway) → aud/azp → PKCE S256 실제 흐름 → RFC 9207 iss → NTP·크기 제한 순서를 만듭니다.
  **이 도구는 그 명령을 실행하지 않습니다.**

## 한계 (판정하지 않는 것)

- **네트워크를 쓰지 않습니다** — discovery URL·JWKS 를 직접 받아 오지 않고, 받아 온 텍스트만 읽습니다.
- **IdP 로그인·실제 인가 코드 흐름을 돌리지 않습니다** — 서버가 정말 PKCE S256 을 받는지, `iss` 파라미터를 보내는지는 판정하지 않습니다.
- 서명은 공개키(JWKS)·제공한 HS 비밀·기본 단어장 43개까지만 확인합니다 — **미지원 alg·kid 가 JWKS 에 없는 토큰은 확인(hold)**, kid 없이 후보가 여럿이면 고르지 않습니다.
- **토큰의 `iss` 를 기준으로 삼지 않습니다** — 기대 issuer·audience 는 토큰 밖(검증 기준)에서 와야 합니다.
- 발급자 서버 설정·키 회전 상태·폐기 목록은 알 수 없고, **JWE 는 복호화하지 않습니다**.
- 단어장에 없다고 강한 비밀은 아닙니다 · `x5c` 체인은 첫 인증서만 봅니다 · discovery 의 `issuer` URL 기준 값은 조회 URL 에서 뺀 것입니다.

## MCP 붙이는 법

```json
{"mcpServers": {"oidc-guard": {
  "command": "python", "args": ["-m", "oidc_guard.server"],
  "env": {"OIDC_GUARD_DIR": "/path/to/oidc-bundle"}}}}
```

`OIDC_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다.

**툴 24개**: `reset` · `load_bundle` · `load_discovery` · `load_jwks` · `load_token` · `load_protected_resource` ·
`set_expected` · `discovery_report` · `jwks_report` · `list_tokens` · `token_report` · `claims_report` · `signature_report` ·
`verify_token` · `crack_hmac` · `audit` · `findings` · `harden_plan` · `write_fixed` · `compare_audits` ·
`verification_plan` · `rule_catalog` · `explain_rule` · `overview`

## 빠른 시작

```bash
cd day-40-oidc-guard
pip install -e ".[dev]"
oidc-guard check examples/before --grouped --limit 40        # 0/100 · 보류 (막음 27)
oidc-guard check examples/after --tokens --jwks --discovery --plan --verification   # 100/100 · 통과
oidc-guard decode "$(cat examples/after/id_token.jwt)"       # 검증 없이 읽기 (decoded ≠ verified)
oidc-guard fix examples/before/openid-configuration.json --out /tmp/discovery.json   # 자동 15종 해결
oidc-guard fix examples/before/jwks.json --out /tmp/jwks.json                        # 자동 3종 해결
oidc-guard catalog --area discovery
python -m oidc_guard.server                                  # MCP (stdio)

python tools/corpus_probe.py --save /tmp/oidc-corpus         # 공개 IdP 41곳 실측 (work/corpus-report.json)
python tools/crosscheck.py --corpus /tmp/oidc-corpus         # PyJWT 2.15.1 대조 (work/crosscheck.json)
python reels/build_audio.py && python reels/build_reels.py && python reels/verify.py
```

```
before 예제(0/100 보류 · 막음 27)  →  after 예제(100/100 통과 · 참고 4) · 해결 63종
공개 IdP 41곳 · 문서 41(고유 40) · JWKS 41 · 키 184(RSA 143·EC 38·OKP 3) · x5c 71
  판정 보류 31 · 주의 8 · 통과 2   PKCE 선언 없음 14 · implicit 27 · iss 파라미터 없음 31
  x5c 만료 3 · RSA 1024비트 2 · 같은 kid 1 · 같은 재료 3
PyJWT 2.15.1: 토큰 판정 1,764/1,764 일치 · 헤더 1,758/1,758 · 변조 6/6 · JWKS 필드/비트 불일치 0
```

- 24개 툴 · 규칙 **180종**(막음 73 · 주의 73 · 참고 25 · 확인 9) · 영역 8개
- 안전: **네트워크 없음** · 원본 불변·새 파일만 · 토큰 재서명 안 함 · 개인키/대칭키 **값은 읽지 않고 이름만** ·
  hmac_secret 은 보고서에 `***` · **확인 못 한 토큰은 수락하지 않음**
- 자세한 설명: 위 본문 · 예제: [examples/README.md](examples/README.md)

## 라이선스

이 Day 의 코드는 **MIT**. 참고한 원본 프로젝트의 라이선스는 위 표에 표기합니다(둘 다 MIT).
