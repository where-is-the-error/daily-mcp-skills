# 인스타 캡션 — Day 40 oidc-guard

## 캡션 (그대로 복사)

JWT를 디코딩해서 클레임이 보이면 검증된 줄 아는데, 아닙니다. decoded ≠ verified. 토큰 안의 `iss`를 발급자라고 믿지 말고, `alg: none`이면 서명이 없는 거고, 헤더에 `jku`가 있으면 검증기가 토큰이 고른 URL에서 키를 가져오게 됩니다.

그리고 세 가지가 서로를 가리켜야 합니다 — OIDC discovery 문서(issuer·endpoint·PKCE S256), JWKS(kid·kty·alg·use·비트·곡선), JWT(헤더·클레임). 문서의 issuer가 조회한 URL에서 뺀 값과 문자 하나까지 같은지, 공개 JWKS에 개인키 `d`나 대칭키 `oct`가 섞여 있진 않은지, HS256 토큰이 RSA JWKS와 만나 알고리즘 혼동을 일으키진 않는지까지 봅니다.

그래서 OIDC 한 묶음(discovery 문서·JWKS·JWT·RFC 9728 보호 리소스 메타데이터·검증 기준)을 네트워크 없이 읽어, 서명을 확인하고 클레임을 판정하고, 규칙 180종으로 점수·판정(통과/주의/보류)을 내는 도구를 만들었습니다. 이름은 oidc-guard.

무엇을 보나
· JWT — alg: none, jku/x5u/jwk, kid ../ 경로 주입, 중복 JSON 키, exp/nbf/iat/aud/iss/azp/nonce/scope, base64url 패딩
· 서명 — RS·PS·ES·EdDSA·HS 확인, RSA 2048 미만, e<65537, 비NIST 곡선, use: enc, HS 비밀 단어장 대조 (네트워크 없음)
· JWKS — 개인키 재료 d·p·q…(값은 읽지 않고 이름만), oct 키, 같은 kid, 같은 재료, alg↔kty 불일치, x5c 만료·인증서↔JWK 불일치
· discovery — issuer≠조회 URL, PKCE 없음·S256 없음·plain, code_challenge_methods_supported에 alg 이름(PayPal이 실제로 이렇습니다), implicit response_types·grant, ID 토큰 none/HS 서명, RFC 9207 iss 파라미터
· 검증 기준 — 기대 issuer·audience·허용 alg·leeway·now·nonce·필요 scope는 토큰 밖에서 옵니다. 확인 못 한 토큰은 통과가 아니라 '확인(hold)'으로 남겨 수락하지 않습니다.

실측 (2026-12-26 · 원문은 저장소에 안 넣음)
· 공개 IdP 41곳 — 문서 41(고유 40) · JWKS 41 · 키 184(RSA 143·EC 38·OKP 3) · x5c 71
· 판정 — 보류 31 · 주의 8 · 통과 2(mcp.linear.app, auth.openai.com)
· 문서 — PKCE 선언 없음 14 · implicit 27 · iss 파라미터 없음 31 · HS ID토큰 8 · issuer≠조회 URL 9
· JWKS — x5c 만료 3(Atlassian·Red Hat SSO·auth0.auth0.com) · RSA 1024비트 2(Yahoo) · 같은 kid 1(casdoor) · secp256k1(Telegram ES256K)
· 독립 대조 — PyJWT 2.15.1과 토큰 판정 1,764/1,764 일치 · 헤더 1,758/1,758 · 1바이트 변조 6/6 거부 · JWKS 키 184개 필드·비트 불일치 0

고치는 건 새 파일에만
before 0/100 보류(막음 27) → after 100/100 통과 · 해결 63종. 자동 수정은 discovery 15종 · JWKS 3종(개인키·oct·alg). S256 지원 확인·키 교체·토큰 재발급은 사람 몫이고, 토큰은 서명을 다시 만들 수 없어 고치지 않습니다. 원본 덮어쓰기 거부 · 쓰고 다시 읽어 채점.

판정하지 않는 것도 적어 둡니다. 네트워크·IdP 로그인·실제 인가 코드 흐름·JWE 복호화·발급자 서버 설정은 판정하지 않습니다. 모르는 것은 통과로 바꾸지 않습니다.
토큰은 읽는 게 아니라 검증하는 겁니다. README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#JWT #OIDC #OAuth #JWKS #보안 #인증 #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #데브툴 #보안공부

## 업로드 체크리스트

- [ ] `reels-day40.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.54MB · faststart)
- [ ] 커버: `reels-day40-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.14)
- [ ] 음량 -15.2 LUFS · 트루피크 -4.5 dBTP · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
