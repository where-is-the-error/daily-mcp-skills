# nginx-guard — 배포 전에, 이 요청이 어디로 가는지

**공개 자료 2개에서 설계만 가져와 만든 새 MCP 서버 (Day 22).**
nginx 설정을 읽고, 요청 하나가 **어느 server · 어느 location · 어느 upstream** 으로
가는지 계산합니다. 그리고 그 설정이 배포에서 무엇을 깨뜨리는지 **규칙 66종**으로 재서
**통과 / 주의 / 보류**로 판정합니다.

```text
$ nginx-guard check examples/before

nginx-guard — examples/before/nginx.conf
파일 2 · server 3 · location 14 · upstream 3 · map 1 · include 2

점수 0/100 · 판정 보류 · 규칙 66종 확인
막음 8 · 주의 21 · 참고 12

■ 문법
  ■ include-missing  examples/before/nginx.conf:11
     include 파일이 없습니다: .../examples/before/mime.types
■ 라우팅
  ■ alias-traversal  examples/before/conf.d/shop.conf:26
     location /files → alias /srv/www/files/
     → location 도 `/` 로 끝내고(`location /img/`) alias 도 `/` 로 끝낸다.
  ■ proxy-pass-uri-regex  examples/before/conf.d/shop.conf:42
     proxy_pass http://api_backend/v1/
     → 정규식 location 에서는 `proxy_pass http://backend;`(URI 없이)로 두고 경로는 rewrite 로.
  ...
```

```text
$ nginx-guard resolve examples/before --host shop.example.com --uri /api/v1/orders

요청 GET /api/v1/orders  Host: shop.example.com  → http://…:80
server  shop.example.com, www.shop.example.com
  server 선택: shop.example.com — 정확한 이름
  location 선택: ~^/api/v[0-9]+/   (후보 /api/ → ~^/api/v[0-9]+/)

결과  설정 오류 — 정규식 location 안의 proxy_pass 에는 URI 부분을 쓸 수 없습니다
      (nginx 기동 실패: "proxy_pass" cannot have URI part in location given by regular expression)
```

```text
$ nginx-guard compare examples/before examples/after

고치기 전 → 후
  점수  0 → 100
  판정  보류 → 통과
  막음  8 → 0
  주의  21 → 0
  참고  12 → 0

해결된 규칙
  ✓ [alias-traversal] ...
  ✓ [proxy-pass-uri-regex] ...
  ... 35개
