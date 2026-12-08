"""규칙 카탈로그와 검사 — 58종.

규칙 하나에 **왜 문제인지 · 어떻게 고치는지 · 근거**를 붙인다. 검사는 설정을 고치지
않는다. 판정과 "고칠 순서"만 낸다.

규칙은 nginx 문서와 실제 동작(nginx 1.26.3)에서 확인한 것만 넣었다. 확인하지 못한
것은 규칙으로 만들지 않았다 — 모르는 것을 '통과'로 바꾸지 않는 것과 같은 이유다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .model import Directive, Location, Model, Server, Upstream
from .resolver import match_location

DOC = "https://nginx.org/en/docs/"


@dataclass
class Rule:
    id: str
    area: str
    severity: str
    title: str
    why: str
    fix: str
    ref: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)


def _r(id, area, severity, title, why, fix, ref="", tags=()) -> Rule:
    return Rule(id, area, severity, title, why, fix, ref, tags)


RULES: dict[str, Rule] = {r.id: r for r in [
    # ---------------------------------------------------------------- 문법·구조
    _r("syntax-error", "문법", "block", "설정을 읽다가 문법 오류를 만났다",
       "`;` 가 빠졌거나 `{`/`}` 짝이 맞지 않으면 nginx 는 기동하지 않습니다. 나머지 규칙의 판정도 이 줄 뒤에서는 믿을 수 없습니다.",
       "오류에 찍힌 파일·줄에서 `;` 와 중괄호를 맞춘다. `nginx -t` 로 다시 확인한다.", DOC + "beginners_guide.html"),
    _r("include-missing", "문법", "block", "`include` 가 가리키는 파일이 없다",
       "nginx 는 include 파일이 없으면 기동을 거부합니다. 빈 glob 도 마찬가지입니다.",
       "경로를 고치거나, 선택 파일이면 실제로 존재하는 파일만 include 한다.", DOC + "core_module.html#include"),
    _r("http-multiple", "문법", "block", "`http` 블록이 두 개다",
       "nginx 는 `http` 블록을 하나만 허용합니다. 두 번째부터는 통째로 무시되거나 기동이 실패합니다.",
       "include 로 합치고 `http` 는 하나만 둔다.", DOC + "ngx_http_core_module.html"),
    _r("server-outside-http", "문법", "block", "`http` 밖에 `server` 블록이 있다",
       "HTTP server 는 `http` 안에만 올 수 있습니다. 밖에 두면 `\"server\" directive is not allowed here` 로 기동이 실패합니다.",
       "`http { ... }` 안으로 옮긴다. stream 이면 `stream` 블록 안에 둔다.", DOC + "ngx_http_core_module.html#server"),
    _r("location-outside-server", "문법", "block", "`server` 밖에 `location` 이 있다",
       "location 은 server 안에서만 뜻이 있습니다. http 나 최상위에 두면 기동이 실패합니다.",
       "해당 location 을 server 블록 안으로 옮긴다.", DOC + "ngx_http_core_module.html#location"),
    _r("location-duplicate", "문법", "block", "같은 server 안에 같은 location 이 두 번 있다",
       "nginx 는 같은 이름의 location 을 중복으로 선언하면 `duplicate location` 으로 기동을 거부합니다.",
       "하나로 합치거나, 뜻이 다르면 `=`·`^~`·정규식으로 구분한다.", DOC + "ngx_http_core_module.html#location"),
    _r("server-name-conflict", "문법", "warn", "같은 포트에서 같은 server_name 이 겹친다",
       "nginx 는 뒤에 나온 server 를 무시하고 경고만 남깁니다. 고쳤다고 생각한 설정이 적용되지 않는 전형적인 경우입니다.",
       "한 이름은 한 server 에만 두고, 나머지는 다른 이름이나 default_server 로 나눈다.", DOC + "http/server_names.html"),
    _r("upstream-empty", "문법", "block", "`upstream` 에 server 가 하나도 없다",
       "server 가 없는 upstream 은 기동 단계에서 `no servers are inside upstream` 으로 실패합니다.",
       "`server 주소:포트;` 를 넣거나 upstream 블록을 지운다.", DOC + "http/ngx_http_upstream_module.html"),
    _r("upstream-duplicate", "문법", "block", "같은 이름의 `upstream` 이 두 개다",
       "upstream 이름은 http 블록 안에서 유일해야 합니다. 중복이면 `duplicate upstream` 으로 기동이 실패합니다.",
       "이름을 바꾸거나 하나로 합친다.", DOC + "http/ngx_http_upstream_module.html"),
    _r("root-and-alias", "문법", "block", "한 location 에 `root` 와 `alias` 가 같이 있다",
       "nginx 는 `alias` 를 `root` 의 중복으로 보고 `\"alias\" directive is duplicate, \"root\" directive was specified earlier` 로 기동을 거부합니다 (1.26.3 확인).",
       "한 location 에는 하나만 둔다. 경로를 붙이는 방식이면 `root`, 치환 방식이면 `alias`.", DOC + "ngx_http_core_module.html#alias"),

    # ---------------------------------------------------------------- 라우팅
    _r("proxy-pass-uri-regex", "라우팅", "block", "정규식 location 의 `proxy_pass` 에 URI 부분이 있다",
       "nginx 는 `location ~` 안에서 URI 가 붙은 proxy_pass 를 아예 거부합니다 — 기동 실패입니다. \"정규식으로 잡고 경로도 바꾸겠다\"는 마음이 만드는 대표적인 사고입니다.",
       "정규식 location 에서는 `proxy_pass http://backend;`(URI 없이)로 두고, 경로는 `rewrite` 로 바꾼다.", DOC + "http/ngx_http_proxy_module.html#proxy_pass"),
    _r("alias-traversal", "라우팅", "block", "`alias` 가 `/` 로 끝나는데 location 은 아니다 — 경로 탈출",
       "`location /img { alias /data/images/; }` 에서 `/img../etc/passwd` 는 `/data/images/../etc/passwd` 가 됩니다. URI 접두사가 디렉터리 경계가 아니어서 상위로 올라갑니다.",
       "location 도 `/` 로 끝내고(`location /img/`) alias 도 `/` 로 끝낸다. 또는 `root` 로 바꾼다.", "https://nginx.org/en/docs/http/ngx_http_core_module.html#alias"),
    _r("alias-slash-mismatch", "라우팅", "warn", "`alias` 와 location 의 `/` 가 어긋난다",
       "`location /img/ { alias /data/images; }` 는 `/img/a.png` 를 `/data/imagesa.png` 로 찾습니다. 파일이 없어 404 가 나고, 원인은 경로 한 글자입니다.",
       "alias 끝에 `/` 를 붙여 location 의 `/` 와 맞춘다.", "https://nginx.org/en/docs/http/ngx_http_core_module.html#alias"),
    _r("root-in-location-doubles", "라우팅", "warn", "location 안 `root` 가 URI 접두사를 한 번 더 붙인다",
       "`location /static/ { root /srv/static; }` 는 `/srv/static/static/...` 를 찾습니다. `root` 는 URI 전체를 뒤에 붙이기 때문입니다.",
       "`alias /srv/static/;` 로 바꾸거나 `root /srv;` 로 상위를 가리킨다.", DOC + "ngx_http_core_module.html#root"),
    _r("try-files-named-missing", "라우팅", "block", "`try_files` 가 없는 named location 을 부른다",
       "마지막 인자가 `@app` 인데 그 이름의 location 이 없으면 요청은 500 으로 끝납니다. 기동은 성공해서 더 늦게 발견됩니다.",
       "`location @app { ... }` 을 같은 server 안에 만든다.", DOC + "ngx_http_core_module.html#try_files"),
    _r("try-files-fallback-missing", "라우팅", "warn", "`try_files` 의 마지막 URI 를 받을 location 이 없다",
       "마지막 인자는 내부 리디렉션이라 다시 location 을 찾습니다. 맞는 location 이 없으면 404 입니다.",
       "`location /` 같은 받는 곳을 두거나, 마지막을 `=404` 로 명시한다.", DOC + "ngx_http_core_module.html#try_files"),
    _r("rewrite-identity-loop", "라우팅", "block", "`rewrite` 가 같은 URI 로 되돌린다 — 무한 루프",
       "`rewrite ^/(.*)$ /$1 last;` 는 URI 를 바꾸지 않으면서 location 탐색을 다시 시작합니다. nginx 는 10바퀴 뒤 500 을 냅니다.",
       "정말 바뀌는 부분만 치환하거나, 루프를 끊는 조건을 둔다.", DOC + "http/ngx_http_rewrite_module.html#rewrite"),
    _r("if-proxy-pass", "라우팅", "warn", "`if` 안에 `proxy_pass` 가 있다 — if is evil",
       "`if` 블록은 rewrite 단계에서 실행되고, 그 안의 proxy_pass 는 location 의 설정과 다르게 동작할 수 있습니다. nginx 문서가 \"If is Evil\" 로 따로 경고합니다.",
       "조건마다 `location` 을 나누거나 `map` 으로 변수를 만들어 proxy_pass 는 한 곳에 둔다.", "https://www.nginx.com/resources/wiki/start/topics/depth/ifisevil/"),
    _r("proxy-pass-variable-no-resolver", "라우팅", "block", "변수 `proxy_pass` 인데 `resolver` 가 없다",
       "주소에 변수가 들어가면 nginx 는 기동 때 DNS 를 풀 수 없어 요청 때 풀어야 합니다. `resolver` 가 없으면 `no resolver defined to resolve ...` 로 502 가 납니다.",
       "`resolver 127.0.0.53 valid=30s;` 같은 지시어를 http·server·location 중 한 곳에 둔다.", DOC + "http/ngx_http_core_module.html#resolver"),
    _r("upstream-resolve-no-resolver", "라우팅", "block", "upstream `server ... resolve` 인데 resolver 가 없다",
       "`resolve` 파라미터는 이름을 주기적으로 다시 풀겠다는 뜻입니다. resolver 가 없으면 그 이름을 풀 수 없습니다.",
       "http 블록에 `resolver` 를 두거나 `resolve` 를 뺀다.", DOC + "http/ngx_http_upstream_module.html#resolve"),
    _r("location-child-of-regex", "라우팅", "block", "정규식·exact·named location 안에 location 을 중첩했다",
       "nginx 는 `=`(exact)·`~`(정규식)·`@`(named) location 안의 중첩을 거부합니다 — `location \"/b\" cannot be inside the exact location` 또는 `is outside location` (1.26.3 확인).",
       "중첩은 prefix location 안에서만 쓴다. 정규식은 prefix 로 풀거나 중첩을 없앤다.", DOC + "ngx_http_core_module.html#location"),
    _r("server-name-underscore", "라우팅", "info", "`server_name _;` 는 catch-all 이 아니다",
       "`_` 는 그냥 매치되지 않는 이름입니다. catch-all 은 `default_server` 가 합니다. 첫 server 라서 우연히 받고 있을 수 있습니다.",
       "의도가 catch-all 이면 `listen 80 default_server;` 로 명시한다.", DOC + "http/server_names.html"),
    _r("default-server-duplicate", "라우팅", "block", "같은 listen 에 `default_server` 가 둘이다",
       "nginx 는 같은 주소·포트에 default_server 를 하나만 허용하고, 둘이면 `a duplicate default server` 로 기동을 거부합니다.",
       "하나만 default_server 로 두고 나머지는 server_name 으로 구분한다.", DOC + "http/ngx_http_core_module.html#listen"),
    _r("server-block-no-listen", "라우팅", "info", "`listen` 이 없는 server 블록",
       "listen 이 없으면 nginx 는 80 으로 가정합니다. 의도한 포트가 아니면 조용히 다른 곳에서 받습니다.",
       "`listen 80;` 처럼 포트를 명시한다.", DOC + "http/ngx_http_core_module.html#listen"),
    _r("location-shadowed", "라우팅", "info", "정규식 location 이 앞선 정규식에 가려진다",
       "정규식은 설정 순서대로 처음 맞는 것이 이깁니다. 뒤에 쓴 더 구체적인 정규식은 앞의 넓은 정규식이 먼저 맞으면 실행되지 않습니다.",
       "좁은 정규식을 위로 올리거나 prefix·`^~` 로 나눈다.", DOC + "ngx_http_core_module.html#location"),

    # ---------------------------------------------------------------- 헤더
    _r("add-header-inheritance", "헤더", "warn", "자식 location 의 `add_header` 가 부모 헤더를 전부 지운다",
       "nginx 의 `add_header` 는 자식 층에 하나라도 있으면 부모 층 것을 **전부** 물려주지 않습니다. 보안 헤더를 server 에 두고 location 에 캐시 헤더 하나를 추가하면 보안 헤더가 사라집니다.",
       "자식에도 필요한 헤더를 다시 쓰거나, `include` 스니펫으로 같은 목록을 공유한다.", DOC + "http/ngx_http_headers_module.html#add_header"),
    _r("add-header-no-always", "헤더", "warn", "`add_header` 에 `always` 가 없다 — 오류 응답에는 안 붙는다",
       "`add_header` 는 기본적으로 200·201·204·206·301·302·303·304·307·308 에만 붙습니다. 404·500 응답에는 헤더가 빠집니다.",
       "오류에도 필요하면 마지막 인자로 `always` 를 붙인다.", DOC + "http/ngx_http_headers_module.html#add_header"),
    _r("hsts-missing", "헤더", "warn", "TLS server 인데 HSTS 가 없다",
       "HSTS 가 없으면 첫 요청은 평문 http 로 나갈 수 있고, 그 요청은 가로챌 수 있습니다.",
       "`add_header Strict-Transport-Security \"max-age=31536000; includeSubDomains\" always;` 를 https server 에 둔다.", "https://developer.mozilla.org/docs/Web/HTTP/Headers/Strict-Transport-Security"),
    _r("hsts-short-max-age", "헤더", "warn", "HSTS `max-age` 가 180일보다 짧다",
       "짧은 max-age 는 브라우저가 https 를 기억하는 기간을 줄여 다운그레이드 공격 창을 넓힙니다.",
       "최소 `max-age=15552000`(180일), 가능하면 31536000(1년)으로 둔다.", "https://hstspreload.org/"),
    _r("hsts-preload-no-subdomains", "헤더", "warn", "HSTS `preload` 인데 `includeSubDomains` 가 없다",
       "preload 목록에 오르려면 `includeSubDomains` 가 필요하고, 빠지면 브라우저가 목록에 넣지 않습니다.",
       "`max-age=31536000; includeSubDomains; preload` 로 맞춘다.", "https://hstspreload.org/"),
    _r("cors-duplicate", "헤더", "warn", "nginx 와 upstream 이 CORS 헤더를 둘 다 붙일 수 있다",
       "`Access-Control-Allow-Origin` 이 두 번 나가면 브라우저는 요청을 거부합니다. 프록시가 붙이면서 앱도 붙이는 경우가 흔합니다.",
       "앱이 붙이면 nginx 에서는 `proxy_hide_header Access-Control-Allow-Origin;` 로 지우거나, 한쪽에서만 붙인다.", "https://developer.mozilla.org/docs/Web/HTTP/CORS"),
    _r("cache-control-duplicate", "헤더", "warn", "`expires` 와 upstream 의 `Cache-Control` 이 겹친다",
       "nginx 의 `expires` 는 `Expires`·`Cache-Control` 을 붙이는데, upstream 이 이미 `Cache-Control` 을 보내면 두 줄이 나가고 캐시는 더 제한적인 쪽을 따릅니다.",
       "`proxy_hide_header Cache-Control;` 로 upstream 값을 지우거나, 캐시는 앱에서만 정한다.", DOC + "http/ngx_http_headers_module.html#expires"),
    _r("x-forwarded-for-overwrite", "헤더", "warn", "`X-Forwarded-For` 를 `$remote_addr` 로 덮어쓴다",
       "앞단 프록시가 남긴 클라이언트 IP 체인이 사라지고, 바로 앞 홉의 IP 만 남습니다. 감사·레이트리밋이 프록시 IP 를 보게 됩니다.",
       "`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` 로 덧붙인다.", DOC + "http/ngx_http_proxy_module.html#proxy_set_header"),
    _r("host-header-http-host", "헤더", "warn", "`Host $http_host` 는 빈 값이 될 수 있다",
       "HTTP/1.0 처럼 Host 가 없는 요청에서는 `$http_host` 가 비어 upstream 이 엉뚱한 가상호스트를 고릅니다. `$host` 는 server_name/default 로 채웁니다.",
       "`proxy_set_header Host $host;` 로 바꾼다 (포트까지 보존하려면 `$host:$server_port`).", DOC + "http/ngx_http_proxy_module.html#proxy_set_header"),
    _r("server-tokens-on", "헤더", "info", "`server_tokens` 가 켜져 있다",
       "응답의 `Server: nginx/x.y.z` 와 오류 페이지가 버전을 알려 줍니다. 알려진 버전별 취약점 스캔의 표적이 됩니다.",
       "http 블록에 `server_tokens off;` 를 둔다.", DOC + "http/ngx_http_core_module.html#server_tokens"),
    _r("x-content-type-missing", "헤더", "info", "`X-Content-Type-Options: nosniff` 가 없다",
       "브라우저가 Content-Type 을 무시하고 내용으로 형식을 추측하면, 업로드된 파일이 스크립트로 실행될 수 있습니다.",
       "`add_header X-Content-Type-Options nosniff always;` 를 공통 스니펫에 둔다.", "https://developer.mozilla.org/docs/Web/HTTP/Headers/X-Content-Type-Options"),
    _r("gzip-no-vary", "헤더", "warn", "`gzip on` 인데 `gzip_vary` 가 없다",
       "gzip 을 지원하지 않는 클라이언트가 캐시된 gzip 응답을 받을 수 있습니다. 캐시가 Vary 로 갈라지지 않습니다.",
       "`gzip_vary on;` 을 함께 둔다.", DOC + "http/ngx_http_gzip_module.html#gzip_vary"),
    _r("expires-html", "헤더", "info", "HTML 에 `expires` 를 길게 준다",
       "HTML 은 배포마다 바뀌는데 캐시가 길면 사용자는 옛 화면과 옛 자산 해시를 봅니다.",
       "HTML 은 `expires -1` 또는 짧게, 해시가 붙은 정적 자산만 길게 준다.", DOC + "http/ngx_http_headers_module.html#expires"),

    # ---------------------------------------------------------------- TLS
    _r("tls-old-protocol", "TLS", "block", "`ssl_protocols` 에 TLSv1·TLSv1.1 이 있다",
       "두 프로토콜은 폐기됐고 주요 브라우저가 이미 거부합니다. 남겨 두면 오래된 공격 표면만 늘어납니다.",
       "`ssl_protocols TLSv1.2 TLSv1.3;` 로 둔다.", DOC + "http/ngx_http_ssl_module.html#ssl_protocols"),
    _r("tls-weak-ciphers", "TLS", "block", "`ssl_ciphers` 에 약한 암호가 있다",
       "RC4·3DES·DES·NULL·EXPORT·MD5 계열은 깨졌거나 권장되지 않습니다.",
       "`ssl_ciphers 'ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:...';` 처럼 AEAD 만 남긴다.", "https://ssl-config.mozilla.org/"),
    _r("tls-cert-missing", "TLS", "block", "`listen ... ssl` 인데 인증서가 없다",
       "nginx 는 ssl listener 에 `ssl_certificate` 가 없으면 `no \"ssl_certificate\" is defined for the \"listen ... ssl\" directive` 로 기동을 거부합니다.",
       "server 안에 `ssl_certificate`·`ssl_certificate_key` 를 둔다.", DOC + "http/ngx_http_ssl_module.html#ssl_certificate"),
    _r("tls-stapling-no-resolver", "TLS", "warn", "`ssl_stapling on` 인데 `resolver` 가 없다",
       "OCSP 응답을 받을 DNS 가 없어 stapling 이 조용히 실패합니다.",
       "`resolver` 를 두거나 stapling 을 끈다.", DOC + "http/ngx_http_ssl_module.html#ssl_stapling"),
    _r("tls-session-cache-missing", "TLS", "info", "`ssl_session_cache` 가 없다",
       "세션 재사용이 없으면 핸드셰이크가 매번 일어나 지연과 CPU 가 늘어납니다.",
       "`ssl_session_cache shared:SSL:10m; ssl_session_timeout 1d;` 를 둔다.", DOC + "http/ngx_http_ssl_module.html#ssl_session_cache"),
    _r("tls-http-redirect-missing", "TLS", "warn", "http → https 리디렉션이 없다",
       "TLS server 만 있어도 80 포트가 열려 있으면 평문 요청이 그대로 처리됩니다. HSTS 의 첫 요청도 이 문으로 들어옵니다.",
       "80 server 에 `return 301 https://$host$request_uri;` 를 둔다.", DOC + "http/ngx_http_rewrite_module.html#return"),
    _r("tls-verify-client-optional", "TLS", "warn", "`ssl_verify_client optional_no_ca`",
       "클라이언트 인증서를 요청하지만 검증하지 않습니다. 앱이 `$ssl_client_verify` 를 확인하지 않으면 아무 인증서나 통과합니다.",
       "`on` + `ssl_client_certificate` 로 검증하거나, 인증서가 필요 없으면 `off` 로 끈다.", DOC + "http/ngx_http_ssl_module.html#ssl_verify_client"),
    _r("tls-proxy-verify-off", "TLS", "warn", "`proxy_ssl_verify off` 로 upstream 인증서를 확인하지 않는다",
       "중간자가 upstream 을 사칭해도 nginx 가 알아채지 못합니다.",
       "`proxy_ssl_verify on;` 과 `proxy_ssl_trusted_certificate` 를 둔다.", DOC + "http/ngx_http_proxy_module.html#proxy_ssl_verify"),
    _r("tls-listen-http2-deprecated", "TLS", "info", "`listen ... http2` 는 1.25.1 부터 폐기 예정 표기",
       "nginx 1.25.1 은 `http2 on;` 을 권장하고 `listen ... http2` 는 경고를 냅니다. 지금은 동작하지만 다음 메이저에서 바뀔 수 있습니다.",
       "`listen 443 ssl;` + `http2 on;` 으로 나눈다.", DOC + "http/ngx_http_v2_module.html#http2"),
    _r("hsts-over-http", "TLS", "warn", "평문 http server 에 HSTS 를 붙였다",
       "브라우저는 http 로 받은 HSTS 헤더를 무시합니다. 붙였다고 안전해지지 않고, 설정을 봤다고 착각하게 됩니다.",
       "HSTS 는 https server 에만 두고, http 는 `return 301 https://...` 로 보낸다.", "https://developer.mozilla.org/docs/Web/HTTP/Headers/Strict-Transport-Security"),

    # ---------------------------------------------------------------- 한도·타임아웃
    _r("upload-body-default", "한도", "warn", "업로드 location 인데 `client_max_body_size` 가 기본값(1m)",
       "nginx 기본값은 1MB 입니다. 1MB 를 넘는 업로드는 413 으로 끝나고, 앱 로그에는 아무것도 남지 않습니다.",
       "업로드 location 에 `client_max_body_size 20m;` 처럼 필요한 만큼 준다.", DOC + "http/ngx_http_core_module.html#client_max_body_size"),
    _r("sse-buffering-on", "한도", "warn", "SSE·WebSocket 경로인데 `proxy_buffering` 이 켜져 있다",
       "프록시가 응답을 모아 두면 이벤트가 실시간으로 오지 않고, 연결이 끊긴 것처럼 보입니다.",
       "해당 location 에 `proxy_buffering off; proxy_cache off; proxy_read_timeout 1h;` 를 둔다.", DOC + "http/ngx_http_proxy_module.html#proxy_buffering"),
    _r("upstream-keepalive-no-http11", "한도", "warn", "upstream `keepalive` 인데 `proxy_http_version 1.1` 이 없다",
       "upstream keepalive 는 HTTP/1.1 에서만 동작합니다. 기본값 1.0 이면 연결이 매번 새로 열립니다.",
       "`proxy_http_version 1.1;` 과 `proxy_set_header Connection \"\";` 를 함께 둔다.", DOC + "http/ngx_http_upstream_module.html#keepalive"),
    _r("auth-no-limit-req", "한도", "warn", "로그인·토큰 경로에 `limit_req` 가 없다",
       "비밀번호 대입과 토큰 발급은 요청 수가 곧 공격 비용입니다. 레이트리밋이 없으면 앱이 전부 맞습니다.",
       "`limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;` 과 location 의 `limit_req zone=auth burst=5 nodelay;`.", DOC + "http/ngx_http_limit_req_module.html"),
    _r("worker-connections-low", "한도", "info", "`worker_connections` 가 1024 미만이다",
       "동시 연결 수의 상한입니다. keepalive 가 켜진 프록시에서는 연결 하나가 upstream 까지 두 개를 씁니다.",
       "`worker_connections 2048;` 이상으로 올리고 `worker_rlimit_nofile` 도 함께 본다.", DOC + "ngx_core_module.html#worker_connections"),
    _r("worker-rlimit-missing", "한도", "info", "`worker_rlimit_nofile` 이 없다",
       "worker_connections 가 크면 파일 디스크립터 한도에 먼저 걸립니다. 연결은 2배(클라이언트+upstream)로 계산합니다.",
       "`worker_rlimit_nofile 8192;` 처럼 worker_connections 의 2배 이상을 준다.", DOC + "ngx_core_module.html#worker_rlimit_nofile"),
    _r("keepalive-timeout-zero", "한도", "warn", "`keepalive_timeout 0` — keepalive 를 끈다",
       "매 요청마다 TCP·TLS 핸드셰이크가 다시 일어나 지연이 늘고, 모바일에서는 체감이 큽니다.",
       "`keepalive_timeout 65;` 정도로 둔다.", DOC + "http/ngx_http_core_module.html#keepalive_timeout"),
    _r("send-timeout-high", "한도", "info", "`send_timeout` 이 60초를 넘는다",
       "느린 클라이언트가 worker 를 오래 붙잡습니다.",
       "`send_timeout 10s;`~`30s` 로 줄인다.", DOC + "http/ngx_http_core_module.html#send_timeout"),
    _r("proxy-read-timeout-low", "한도", "info", "`proxy_read_timeout` 이 10초 미만이다",
       "upstream 이 느릴 때 정상 요청도 504 가 됩니다.",
       "기본 60s 를 유지하거나, 느린 API 는 늘린다.", DOC + "http/ngx_http_proxy_module.html#proxy_read_timeout"),
    _r("client-max-body-zero", "한도", "info", "`client_max_body_size 0` — 본문 크기 제한 없음",
       "누구나 큰 본문을 보내 디스크와 대역폭을 채울 수 있습니다.",
       "정말 필요한 경로에만 0 을 쓰고, 나머지는 작은 값을 준다.", DOC + "http/ngx_http_core_module.html#client_max_body_size"),

    # ---------------------------------------------------------------- upstream·관측
    _r("upstream-single-no-backup", "upstream", "info", "upstream server 가 하나뿐이다",
       "그 한 대가 죽으면 upstream 전체가 죽습니다. 프록시가 SPOF 가 됩니다.",
       "두 대 이상 두거나, 단일이면 `proxy_next_upstream`·`error_page` 로 대체를 준비한다.", DOC + "http/ngx_http_upstream_module.html"),
    _r("upstream-max-fails-zero", "upstream", "warn", "`max_fails=0` — 실패를 세지 않는다",
       "죽은 server 로 계속 보내며 매 요청이 timeout 을 기다립니다.",
       "`max_fails=3 fail_timeout=10s` 처럼 둔다.", DOC + "http/ngx_http_upstream_module.html#max_fails"),
    _r("upstream-all-backup", "upstream", "warn", "upstream 의 모든 server 가 `backup` 이다",
       "backup 만 있으면 주 server 가 없어 첫 요청이 실패할 수 있습니다.",
       "backup 아닌 server 를 하나 이상 둔다.", DOC + "http/ngx_http_upstream_module.html#backup"),
    _r("upstream-https-no-port", "upstream", "warn", "https upstream 인데 server 에 포트가 없다",
       "포트를 생략하면 80 으로 갑니다. https 로 80 에 붙으면 TLS 핸드셰이크가 실패합니다.",
       "`server 10.0.0.5:443;` 처럼 포트를 명시한다.", DOC + "http/ngx_http_upstream_module.html#server"),
    _r("upstream-unused", "upstream", "info", "`upstream` 이 어디서도 쓰이지 않는다",
       "쓰지 않는 upstream 은 오해를 만듭니다. 이름이 비슷한 다른 upstream 을 고쳤다고 착각하기 쉽습니다.",
       "지우거나, 실제로 proxy_pass 에서 가리킨다.", DOC + "http/ngx_http_upstream_module.html"),
    _r("map-unused", "upstream", "info", "`map` 이 어디서도 쓰이지 않는다",
       "쓰지 않는 map 은 죽은 설정입니다.",
       "지우거나 변수를 실제로 참조한다.", DOC + "http/ngx_http_map_module.html"),
    _r("access-log-off", "관측", "info", "`access_log off` — 요청 기록이 없다",
       "장애 때 \"어떤 요청이 들어왔나\"를 볼 수 없습니다. 프록시에서는 특히 치명적입니다.",
       "최소한 오류·느린 요청은 남긴다. 개인정보가 있으면 필드를 줄인다.", DOC + "http/ngx_http_log_module.html#access_log"),
    _r("error-log-level-high", "관측", "info", "`error_log` 레벨이 crit 이상이다",
       "warn·error 급의 단서를 놓칩니다. upstream 오류는 error 로 남습니다.",
       "`error_log /var/log/nginx/error.log warn;` 로 둔다.", DOC + "ngx_core_module.html#error_log"),
]}

AREAS = ["문법", "라우팅", "헤더", "TLS", "한도", "upstream", "관측"]


@dataclass
class Finding:
    rule: str
    area: str
    severity: str
    title: str
    where: str
    evidence: str = ""
    fix: str = ""
    ref: str = ""
    weight: int = 0

    @property
    def location(self) -> str:
        return self.where


def _f(rule_id: str, where: str, evidence: str = "") -> Finding:
    rule = RULES[rule_id]
    return Finding(rule_id, rule.area, rule.severity, rule.title, where, evidence, rule.fix, rule.ref)


def _arg(directive: Directive, index: int = 0, default: str = "") -> str:
    return directive.args[index] if len(directive.args) > index else default


def _servers_and_locations(model: Model):
    for server in model.servers:
        yield server, None
        for loc in server.iter_locations():
            yield server, loc


def _all_locations(model: Model) -> list[tuple[Server, Location]]:
    return [(s, loc) for s, loc in _servers_and_locations(model) if loc is not None]


def _http_own(model: Model, name: str) -> list[Directive]:
    return [d for d in model.http_directives if d.name == name]


def _arg_in_any(model: Model, name: str, needle: str) -> list[Directive]:
    return [d for d in model.find(name) if needle in " ".join(d.args)]


def _has_resolver(model: Model, server: Server | None, location: Location | None) -> bool:
    if location is not None:
        for level in reversed(location.chain()):
            if level.own("resolver"):
                return True
    if server is not None and server.own("resolver"):
        return True
    return bool(_http_own(model, "resolver"))


def _proxy_has_uri(arg: str) -> bool:
    """`http://backend` 는 URI 없음, `http://backend/` 는 URI 있음(치환)."""
    match = re.match(r"^[a-z][a-z0-9+.-]*://[^/]*(.*)$", arg, re.IGNORECASE)
    if not match:
        return False
    rest = match.group(1)
    return rest.startswith("/") or rest.startswith("?")


def _effective_headers(server: Server, location: Location | None) -> list[Directive]:
    if location is not None:
        return location.effective("add_header")
    return server.effective("add_header")


def _header_names(directives: list[Directive]) -> set[str]:
    return {_arg(d, 0).lower() for d in directives if d.args}


def _parse_hsts(value: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in value.split(";"):
        if "=" in part:
            key, _, val = part.partition("=")
            out[key.strip().lower()] = val.strip()
        elif part.strip():
            out[part.strip().lower()] = ""
    return out


# ================================================================== 검사

def check_syntax(model: Model) -> list[Finding]:
    out: list[Finding] = []
    seen_include = set()
    for error in model.errors:
        if error.kind == "include":
            key = (error.file, error.line, error.message)
            if key not in seen_include:
                seen_include.add(key)
                out.append(_f("include-missing", f"{error.file}:{error.line}", error.message))
        else:
            out.append(_f("syntax-error", f"{error.file}:{error.line}:{error.col}", error.message))
    http_blocks = [d for d in model.loaded.directives if d.name == "http"]
    if len(http_blocks) > 1:
        out.append(_f("http-multiple", f"{http_blocks[1].file}:{http_blocks[1].line}",
                      f"`http` 블록 {len(http_blocks)}개"))
    for directive in model.loaded.directives:
        if directive.name == "server" and not http_blocks:
            out.append(_f("server-outside-http", directive.where()))
    for directive in model.all_directives():
        parent_is_server = any(directive in (s.block or []) for s in http_blocks)
        # all_directives 는 펼친 트리라 부모를 모른다 — model 에서 직접 찾는다
    for server in model.servers:
        seen_locations: dict[tuple[str, str], Location] = {}
        for loc in server.iter_locations():
            key = ("prefix" if loc.modifier in ("", "^~") else loc.modifier, loc.pattern)
            if key in seen_locations:
                out.append(_f("location-duplicate", f"{loc.file}:{loc.line}",
                              f"{loc.short} (앞: {seen_locations[key].file}:{seen_locations[key].line})"))
            else:
                seen_locations[key] = loc
        if not server.own("listen"):
            out.append(_f("server-block-no-listen", f"{server.file}:{server.line}", server.label))
        if server.own("root") and server.own("alias"):
            out.append(_f("root-and-alias", f"{server.file}:{server.line}"))
    for loc in [loc for _, loc in _all_locations(model)]:
        if loc.own("root") and loc.own("alias"):
            out.append(_f("root-and-alias", f"{loc.file}:{loc.line}", loc.short))
    # http/server 밖의 location
    def walk(directives: list[Directive], context: str, file: str = "") -> None:
        for directive in directives:
            if directive.name == "location" and context not in ("server", "location"):
                out.append(_f("location-outside-server", f"{directive.file}:{directive.line}",
                              f"{context} 안"))
            if directive.name == "server" and context not in ("http", "stream"):
                out.append(_f("server-outside-http", f"{directive.file}:{directive.line}", f"{context} 안"))
            if directive.block is not None:
                nxt = directive.name if directive.name in ("http", "server", "location", "stream") else context
                walk(directive.block, nxt, directive.file)
    walk(model.loaded.directives, "root")
    # upstream
    names: dict[str, Upstream] = {}
    for up in model.upstreams:
        if not up.servers:
            out.append(_f("upstream-empty", f"{up.file}:{up.line}", up.name))
        if up.name in names:
            out.append(_f("upstream-duplicate", f"{up.file}:{up.line}", up.name))
        names[up.name] = up
    # server_name 충돌 — 포트·이름이 같은데 다른 server
    seen_names: dict[tuple[int, str], Server] = {}
    for server in model.servers:
        for port in server.ports:
            for name in server.names:
                low = name.lower()
                if not low or low == "_" or low.startswith("~") or "*" in low:
                    continue
                key = (port, low)
                if key in seen_names and seen_names[key] is not server:
                    other = seen_names[key]
                    out.append(_f("server-name-conflict", f"{server.file}:{server.line}",
                                  f"{low} @ {port} — 앞 server {other.file}:{other.line}"))
                else:
                    seen_names[key] = server
    # default_server 중복
    defaults: dict[tuple[str, int], Server] = {}
    for server, listen in [(s, l) for s in model.servers for l in s.listens]:
        if not listen.default_server:
            continue
        key = (listen.address, listen.port)
        if key in defaults and defaults[key] is not server:
            out.append(_f("default-server-duplicate", f"{server.file}:{server.line}",
                          f"{listen.label} — 앞 default {defaults[key].file}:{defaults[key].line}"))
        else:
            defaults[key] = server
    return out


def check_routing(model: Model) -> list[Finding]:
    out: list[Finding] = []
    for server, loc in _all_locations(model):
        # 정규식 location 의 proxy_pass URI
        for proxy in loc.own("proxy_pass"):
            if loc.modifier in ("~", "~*") and proxy.args and _proxy_has_uri(proxy.args[0]):
                out.append(_f("proxy-pass-uri-regex", proxy.where(), proxy.text()))
            if proxy.args and "$" in proxy.args[0] and not _has_resolver(model, server, loc):
                out.append(_f("proxy-pass-variable-no-resolver", proxy.where(), proxy.text()))
        # alias
        alias = loc.one("alias")
        if alias and loc.modifier in ("", "^~") and loc.pattern.endswith("/") != alias.endswith("/"):
            if alias.endswith("/"):
                out.append(_f("alias-traversal", f"{loc.file}:{loc.line}",
                              f"{loc.label} → alias {alias}"))
            else:
                out.append(_f("alias-slash-mismatch", f"{loc.file}:{loc.line}",
                              f"{loc.label} → alias {alias}"))
        # root 두 번 붙이기
        root = loc.one("root")
        if root and loc.pattern not in ("/", "") and not loc.own("alias"):
            last = loc.pattern.rstrip("/").rsplit("/", 1)[-1]
            if last and root.rstrip("/").rsplit("/", 1)[-1] == last:
                out.append(_f("root-in-location-doubles", f"{loc.file}:{loc.line}",
                              f"{loc.label} → root {root}"))
        # try_files
        for tf in loc.own("try_files"):
            if not tf.args:
                continue
            last = tf.args[-1]
            if last.startswith("@"):
                if server.named_location(last) is None:
                    out.append(_f("try-files-named-missing", tf.where(), tf.text()))
            elif not last.startswith("="):
                found, _ = match_location(server.locations, last)
                if found is None:
                    out.append(_f("try-files-fallback-missing", tf.where(), tf.text()))
        # rewrite 무한 루프 (같은 URI 로 되돌리는 흔한 형태)
        for rw in loc.own("rewrite"):
            if len(rw.args) >= 2:
                pattern, replacement = rw.args[0], rw.args[1]
                flag = rw.args[2] if len(rw.args) > 2 else ""
                if flag in ("last", "break") and _identity_rewrite(pattern, replacement):
                    out.append(_f("rewrite-identity-loop", rw.where(), rw.text()))
        # if 안 proxy_pass
        for cond in loc.own("if"):
            for child in cond.block or []:
                if child.name in ("proxy_pass", "fastcgi_pass"):
                    out.append(_f("if-proxy-pass", child.where(), cond.text() + " { ... }"))
        # 중첩 위치
        if loc.parent is not None and loc.parent.modifier in ("~", "~*", "@", "="):
            out.append(_f("location-child-of-regex", f"{loc.file}:{loc.line}",
                          f"{loc.short} ⊂ {loc.parent.short}"))
    # upstream resolve
    for up in model.upstreams:
        for srv in up.servers:
            if "resolve" in srv.params and not (_http_own(model, "resolver")):
                out.append(_f("upstream-resolve-no-resolver", f"{srv.file}:{srv.line}",
                              f"upstream {up.name} → {srv.address} resolve"))
    # server_name _
    for server in model.servers:
        if server.names == ["_"] and not server.is_default():
            out.append(_f("server-name-underscore", f"{server.file}:{server.line}", "server_name _;"))
    # 정규식 가림
    for server in model.servers:
        regex_locations = [loc for loc in server.locations if loc.modifier in ("~", "~*")]
        for i, earlier in enumerate(regex_locations):
            for later in regex_locations[i + 1:]:
                sample = _sample_for(later.pattern)
                if sample and re.search(earlier.pattern, sample) is not None:
                    out.append(_f("location-shadowed", f"{later.file}:{later.line}",
                                  f"{later.short} 는 {earlier.short} 뒤에 있어 도달하지 못합니다"))
    return out


def _identity_rewrite(pattern: str, replacement: str) -> bool:
    if pattern in ("^/(.*)$", "^/(.*)", "^(.*)$", "^/?(.*)$"):
        return replacement in ("/$1", "/${1}", "$1", "/$1?")
    if pattern.startswith("^") and "$" not in pattern:
        return replacement == pattern[1:]
    return False


def _sample_for(pattern: str) -> str:
    """정규식이 겹치는지 보기 위한 표본 — 완벽하지 않다."""
    base = pattern.strip("^$")
    base = base.replace("\\/", "/").replace(".*", "x").replace(".+", "x")
    base = re.sub(r"\[[^\]]*\]", "x", base)
    base = re.sub(r"\([^)]*\)", "x", base)
    base = base.replace("\\", "")
    if not base.startswith("/"):
        base = "/" + base
    return base or "/"


def check_headers(model: Model) -> list[Finding]:
    out: list[Finding] = []
    # add_header 상속
    for server, loc in _all_locations(model):
        own = loc.own("add_header")
        if not own:
            continue
        parent_headers: list[Directive] = []
        if loc.parent is not None:
            parent_headers = loc.parent.effective("add_header")
        else:
            parent_headers = server.effective("add_header")
        dropped = _header_names(parent_headers) - _header_names(own)
        if dropped:
            out.append(_f("add-header-inheritance", f"{loc.file}:{loc.line}",
                          f"{loc.short} 의 add_header 가 부모의 {', '.join(sorted(dropped))} 를 지웁니다"))
    for server, loc in _servers_and_locations(model):
        target = loc if loc is not None else server
        headers = _effective_headers(server, loc)
        errors_possible = False
        if loc is not None:
            errors_possible = any(tf.args and tf.args[-1].startswith("=4") for tf in loc.own("try_files"))
            errors_possible = errors_possible or any(d.name == "return" and d.args and d.args[0][:1] in "45"
                                                     for d in loc.own("return"))
        errors_possible = errors_possible or bool(server.own("error_page")) or bool(_http_own(model, "error_page"))
        for header in headers:
            always = len(header.args) > 2 and header.args[-1] == "always"
            if not always and errors_possible:
                where = f"{header.file}:{header.line}"
                out.append(_f("add-header-no-always", where, header.text()))
        names = _header_names(headers)
        is_ssl = server.ssl
        if is_ssl and "strict-transport-security" not in names:
            out.append(_f("hsts-missing", f"{server.file}:{server.line}", server.label))
        if not is_ssl and "strict-transport-security" in names:
            out.append(_f("hsts-over-http", f"{server.file}:{server.line}", server.label))
        if not is_ssl and not server.ssl and "x-content-type-options" not in names and headers:
            pass
    # HSTS 파라미터
    for header in model.find("add_header"):
        if not header.args or header.args[0].lower() != "strict-transport-security":
            continue
        hsts = _parse_hsts(header.args[1] if len(header.args) > 1 else "")
        age = hsts.get("max-age")
        try:
            if age is not None and int(age) < 15_552_000:
                out.append(_f("hsts-short-max-age", header.where(), header.text()))
        except ValueError:
            out.append(_f("hsts-short-max-age", header.where(), header.text()))
        if "preload" in hsts and "includesubdomains" not in hsts:
            out.append(_f("hsts-preload-no-subdomains", header.where(), header.text()))
    # CORS·캐시 중복
    for server, loc in _all_locations(model):
        proxies = loc.own("proxy_pass")
        if not proxies:
            continue
        own_headers = _header_names(loc.own("add_header"))
        hidden = _header_names(loc.effective("proxy_hide_header"))
        if "access-control-allow-origin" in own_headers and "access-control-allow-origin" not in hidden:
            out.append(_f("cors-duplicate", f"{loc.file}:{loc.line}", loc.short))
        if loc.one("expires") and "cache-control" not in hidden:
            out.append(_f("cache-control-duplicate", f"{loc.file}:{loc.line}", loc.short))
    # proxy_set_header
    for directive in model.find("proxy_set_header"):
        if len(directive.args) < 2:
            continue
        name, value = directive.args[0].lower(), directive.args[1]
        if name == "x-forwarded-for" and value.strip() == "$remote_addr":
            out.append(_f("x-forwarded-for-overwrite", directive.where(), directive.text()))
        if name == "host" and value.strip() == "$http_host":
            out.append(_f("host-header-http-host", directive.where(), directive.text()))
    # server_tokens
    tokens = _http_own(model, "server_tokens")
    if not tokens or _arg(tokens[-1]) != "off":
        where = f"{tokens[-1].file}:{tokens[-1].line}" if tokens else "http"
        out.append(_f("server-tokens-on", where, _arg(tokens[-1]) if tokens else "기본값 on"))
    # nosniff — 공통 헤더가 아예 없을 때만 한 번
    all_headers = {_arg(d, 0).lower() for d in model.find("add_header") if d.args}
    if "x-content-type-options" not in all_headers:
        out.append(_f("x-content-type-missing", "http", "add_header X-Content-Type-Options 없음"))
    # gzip
    gzip = _http_own(model, "gzip")
    if gzip and _arg(gzip[-1]) == "on":
        vary = _http_own(model, "gzip_vary")
        if not vary or _arg(vary[-1]) != "on":
            out.append(_f("gzip-no-vary", gzip[-1].where(), gzip[-1].text()))
    for server, loc in _all_locations(model):
        if loc.one("expires") and loc.modifier == "" and loc.pattern in ("/", ""):
            out.append(_f("expires-html", f"{loc.file}:{loc.line}", loc.short))
    return out


def check_tls(model: Model) -> list[Finding]:
    out: list[Finding] = []
    for directive in model.find("ssl_protocols"):
        args = directive.args
        if any(arg in ("TLSv1", "TLSv1.1", "SSLv2", "SSLv3") for arg in args):
            out.append(_f("tls-old-protocol", directive.where(), directive.text()))
    for directive in model.find("ssl_ciphers"):
        value = " ".join(directive.args)
        if re.search(r"RC4|3DES|DES|NULL|EXPORT|MD5|aNULL|eNULL", value):
            out.append(_f("tls-weak-ciphers", directive.where(), directive.text()))
    for server in model.servers:
        if server.ssl and not server.own("ssl_certificate"):
            out.append(_f("tls-cert-missing", f"{server.file}:{server.line}", server.label))
        if server.ssl:
            if not server.own("ssl_session_cache") and not _http_own(model, "ssl_session_cache"):
                out.append(_f("tls-session-cache-missing", f"{server.file}:{server.line}", server.label))
        for listen in server.listens:
            if listen.http2 and not any(d.name == "http2" and _arg(d) == "on" for d in server.directives):
                out.append(_f("tls-listen-http2-deprecated", f"{listen.file}:{listen.line}", listen.raw))
    if any(_arg(d) == "on" for d in model.find("ssl_stapling")):
        if not _http_own(model, "resolver") and not any(s.own("resolver") for s in model.servers):
            out.append(_f("tls-stapling-no-resolver", "http", "ssl_stapling on"))
    for directive in model.find("ssl_verify_client"):
        if _arg(directive) == "optional_no_ca":
            out.append(_f("tls-verify-client-optional", directive.where(), directive.text()))
    for directive in model.find("proxy_ssl_verify"):
        if _arg(directive) == "off":
            out.append(_f("tls-proxy-verify-off", directive.where(), directive.text()))
    # http → https 리디렉션
    ssl_servers = [s for s in model.servers if s.ssl]
    plain = [s for s in model.servers if 80 in s.ports and not s.ssl]
    if ssl_servers and plain:
        redirects = False
        for server in plain:
            for directive in server.own("return"):
                if any("https://" in arg for arg in directive.args):
                    redirects = True
            for directive in server.own("rewrite"):
                if any("https://" in arg for arg in directive.args):
                    redirects = True
            if server.ssl:
                redirects = True
        if not redirects:
            where = f"{plain[0].file}:{plain[0].line}"
            out.append(_f("tls-http-redirect-missing", where, ", ".join(s.label for s in plain)))
    return out


def check_limits(model: Model) -> list[Finding]:
    out: list[Finding] = []
    for server, loc in _all_locations(model):
        pattern = loc.pattern.lower()
        if re.search(r"upload|import|media|file", pattern) and (loc.own("proxy_pass") or loc.own("fastcgi_pass")):
            if not loc.one("client_max_body_size") and not server.one("client_max_body_size") \
                    and not _http_own(model, "client_max_body_size"):
                out.append(_f("upload-body-default", f"{loc.file}:{loc.line}", loc.short))
        if re.search(r"sse|stream|events|websocket|/ws", pattern):
            if loc.one("proxy_buffering") != "off":
                out.append(_f("sse-buffering-on", f"{loc.file}:{loc.line}", loc.short))
        if re.search(r"login|auth|token|signin|otp", pattern):
            has_limit = any(level.own("limit_req") for level in loc.chain()) or bool(server.own("limit_req")) \
                or bool(_http_own(model, "limit_req"))
            if not has_limit:
                out.append(_f("auth-no-limit-req", f"{loc.file}:{loc.line}", loc.short))
    # upstream keepalive
    for up in model.upstreams:
        if not up.keepalive:
            continue
        for server, loc in _all_locations(model):
            if not loc.own("proxy_pass"):
                continue
            target = loc.own("proxy_pass")[-1].args[0] if loc.own("proxy_pass")[-1].args else ""
            if f"://{up.name}" not in target:
                continue
            http_version = loc.one("proxy_http_version")
            connection = [d for d in loc.effective("proxy_set_header")
                          if len(d.args) > 1 and d.args[0].lower() == "connection"]
            if http_version != "1.1" or not connection or connection[-1].args[1] != "":
                out.append(_f("upstream-keepalive-no-http11", f"{loc.file}:{loc.line}",
                              f"upstream {up.name} keepalive ↔ {loc.short}"))
    # 전역 값
    connections = model.find("worker_connections")
    if connections and _arg(connections[-1]).isdigit() and int(_arg(connections[-1])) < 1024:
        out.append(_f("worker-connections-low", connections[-1].where(), connections[-1].text()))
    rlimit = [d for d in model.loaded.directives if d.name == "worker_rlimit_nofile"]
    if connections and _arg(connections[-1]).isdigit() and int(_arg(connections[-1])) >= 1024 and not rlimit:
        out.append(_f("worker-rlimit-missing", connections[-1].where(), connections[-1].text()))
    keepalive = _http_own(model, "keepalive_timeout")
    if keepalive and _arg(keepalive[-1]) == "0":
        out.append(_f("keepalive-timeout-zero", keepalive[-1].where(), keepalive[-1].text()))
    send = _http_own(model, "send_timeout")
    if send and _arg(send[-1]).rstrip("s").isdigit() and int(_arg(send[-1]).rstrip("s")) > 60:
        out.append(_f("send-timeout-high", send[-1].where(), send[-1].text()))
    for directive in model.find("proxy_read_timeout"):
        value = _arg(directive).rstrip("s")
        if value.isdigit() and int(value) < 10:
            out.append(_f("proxy-read-timeout-low", directive.where(), directive.text()))
    for directive in model.find("client_max_body_size"):
        if _arg(directive) == "0":
            out.append(_f("client-max-body-zero", directive.where(), directive.text()))
    return out


def check_upstreams(model: Model) -> list[Finding]:
    out: list[Finding] = []
    used_upstreams: set[str] = set()
    for directive in model.find("proxy_pass"):
        if not directive.args:
            continue
        match = re.match(r"^[a-z][a-z0-9+.-]*://([^/:]+)", directive.args[0], re.IGNORECASE)
        if match:
            used_upstreams.add(match.group(1))
    for up in model.upstreams:
        if len(up.servers) == 1 and not up.servers[0].backup:
            out.append(_f("upstream-single-no-backup", f"{up.file}:{up.line}", up.name))
        if up.servers and all(s.backup for s in up.servers):
            out.append(_f("upstream-all-backup", f"{up.file}:{up.line}", up.name))
        for srv in up.servers:
            if srv.max_fails == "0":
                out.append(_f("upstream-max-fails-zero", f"{srv.file}:{srv.line}",
                              f"{up.name} → {srv.address}"))
        for directive in model.find("proxy_pass"):
            if directive.args and f"://{up.name}" in directive.args[0]:
                parts = urlsplit(directive.args[0])
                if parts.scheme == "https" and any(s.port is None for s in up.servers):
                    out.append(_f("upstream-https-no-port", f"{up.file}:{up.line}",
                                  f"https://{up.name}"))
                    break
        if up.name not in used_upstreams:
            out.append(_f("upstream-unused", f"{up.file}:{up.line}", up.name))
    used_vars = " ".join(" ".join(d.args) for d in model.find("proxy_pass"))
    for block in model.maps:
        target = block.target if block.target.startswith("$") else "$" + block.target
        if target not in used_vars and not any(
                target in " ".join(d.args) for d in model.find("proxy_set_header")):
            out.append(_f("map-unused", f"{block.file}:{block.line}", f"{block.source} → {target}"))
    # 관측
    access = _http_own(model, "access_log")
    if access and _arg(access[-1]) == "off":
        out.append(_f("access-log-off", access[-1].where(), access[-1].text()))
    error_logs = [d for d in model.loaded.directives if d.name == "error_log"]
    for directive in error_logs:
        level = _arg(directive, 1, "error")
        if level in ("crit", "alert", "emerg"):
            out.append(_f("error-log-level-high", directive.where(), directive.text()))
    return out


CHECKS = [check_syntax, check_routing, check_headers, check_tls, check_limits, check_upstreams]


def all_findings(model: Model) -> list[Finding]:
    out: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()
    for check in CHECKS:
        for finding in check(model):
            key = (finding.rule, finding.where, finding.evidence)
            if key in seen:
                continue
            seen.add(key)
            out.append(finding)
    order = {"block": 0, "warn": 1, "info": 2}
    return sorted(out, key=lambda f: (order.get(f.severity, 3), AREAS.index(f.area) if f.area in AREAS else 9, f.where))


def explain(rule_id: str) -> Rule | None:
    return RULES.get(rule_id)
