# headers-guard — 응답 헤더를 배포 전에, 브라우저가 정말 그렇게 읽는지 재는 MCP

> **Day 36** · [GaProgMan/OwaspHeaders.Core `src/AgentSkill/SKILL.md`](https://github.com/GaProgMan/OwaspHeaders.Core/tree/main/src/AgentSkill) × [pipeworx-io/mcp-owasp](https://github.com/pipeworx-io/mcp-owasp)

CSP 헤더를 넣었다고 안전한 것은 아닙니다. `script-src` 가 없으면 `default-src` 로 폴백하고,
nonce·해시가 있으면 같은 지시어의 `'unsafe-inline'` 은 무시되고, 정책이 둘이면 브라우저는 **둘 다 만족**해야
허용합니다. `frame-ancestors`·`base-uri`·`form-action` 은 폴백하지 않아서 없으면 제한이 아예 없습니다.
headers-guard 는 HTTP 응답 헤더 한 벌(원시 텍스트·JSON·실제 URL)을 열어 이런 **유효 정책**을 계산하고,
CSP·HSTS·쿠키·프레임·CORS·노출까지 규칙 **116종**으로 점수·판정(통과/주의/보류)을 냅니다.
고칠 수 있는 것은 새 헤더 파일에 쓰고 **다시 재서** 전/후를 보여 줍니다. Set-Cookie 값은 읽지도 출력하지도 않습니다.

```
$ headers-guard check examples/before/headers-bad.txt --host shop.example.com --scheme https \
      --origin https://app.example.com --now 2026-12-22T00:00:00Z
headers-bad.txt · … · 호스트 shop.example.com · 스킴 https · 2026-12-22T00:00:00Z
점수 0/100 · 판정 보류 (막음 5 · 주의 17 · 참고 10)
■ [csp-unsafe-inline-script] 스크립트에 'unsafe-inline' 이 유효하다
    할 일 'unsafe-inline' 을 빼고 인라인 스크립트를 파일로 옮기거나 nonce/hash 로 허용하세요
■ [csp-wildcard-script] 스크립트가 *·스킴으로 모두 열려 있다
■ [cookie-missing-secure] Secure 가 없는 쿠키 — session_id
■ [cookie-session-missing-httponly] 세션으로 보이는 쿠키에 HttpOnly 가 없다 — session_id
■ [cors-wildcard-with-credentials] ACAO * 와 credentials 조합
…
  → 예: fix --out fixed.txt --csp "default-src 'none'; script-src 'nonce-…' 'strict-dynamic'; …"
점수 0 → 100 · 판정 보류 → 통과 · 해결 26개 · 남은 참고 6개 · 새로 생김 0개
```

## 원본 2개 (실제 공개 저장소)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---|---|---|
| [GaProgMan/OwaspHeaders.Core `src/AgentSkill/SKILL.md`](https://github.com/GaProgMan/OwaspHeaders.Core/tree/main/src/AgentSkill) | MIT (리포) | 317 | 2026-12-21 | **헤더를 누가 소유하는지·무엇을 추가하고 무엇을 하지 않는지** — 기본값을 먼저 깔고(`UseRecommendedDefaults`), CSP 가 막을 때 `'unsafe-inline'` 을 더하지 말고 출처를 허용하거나 파일로 옮기고, 손으로 덮어쓴 헤더가 조용히 이기며, 미들웨어 위치가 응답을 먼저 쓰는 것보다 앞이어야 하고, **패키지가 하지 않는 것(Server 헤더)** 을 명시한다. 이 도구는 그 태도를 '회사·미들웨어'에서 **'헤더 한 벌과 브라우저'** 로 옮겨, 빠진 기준선은 안전하게 채우고 CSP 출처·기능 허용처럼 사이트가 정해야 하는 것은 사람 몫으로 남긴다 |
| [pipeworx-io/mcp-owasp](https://github.com/pipeworx-io/mcp-owasp) (MIT) | MIT | 0 | 2026-11-09 | **발견을 통제 문장에 걸어 둔다** — 4개 툴(`top10` · `asvs_chapters` · `asvs_requirements` · `cheat_sheet`)로 OWASP Top 10·ASVS 5.0·Cheat Sheet 을 찾아 주는 '인용 가능한 통제 층'. 이 도구는 모든 규칙 **116종에 OWASP Top 10(2021) 분류와 Cheat Sheet 이름**을 붙이고 `explain_rule`·`rule_catalog` 로 같이 내보낸다 |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(License 표기만 남김). 헤더 파서, CSP 유효 지시어 계산기,
Set-Cookie 속성 파서, HSTS·프레임·Referrer·Permissions·COOP/COEP/CORP·CORS 해석, 규칙 116종과 보고서를
직접 구현했습니다. 런타임 의존성은 `mcp`·`httpx` 뿐이고, 대조에 쓴 `content-security-policy`(PyPI)와
`http.cookies`(표준 라이브러리)는 crosscheck 선택 의존성/기준입니다.

## 무엇을 재는가 — 규칙 116종 (막음 17 · 주의 69 · 참고 30)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 헤더 형식 `parse` | 4 | `parse-no-headers` · `parse-malformed-line` · `parse-obs-fold` · `parse-multiple-blocks` |
| CSP `csp` | 28 | `csp-missing` · `csp-report-only-only` · `csp-script-unrestricted` · `csp-unsafe-inline-script` · `csp-unsafe-inline-ignored` · `csp-unsafe-eval` · `csp-wildcard-script` · `csp-data-script` · `csp-wildcard-subdomain-script` · `csp-http-script` · `csp-strict-dynamic-without-nonce` · `csp-object-src-missing` · `csp-base-uri-missing` · `csp-form-action-missing` · `csp-none-with-others` · `csp-duplicate-directive` · `csp-deprecated-directive` · `csp-unquoted-keyword` |
| HSTS `hsts` | 11 | `hsts-missing` · `hsts-max-age-zero`(막음) · `hsts-max-age-short` · `hsts-max-age-under-year` · `hsts-include-subdomains-missing` · `hsts-preload-missing` · `hsts-duplicate` · `hsts-unknown-directive` · `hsts-over-http` |
| 쿠키 `cookie` | 19 | `cookie-missing-secure`(막음) · `cookie-session-missing-httponly`(막음) · `cookie-samesite-missing` · `cookie-samesite-none-without-secure`(막음) · `cookie-prefix-host-violation` · `cookie-domain-public-suffix` · `cookie-domain-mismatch` · `cookie-lifetime-over-400d` · `cookie-duplicate-name` · `cookie-too-large` |
| 프레임 보호 `frame` | 9 | `frame-no-protection` · `frame-ancestors-star` · `frame-ancestors-http` · `frame-xfo-allow-from` · `frame-xfo-duplicate-conflict` · `frame-xfo-conflict-csp` · `frame-xfo-missing` |
| MIME·형식 `mime` | 4 | `mime-nosniff-missing` · `mime-nosniff-invalid` · `mime-content-type-missing` · `mime-charset-missing` |
| Referrer-Policy `referrer` | 6 | `referrer-missing` · `referrer-unsafe-url` · `referrer-no-referrer-when-downgrade` · `referrer-origin-when-cross-origin` · `referrer-invalid-token` · `referrer-multiple-values` |
| Permissions-Policy `permission` | 5 | `permission-missing` · `permission-wildcard` · `permission-malformed` · `permission-deprecated-feature` · `permission-duplicate-feature` |
| 교차출처 격리 `crossorigin` | 8 | `coop-missing` · `coop-invalid` · `coop-unsafe-none` · `coep-missing` · `coep-invalid` · `corp-missing` · `corp-invalid` · `isolation-incomplete` |
| CORS `cors` | 9 | `cors-wildcard-with-credentials`(막음) · `cors-null-origin`(막음) · `cors-invalid-origin` · `cors-multiple-acao` · `cors-missing-vary-origin` · `cors-reflected-origin` · `cors-wildcard-methods-credentials` · `cors-wildcard-headers-credentials` |
| 서버 정보 노출 `disclosure` | 6 | `disc-server-version` · `disc-server-present` · `disc-x-powered-by` · `disc-aspnet-version` · `disc-generator` · `disc-x-debug` |
| 폐기된 헤더 `legacy` | 5 | `legacy-xss-protection-on` · `legacy-xss-protection-off` · `legacy-expect-ct` · `legacy-pkp` · `legacy-feature-policy` |
| 캐시 `cache` | 2 | `cache-cookie-without-private` · `cache-public-with-cookie` |

점수 100 에서 **막음 −25 · 주의 −8 · 참고 0**, 막음이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
모르는 것·읽지 못한 것은 통과로 바꾸지 않습니다. 각 규칙은 `explain_rule` 에서 OWASP 분류(`A05:2021 Security Misconfiguration` 등)와
Cheat Sheet 이름(`Content Security Policy Cheat Sheet` 등)으로 인용됩니다.

## 브라우저처럼 읽는다 — CSP 유효 지시어

- **폴백 체인**: `script-src-elem → script-src → default-src`, `worker-src → child-src → script-src → default-src`,
  `frame-src → child-src → default-src`, `style-src-elem → style-src → default-src`, 나머지 fetch 지시어 → `default-src`.
  `frame-ancestors`·`base-uri`·`form-action`·`sandbox` 는 **폴백하지 않습니다**.
- **첫 지시어가 이긴다**: 같은 정책 안에 같은 지시어가 두 번 나오면 뒤엣것은 버려집니다(`csp-duplicate-directive`).
- **nonce·해시**: 같은 지시어에 `'nonce-…'`·`'sha…-…'` 이 있으면 `'unsafe-inline'` 은 무시됩니다.
  `'strict-dynamic'` 은 nonce·해시와 함께일 때 호스트·스킴 목록(`https:`, `*`, `*.example.com`)을 통째로 무시합니다.
- **정책이 여럿이면 교집합**: 헤더가 여러 번이거나 한 값에 쉼표로 정책이 여럿이면 브라우저는 **모든 정책을 만족**한 요청만 허용합니다.
  `'unsafe-inline'` 은 모든 스크립트 제한 정책이 허용할 때만 유효하다고 판정하고, 다른 정책이 막고 있으면 `csp-unsafe-inline-ignored`(참고)로 표시합니다.
- **Report-Only 는 막지 않는다**: `Content-Security-Policy-Report-Only` 만 있으면 `csp-report-only-only`(막음).

## 고치기 — 기계적으로 안전한 것만, 새 파일에만

`fix` 는 원본을 건드리지 않고 **새 파일**에 씁니다(같은 경로·이미 있는 파일 거부, 덮어쓰기는 `overwrite`).
자동으로 하는 것: 폐기·노출 헤더 제거(`Server`·`X-Powered-By`·`X-AspNet-Version`·`X-XSS-Protection`·`Expect-CT`·
`Public-Key-Pins`·`Feature-Policy`·`X-Content-Security-Policy`), 빠진 기준선 추가(`Strict-Transport-Security:
max-age=31536000; includeSubDomains; preload`, `Referrer-Policy: strict-origin-when-cross-origin`,
`X-Content-Type-Options: nosniff`, CSP `frame-ancestors` 에 맞춘 `X-Frame-Options`), 쿠키 보정(Secure, 세션 이름 HttpOnly,
SameSite=Lax, `__Host-`/`__Secure-` 조건), 잘못된 CORS 조합 정리(`*`+credentials 의 credentials 제거, `null` 제거),
Set-Cookie 가 있는 응답의 `Cache-Control: private, no-store`.

**자동으로 하지 않는 것**: CSP 정책(사이트가 쓰는 출처를 알아야 합니다 — `csp=` 로 사람이 준 값만 넣습니다),
COOP/COEP/CORP·Permissions-Policy(기능을 끊을 수 있습니다), 쿠키 수명·Domain 정책. `fix_plan` 이 `[자동]`/`[사람]` 으로 나눠 보여 줍니다.
쓴 파일은 곧바로 다시 재서 전/후 점수·해결·남은 규칙을 보고합니다.

## MCP 툴 21개

`open_headers` · `open_headers_text` · `fetch_url` · `set_context` · `headers_report` · `audit_headers` ·
`csp_report` · `csp_effective` · `hsts_report` · `cookie_report` · `frame_report` · `browser_report` ·
`cors_report` · `disclosure_report` · `header_detail` · `fix_plan` · `write_fixed_headers` ·
`compare_headers` · `rule_catalog` · `explain_rule` · `overview`

```json
{"mcpServers": {"headers-guard": {
  "command": "python", "args": ["-m", "headers_guard.server"],
  "env": {"HEADERS_GUARD_DIR": "/path/to/headers"}}}}
```

`HEADERS_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다. `fetch_url` 은 공개 호스트만
조회하고(사설·로컬 주소 차단, `allow_private=true` 로만 로컬 허용), 본문은 읽지 않습니다.

## 설치 · 실행

```bash
cd day-36-headers-guard
pip install -e ".[crosscheck,dev]"        # crosscheck: content-security-policy (대조용)

headers-guard check examples/before/headers-bad.txt --host shop.example.com --scheme https \
    --origin https://app.example.com --now 2026-12-22T00:00:00Z            # 0/100 · 보류
headers-guard check examples/after/headers-good.txt --host shop.example.com --scheme https \
    --origin https://app.example.com --now 2026-12-22T00:00:00Z            # 100/100 · 통과
headers-guard csp examples/before/headers-bad.txt --directive script-src   # 유효 지시어·결론
headers-guard hsts examples/cases/hsts-short.txt
headers-guard cookies examples/cases/cookie-host.txt
headers-guard fix examples/before/headers-bad.txt --out /tmp/good.txt \
    --csp "default-src 'none'; script-src 'nonce-r4nd0mN0nc3V4lu3' 'strict-dynamic'; style-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests; report-uri /csp-report" \
    --host shop.example.com --scheme https --now 2026-12-22T00:00:00Z       # 0 → 100
headers-guard compare examples/before/headers-bad.txt examples/after/headers-good.txt \
    --host shop.example.com --scheme https --origin https://app.example.com --now 2026-12-22T00:00:00Z
headers-guard fetch https://github.com --now 2026-12-22T00:00:00Z
headers-guard rules --group csp
headers-guard explain cookie-session-missing-httponly
```

JSON 출력: `headers-guard check FILE --json` · `headers-guard fetch URL --json`.
파이썬 API: `headers_guard.audit_file(path, host=, scheme=, origin=, now=)`, `headers_guard.audit_text(...)`,
`headers_guard.fetch_headers(url)`, `headers_guard.fix.fix_headers(audit, out, csp=…)`.

## 구조

```
headers_guard/
  http_hdrs.py      헤더 한 벌 — 원시 응답/JSON·중복 유지·obs-fold·리다이렉트 블록(마지막 응답)
  csp.py            CSP — 정책/지시어/토큰 분류, 폴백 체인, nonce·strict-dynamic, 정책 교집합
  hsts.py           HSTS — max-age·includeSubDomains·preload·중복
  cookies.py        Set-Cookie — 속성·수명·크기·접두 조건 (값은 길이만)
  policy_headers.py 프레임·Referrer·Permissions·COOP/COEP/CORP·CORS·MIME·노출·폐기·캐시 사실
  rules.py          규칙 116종(13영역 · 심각도 · OWASP 분류 · Cheat Sheet · 괜찮은 조건 · 할 일)
  audit.py          측정 → 규칙 → 점수·판정·맥락(host/scheme/origin/now), 파일·URL 열기
  fix.py            안전한 보정만 새 파일에 · 다시 재기 · 전/후 비교
  report.py         글·JSON 보고서(모든 보고서 끝에 한계)
  cli.py            check·fetch·csp·hsts·cookies·frame·cors·fix·compare·rules·explain·overview
  server.py         MCP 툴 21개
examples/           before(0/100) · after(100/100) · cases(csp-unsafe-inline·hsts-short·cookie-host·cors-reflect·report-only·redirect-chain·csp-nonce-strict·headers.json)
tools/              make_examples.py · corpus_probe.py · crosscheck.py (공개 사이트 — 원문은 저장소에 안 넣음)
reels/              build_reels.py · build_audio.py · verify.py (릴스·커버·Safe Zone 검증)
```

## 테스트

```
pytest  →  365 passed (2.6초):
  rule_battery 119 · rules 120 · csp 19 · audit 16 · http_hdrs 14 · server 14 · report 13 · cookies 12 ·
  fix 9 · policy_headers 9 · cli 8 · examples 6 · hsts 6
  (server 는 in-memory + stdio 서브프로세스 MCP 둘 다, fetch_url 은 로컬 HTTP 서버로)
```

- **규칙 배터리**: 116종 각각에 대해 그 규칙이 실제로 걸리는 헤더 한 벌(116 파라미터 테스트) + 깨끗한 기준선은 걸리는 것 0.
- **examples**: `before` 0/100 보류(막음 5 · 주의 17 · 참고 10) → `fix --csp` → **100/100 통과** · 해결 26 · 남은 참고 6 · 새로 생김 0,
  또는 손으로 맞춘 `after` 와 `compare` → 해결 32 · 남음 0.

## 실측 (2026-12-22 KST, `work/` 는 저장소에 넣지 않음)

### 1) 실제 사이트 79곳 — `tools/corpus_probe.py`

80곳 시도 · **79곳 응답**(11st.co.kr 타임아웃) · 15.1초 · 호스트당 중앙 **122ms** · 헤더 원문은 저장소에 안 넣음.
맥락은 호스트·https 만 주고 요청 Origin 없이 쟀습니다.

| | 결과 |
|---|---|
| **판정** | **통과 0 · 주의 19 · 보류 60** · 점수 중앙 **28** (최고 84: github.com·pypi.org, 최저 0) |
| CSP | 있음 **42/79** · 없음 **34**(막음) · Report-Only 만 3 · `'unsafe-inline'` 스크립트 15(막음) · `'unsafe-eval'` 27 · 스타일 `'unsafe-inline'` 33 · 와일드카드 스크립트 3 |
| HSTS | 있음 **60** · 1년 이상 53 · includeSubDomains 38 · preload 30 |
| 쿠키 | Set-Cookie **153줄**(50곳) · Secure 누락 **20곳** · 세션으로 보이는 이름에 HttpOnly 누락 **5곳** · SameSite=None 26사이트 |
| 나머지 | nosniff 47 · Referrer-Policy 29 · Permissions-Policy 24 · COOP 20 · CORS 헤더 7 |
| 자주 걸린 규칙 | `coep-missing` 70 · `corp-missing` 64 · `coop-missing` 59 · `disc-server-present` 58 · `permission-missing` 55 · `referrer-missing` 50 · `csp-missing` 34 · `cookie-missing-httponly` 33 · `csp-unsafe-inline-style` 33 · `mime-nosniff-missing` 32 · `hsts-preload-missing` 30 · `csp-unsafe-eval` 27 · `frame-no-protection` 25 |

잡은 예: naver.com — CSP 없음(막음)·nosniff 없음·Referrer-Policy `unsafe-url` · google.com — Report-Only 만(막음)·NID 쿠키 Secure 누락(막음)·HSTS 없음 ·
coupang.com — CSP 없음·frame 보호 없음 · github.com — 84/100 주의(`csp-unsafe-inline-style`, `_octo` 쿠키 HttpOnly 없음).

### 2) 독립 구현 대조 — `tools/crosscheck.py`

| 기준 | 결과 |
|---|---|
| CSP — PyPI `content-security-policy` 파서와 정책 수 | **43/43 정책 일치** (CSP 있는 42곳) |
| CSP — 지시어 이름·순서 | **435/435 일치** |
| CSP — 지시어별 토큰 목록 | **435/435 일치** · 불일치 0 |
| CSP — 라이브러리가 거부한 정책 | **1건** (x.com: `'none'` 과 다른 출처를 함께 씀 → 라이브러리는 예외, 우리는 읽고 `csp-none-with-others` 로 표시) |
| 쿠키 — 표준 라이브러리 `http.cookies.SimpleCookie` 와 필드 | 비교 **136줄** · **952/952 필드 일치** · 불일치 0 |
| 쿠키 — stdlib 가 읽지 못한 줄 | **17/153줄** (JSON 꼴 값·쉼표 있는 Expires·`Secure; SameSite=None` 처럼 이름 없는 줄) — 우리는 읽고 속성으로 판정 |

### 3) 예제 전/후 — `examples/`

| | before `headers-bad.txt` | after `headers-good.txt` |
|---|---|---|
| 점수·판정 | **0/100 · 보류** (막음 5 · 주의 17 · 참고 10) | **100/100 · 통과** (0 · 0 · 0) |
| 원인 | `unsafe-inline`·`https: http:` 스크립트 · `frame-ancestors *` · `ALLOW-FROM` · `unsafe-url` · 취약 HSTS(300초) · 쿠키 Secure·HttpOnly 없음 · ACAO `*`+credentials · `Cache-Control: public`+Set-Cookie · Server 버전·X-Powered-By · 폐기 헤더 3종 | nonce+strict-dynamic CSP · HSTS 1년+preload · 쿠키 Secure/HttpOnly/SameSite=Lax · COOP same-origin·COEP require-corp·CORP same-origin · Permissions-Policy · `private, no-store` |
| `fix --csp` | 자동 10개(노출·폐기 제거, 기준선 4개, 쿠키 1개, CORS·캐시) + 사람 CSP 1 | **0 → 100 · 보류 → 통과** · 해결 26 · 남은 참고 6(`coop/coep/corp/permission/mime-charset/cors-wildcard-origin`) · 새로 생김 0 |
| `compare` before→after | 해결 **32개** · 남음 0 · 새로 생김 0 · 헤더 추가 5 · 제거 7 · 변경 7 | |

- `cases/csp-nonce-strict.txt` — nonce+strict-dynamic 이면 `'unsafe-inline'`·`https:` 가 무시됨을 확인 · `cases/cookie-host.txt` — `__Host-` 조건·공개 접미사·400일 초과 ·
  `cases/cors-reflect.txt` — 요청 Origin 반사·`Vary: Origin` 없음 · `cases/report-only.txt` — Report-Only 만 · `cases/redirect-chain.txt` — 마지막 블록만 쨈 · `cases/headers.json` — JSON 100/100.

## 릴스

`reels-day36.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · 1.43MB · **-15.2 LUFS · -3.4 dBTP** ·
faststart · 앞뒤 무음 0 · Safe Zone 13프레임 밝은 픽셀 0 · loop_gap 0.11) · 커버 `reels-day36-poster.png` ·
캡션 `instagram-caption.md` (학교명 해시태그 없음).
훅 `"CSP 넣었다고 안전?" / 브라우저가 읽는 건 따로다` + 판정 0→100, 마지막 프레임이 첫 프레임과 이어지는 루프.

## 한계

- 응답 헤더 한 벌만 봅니다. 서버 안에서 헤더가 어떻게 붙는지(미들웨어 순서·프록시가 덮어쓰는지)와
  브라우저별 지시어 지원 차이, 실제 본문·스크립트가 그 정책에서 도는지는 확인하지 않습니다.
- **Set-Cookie 값은 읽지도 출력하지도 않습니다**(길이만). 공개 접미사는 짧은 목록으로만 근사합니다.
- CORS 는 응답 헤더와 준 Origin 맥락만으로 판단하므로 서버의 허용 목록·인증 로직은 모릅니다.
- Permissions-Policy 기능 이름의 최신 목록과 브라우저별 지원도 완전하지 않습니다.
- `fetch_url` 은 GET 한 번(리다이렉트 따라감)으로 최종 응답만 봅니다. 다른 경로·메서드의 응답은 따로 재야 합니다.
- **읽지 못한 것은 통과가 아닙니다.**

## 라이선스

MIT. 원본 2개(OwaspHeaders.Core MIT · mcp-owasp MIT)의 설계 아이디어만 사용했고 코드는 복사하지 않았습니다.
대조에 쓴 content-security-policy(PyPI, 메타데이터에 라이선스 표기 없음 — 설치해 비교만 하고 코드는 쓰지 않음)와
표준 라이브러리, 공개 사이트의 헤더 원문은 저장소에 포함하지 않습니다.