```

---

## 왜 이 도구가 필요한가 (규칙의 근거)

1. **location 은 "먼저 쓴 것"이 아니라 "종류와 길이"가 고릅니다.**
   `=` 정확 일치 → 가장 긴 prefix → `^~` 면 정규식 금지 → 정규식을 **쓴 순서대로**.
   문서를 읽고도 순서로 이해하는 경우가 많습니다.
2. **정규식 location 안의 `proxy_pass` 에 URI 를 쓰면 nginx 가 기동하지 않습니다.**
   `location ~ ^/api/ { proxy_pass http://app/v1/; }` → `nginx -t` 실패 (1.26.3 확인).
3. **`add_header` 는 자식에 하나라도 있으면 부모 것을 전부 지웁니다.**
   server 에 HSTS·nosniff 를 두고 location 에 `Cache-Control` 하나를 추가하면,
   그 location 에서는 보안 헤더가 사라집니다. 공개 설정 40개 중 **11개**가 이 상태였습니다.
4. **`add_header` 는 404·500 에 기본으로 붙지 않습니다.**
   `always` 가 없으면 오류 응답에서만 헤더가 빠집니다. 공개 설정에서 **25곳**.
5. **`alias` 의 `/` 하나가 디렉터리 탈출이 됩니다.**
   `location /files { alias /srv/www/files/; }` 에 `/files../secret.txt` 를 보내면
   nginx 1.26.3 이 실제로 `/srv/www/files/../secret.txt` 를 **200 으로** 돌려줬습니다.
6. **`try_files` 의 마지막 `@name` 이 없으면 500 입니다.** 기동은 성공합니다.
7. **`rewrite ^/(.*)$ /$1 last;` 는 무한 루프입니다.** nginx 는 10바퀴 뒤 500 을 냅니다.
8. **`root` 와 `alias` 를 한 location 에 같이 쓰면 기동이 실패합니다.**
   `"alias" directive is duplicate, "root" directive was specified earlier` (1.26.3).
9. **`server_name *.example.com` 은 `example.com` 을 받지 않습니다.** 맨 도메인은
   `default_server` 로 떨어집니다.
10. **변수 `proxy_pass` 에는 `resolver` 가 필요합니다.** 없으면 요청 때
    `no resolver defined to resolve ...` 로 502 가 납니다.

## 원본 2개 (설계만 가져왔고 코드는 복사하지 않았다)

| # | 원본 | 무엇을 가져왔나 | 라이선스 | 규모 | 최근 푸시 |
|---|---|---|---|---|---|
| 1 | [nginx/nginx-mcp-js](https://github.com/nginx/nginx-mcp-js) | **설정은 요청 속성으로 길을 정한다** — `Mcp-Method`·`Mcp-Name` 헤더와 `map` 으로 MCP 툴 요청을 갈라 보내는 사고 · **헤더와 본문이 다른 곳을 가리키면 사고**라는 관점 · 엣지에서 관측(access log·metrics)을 붙이는 태도 | Apache-2.0 | ★ 28 | 2026-10-20 |
| 2 | [YawLabs/caddy-mcp](https://github.com/YawLabs/caddy-mcp) | **라우트 표를 방어적으로 읽고, 바꾸기 전에 견준다** — 전체 설정 교체는 확인·스냅샷, ETag 로 덮어쓰기 방지, 도구 주석(readOnly/destructive) · "절반만 감싸고 오류를 삼키지 않는다" | MIT | ★ 15 | 2026-11-30 |

> 1번은 **MCP 요청을 nginx 로 라우팅하는 레시피**, 2번은 **Caddy 라우트/설정을 읽고
> 안전하게 바꾸는 MCP** 입니다. 이 도구는 그 사이를 가져갑니다 — **바꾸지 않고**,
> nginx 가 요청을 어디로 보낼지 계산하고, 바꾸기 전후를 견줍니다.
> 두 원본의 코드는 한 줄도 쓰지 않았고, 라이선스(Apache-2.0 · MIT)를 적어 둡니다.

## 재는 것 — 규칙 66종

| 영역 | 수 | 예 |
|---|---|---|
| 문법·구조 | 10 | `include` 없음 · 중복 location · server_name 충돌 · default_server 둘 · root+alias |
| 라우팅 | 15 | 정규식 proxy_pass URI · alias 탈출 · root 두 번 · try_files @없음 · rewrite 루프 · if 안 proxy_pass · 변수 proxy_pass resolver · 정규식 가림 |
| 헤더 | 13 | add_header 상속 · `always` 없음 · HSTS 없음/짧음/preload · CORS 중복 · Cache-Control 중복 · XFF 덮어쓰기 · `Host $http_host` |
| TLS | 10 | TLSv1/1.1 · 약한 cipher · 인증서 없음 · stapling resolver · 세션 캐시 · http→https 리디렉션 · `optional_no_ca` · upstream 검증 끔 |
| 한도·타임아웃 | 10 | 업로드 1m 기본 · SSE buffering · upstream keepalive HTTP/1.0 · 로그인 limit_req 없음 · worker_connections · keepalive 0 |
| upstream | 6 | 단일 server · `max_fails=0` · 전부 backup · https 인데 포트 없음 · 안 쓰는 upstream/map |
| 관측 | 2 | `access_log off` · `error_log crit` |

규칙 하나에 **왜 문제인지 · 어떻게 고치는지 · 근거 링크**를 붙였고,
`rule_catalog`·`explain_rule` 로 그 자리에서 꺼내 볼 수 있습니다.
이 도구는 **파일을 고치지 않습니다** — 고칠 순서(`fix_plan`)와 전후 비교만 냅니다.

## 툴 14개

```text
open_config · check · find_findings · resolve_request · list_servers · list_locations
header_flow · upstream_map · tls_summary · compare_configs · fix_plan
rule_catalog · explain_rule · overview
```

| 툴 | 답하는 질문 |
|---|---|
| `resolve_request` | `GET /api/v1/orders`, Host `shop.example.com` 은 어디로 가나 — server·location·handler·upstream·넘기는 URI |
| `header_flow` | 이 요청에 실제로 붙는 `add_header` 는 무엇이고, 상속으로 무엇이 지워졌나 |
| `list_locations` | 이 server 의 location 을 종류(`=`·`^~`·`~`·`@`)와 handler 로 |
| `compare_configs` | 고치기 전 → 후 점수·판정·해결된 규칙 |
| `fix_plan` | 무거운 것부터 고칠 순서 |

## 설치·실행

```bash
cd day-22-nginx-guard
pip install -e ".[dev]"          # 실측까지: pip install -e ".[dev,measure]"

nginx-guard check examples/before --limit 0
nginx-guard resolve examples/after --host shop.example.com --uri /api/users --port 443 --scheme https
nginx-guard headers examples/before --host shop.example.com --uri /api/x
nginx-guard compare examples/before examples/after
nginx-guard rules --area TLS
```

MCP 클라이언트 설정:

```json
{"mcpServers": {"nginx-guard": {
  "command": "python", "args": ["-m", "nginx_guard.server"],
  "env": {"NGINX_GUARD_DIR": "/path/to/nginx-configs"}
}}}
```

`NGINX_GUARD_DIR` 를 주면 경로가 그 폴더 안으로 제한됩니다. 이 서버는 **읽기 전용**이며
설정 파일을 쓰지 않고, `nginx -t` 를 대신 실행하지도 않습니다.

## 실측 — 공개 설정 40개와 실제 nginx 1.26.3

### 1) 실제 nginx 에 같은 요청을 보내 대조 (`tools/nginx_lab.py`)

Debian 패키지의 nginx **1.26.3** 바이너리를 풀어 비루트 포트에서 띄우고,
15개 설정·**39개 요청**에 대해 우리 계산과 실제 응답을 비교했습니다.

```text
$ NGINX_BIN=.../nginx python3 tools/nginx_lab.py
...
nginx nginx version: nginx/1.26.3
맞은 요청 39/39
```

- location 선택(=`^~`·정규식 순서·중첩), server_name(정확·`*.`·`.*`·정규식·default),
  `proxy_pass` URI 재작성 4가지(뒤 `/` 유무), `try_files`(파일·`=404`·named),
  `root`/`alias` 경로, `add_header` 상속·`always`·404, `rewrite last`, `if` 조건.
- 프록시 대상은 이 스크립트가 띄운 echo 서버라, 넘어간 경로를 그대로 볼 수 있습니다.

### 2) 공개 저장소 37곳·설정 40개 실측 (`tools/measure.py`)

```text
공개 저장소 37곳 · 설정 40개 · 지시어 1,286
우리 파서: 오류 없이 읽은 파일 39/40
독립 구현(crossplane 0.5.8) 대조: 38/39 동일
판정: 통과 21, 주의 9, 보류 9

많이 걸린 규칙
  37  server-tokens-on
  36  x-content-type-missing
  25  add-header-no-always
  11  add-header-inheritance
   9  upstream-single-no-backup
   9  worker-rlimit-missing
   8  sse-buffering-on
   6  hsts-missing
```

- 파서 충실도는 **독립 구현 [crossplane](https://pypi.org/project/crossplane/)** 과
  지시어 트리를 파일마다 비교해 쟀습니다(Lua 블록 본문 제외).
- 남은 1개는 `docker/nginx/*.template` 의 `${VAR}` 자리표시자 줄이라 읽지 못합니다(한계 참고).
- `include` 는 펼치지 않았습니다 — 남의 저장소 안 파일이라 우리에게는 없습니다.

### 3) before → after (`examples/`)

| | before | after |
|---|---|---|
| 점수·판정 | **0/100 · 보류** | **100/100 · 통과** |
| 막음 / 주의 / 참고 | 8 / 21 / 12 | 0 / 0 / 0 |
| 해결된 규칙 | — | **35개** |
| server / location | 3 / 14 | 2 / 11 |

before 에는 실제로 기동을 막는 것만 8개 있습니다 — `include` 없음, alias 탈출,
정규식 `proxy_pass` URI, `try_files @missing`, rewrite 루프, 변수 `proxy_pass` resolver 없음,
`root`+`alias`, 그리고 TLSv1·약한 cipher.

## 한계 — 모르는 것을 통과로 바꾸지 않는다

- **HTTP 만 실제 요청으로 검증했습니다.** TLS 리스너는 인증서가 필요해 규칙으로만 봅니다.
- **`map`·`if`·변수는 아는 것만 계산합니다.** 모르는 변수는 `$이름` 으로 남기고 "모른다"고 적습니다.
- **nginx 정규식은 PCRE, 여기는 Python `re`.** 문법이 다른 패턴은 "읽지 못했다"고 남깁니다.
- **정적 파일 존재는 `--root` 를 줬을 때만** 확인합니다. 안 주면 `try_files` 결과를 모른다고 남깁니다.
- **`include` 상대 경로는 설정 파일이 있는 폴더 기준**입니다 — nginx 기본 prefix(`/etc/nginx`)와 다를 수 있습니다.
- **`nginx -t` 를 대신 돌리지 않습니다.** 문법·의미를 직접 계산하고, 실제 nginx 대조는 `tools/nginx_lab.py` 로 따로 합니다.
- **파일을 고치지 않습니다.** 새 파일도 쓰지 않습니다.

## 파일

```text
nginx_guard/
  parser.py    렉서·파서 (따옴표·이스케이프·${}·include·Lua 블록)
  model.py     http → server → location, upstream·map, add_header 상속
  resolver.py  server/location 선택, rewrite·if, proxy_pass URI, try_files, 헤더
  rules.py     규칙 66종 카탈로그와 검사
  audit.py     점수·판정·비교
  report.py    CLI·MCP 공용 렌더러
  cli.py       check·resolve·headers·compare·rules…
  server.py    MCP 14툴 (stdio)
examples/before, examples/after
tools/fetch_corpus.py  공개 설정 40개 수집 (고정 목록·sha256)
tools/measure.py       crossplane 대조·코퍼스 감사
tools/nginx_lab.py     실제 nginx 1.26.3 과 39요청 대조
tests/                 312 tests
reels/                 reels-day22.mp4 생성기·검사기
```

## 라이선스

이 저장소의 코드는 **MIT**. 참고한 원본은
[nginx/nginx-mcp-js](https://github.com/nginx/nginx-mcp-js)(Apache-2.0)와
[YawLabs/caddy-mcp](https://github.com/YawLabs/caddy-mcp)(MIT)이며, 코드를 복사하지 않고
설계만 참고했습니다. `tools/measure.py` 가 쓰는 crossplane 은 MIT 라이선스의 별도 패키지입니다.
