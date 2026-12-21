# 인스타 캡션 — Day 36 headers-guard

## 캡션 (그대로 복사)

CSP 넣었다고 안전? 브라우저가 읽는 건 따로다.

보안 헤더는 "있는지"가 아니라 "브라우저가 실제로 어떻게 읽는지"가 전부입니다.
script-src가 없으면 default-src로 폴백하고, nonce·해시가 있으면 같은 지시어의 'unsafe-inline'은 무시되고,
정책이 둘이면 브라우저는 둘 다 만족해야 허용합니다. frame-ancestors·base-uri·form-action은 폴백조차 없어서
없으면 제한이 아예 없습니다.

그래서 HTTP 응답 헤더 한 벌을 배포 전에 읽는 도구를 만들었습니다. 이름은 headers-guard.
규칙 116종 · 툴 21개. 헤더 파서, CSP 유효 지시어 계산(폴백·nonce·strict-dynamic·정책 교집합), Set-Cookie 속성 파서,
HSTS·프레임·Referrer·Permissions·COOP/COEP/CORP·CORS 해석을 직접 구현했습니다(런타임 의존성은 httpx·mcp 뿐).
Set-Cookie 값은 읽지도 출력하지도 않습니다 — 길이만 봅니다.

무엇을 보나
· 헤더 형식 — 원시 응답·JSON, 중복 헤더, 줄 이어짐, 리다이렉트 블록(마지막 응답)
· CSP — 폴백 체인, 'unsafe-inline'·'unsafe-eval'·*·data:·http:, nonce/hash, strict-dynamic, object-src/base-uri/form-action, 중복·폐기·따옴표
· HSTS — max-age 0·180일 미만·1년 미만, includeSubDomains, preload, 중복 헤더
· 쿠키 — Secure·HttpOnly·SameSite, __Host-/__Secure- 접두 조건, 공개 접미사·Domain, 400일 초과, 크기
· 프레임 — frame-ancestors 와 X-Frame-Options 충돌·ALLOW-FROM·중복
· CORS — ACAO * + credentials, null, 반사 + Vary: Origin 없음, * 메서드·헤더
· 나머지 — nosniff, Referrer-Policy, Permissions-Policy, COOP/COEP/CORP, Server 버전 노출, 폐기된 헤더, 캐시

실측 (2026-12-22 · 공개 사이트, 헤더 원문은 저장소에 안 넣음)
80곳 시도 79곳 응답 → 통과 0 · 주의 19 · 보류 60 (점수 중앙 28, 최고 84 github.com·pypi.org)
CSP 없음 34곳 · 'unsafe-inline' 스크립트 15곳 · 'unsafe-eval' 27곳
HSTS 있음 60곳(1년+ 53 · includeSubDomains 38) · 쿠키 153줄(50곳) 중 Secure 누락 20곳 · 세션 HttpOnly 누락 5곳
독립 구현 대조 — PyPI CSP 파서와 정책 43/43 · 지시어 이름·토큰 435/435 일치(라이브러리가 거부한 1건도 우리는 읽고 표시)
표준 라이브러리 SimpleCookie 와 136줄 952/952 필드 일치(못 읽은 17줄도 우리는 읽음)

고치는 건 새 파일에만
before 0/100 보류 → after 100/100 통과 · 해결 32개.
fix 는 기계적으로 안전한 것만 자동으로 합니다 — 노출·폐기 헤더 제거, 빠진 기준선(HSTS·Referrer·nosniff·XFO),
쿠키 Secure/HttpOnly(세션 이름만)/SameSite, 잘못된 CORS 조합 정리, Set-Cookie 응답의 private, no-store.
CSP 정책은 사이트가 쓰는 출처를 알아야 하니 사람이 정한 값만 넣습니다. 원본 덮어쓰기 거부, 쓴 뒤 다시 재서 전/후 비교.

판정하지 않는 것도 적어 둡니다. 서버 안 조립(미들웨어 순서·프록시), 브라우저별 지시어 지원 차이,
실제 본문·스크립트가 정책에서 도는지, 쿠키 값, 서버의 CORS 허용 목록·인증 로직은 보증하지 않습니다.
읽지 못한 것은 통과가 아닙니다.

배포 전에 헤더 한 번 재 보고 싶으면 저장해 두세요.
README에 CLI·MCP 붙이는 법·실측 표 다 있습니다.

#CSP #HTTP헤더 #보안헤더 #웹보안 #HSTS #쿠키 #CORS #OWASP #MCP #ClaudeMCP #모델컨텍스트프로토콜 #개발자 #프로그래밍 #코딩 #DevOps #보안 #데브툴

## 업로드 체크리스트

- [ ] `reels-day36.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.43MB · faststart)
- [ ] 커버: `reels-day36-poster.png`
- [ ] 캡션 위 블록 그대로 붙여넣기 (학교명·학교 해시태그 없음)
- [ ] 첫 프레임이 마지막 프레임과 같아 루프가 이어짐 (loop_gap 0.11)
- [ ] 음량 -15.2 LUFS · 트루피크 -3.4 dBFS · 앞뒤 무음 0
- [ ] Safe Zone: 상단 20%·하단 35%·우측 버튼 영역 밝은 픽셀 0 (최종 mp4 프레임 13장 확인)
