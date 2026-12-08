"""규칙 68종 — 각각 걸리는 설정과, 걸리지 않아야 하는 설정."""

from __future__ import annotations

from pathlib import Path

import pytest

from nginx_guard.audit import audit
from nginx_guard.model import build, load_model
from nginx_guard.parser import ConfigFile, Loaded, parse_text
from nginx_guard.rules import AREAS, RULES, all_findings

from conftest import build_model, clean_config, rule_hits


def model(text: str):
    return build_model(text)


def hit(text: str, rule: str) -> bool:
    return bool(rule_hits(text, rule))


# ------------------------------------------------------------------ 문법
def test_syntax_error():
    assert hit("listen 80", "syntax-error")


def test_http_multiple():
    assert hit("http { } http { }", "http-multiple")


def test_server_outside_http():
    assert hit("http { } server { listen 80; }", "server-outside-http")


def test_location_outside_server():
    assert hit("http { location / { } }", "location-outside-server")


def test_location_duplicate_caret():
    assert hit("location /a { } location ^~ /a { }", "location-duplicate")


def test_server_name_conflict():
    text = """
    server { listen 80; server_name a.test; }
    server { listen 80; server_name a.test; }
    """
    assert hit(text, "server-name-conflict")


def test_upstream_empty():
    assert hit("upstream app { } server { listen 80; }", "upstream-empty")


def test_upstream_duplicate():
    assert hit("upstream app { server 1.1.1.1:80; } upstream app { server 2.2.2.2:80; }", "upstream-duplicate")


def test_root_and_alias():
    assert hit("location /x { root /a; alias /b/; }", "root-and-alias")


def test_include_missing(tmp_path: Path):
    (tmp_path / "nginx.conf").write_text("http { include nope.conf; }", encoding="utf-8")
    result = audit(load_model(tmp_path / "nginx.conf"))
    assert "include-missing" in {f.rule for f in result.findings}


# ------------------------------------------------------------------ 라우팅
def test_proxy_pass_uri_regex():
    assert hit("location ~ ^/api/ { proxy_pass http://127.0.0.1:8080/v1/; }", "proxy-pass-uri-regex")


def test_alias_traversal():
    assert hit("location /img { alias /srv/images/; }", "alias-traversal")


def test_alias_slash_mismatch():
    assert hit("location /img/ { alias /srv/images; }", "alias-slash-mismatch")


def test_root_in_location_doubles():
    assert hit("location /static/ { root /srv/static; }", "root-in-location-doubles")


def test_try_files_named_missing():
    assert hit("location / { try_files $uri @missing; }", "try-files-named-missing")


def test_try_files_fallback_missing():
    assert hit("location /a { try_files $uri /nope; }", "try-files-fallback-missing")


def test_try_files_fallback_404_is_fine():
    assert not hit("location /a { try_files $uri =404; }", "try-files-fallback-missing")


def test_rewrite_identity_loop():
    assert hit("location = /old { rewrite ^/(.*)$ /$1 last; }", "rewrite-identity-loop")


def test_if_proxy_pass():
    assert hit("location / { if ($host = a) { proxy_pass http://127.0.0.1:1; } }", "if-proxy-pass")


def test_proxy_pass_variable_no_resolver():
    assert hit("location /d { proxy_pass http://$backend; }", "proxy-pass-variable-no-resolver")


def test_proxy_pass_variable_with_resolver_is_fine():
    text = "http { resolver 127.0.0.53; server { listen 80; location /d { proxy_pass http://$backend; } } }"
    assert not hit(text, "proxy-pass-variable-no-resolver")


def test_upstream_resolve_no_resolver():
    assert hit("upstream app { server backend.internal:8080 resolve; }", "upstream-resolve-no-resolver")


def test_location_child_of_regex():
    assert hit("location ~ ^/a/ { location /a/b/ { } }", "location-child-of-regex")


def test_location_child_of_exact():
    assert hit("location = /a { location /b { } }", "location-child-of-regex")


def test_server_name_underscore():
    assert hit("server { listen 80; server_name _; }", "server-name-underscore")


def test_server_name_underscore_default_is_fine():
    assert not hit("server { listen 80 default_server; server_name _; }", "server-name-underscore")


def test_default_server_duplicate():
    text = """
    server { listen 80 default_server; server_name _; }
    server { listen 80 default_server; server_name b.test; }
    """
    assert hit(text, "default-server-duplicate")


def test_server_block_no_listen():
    assert hit("server { server_name a.test; }", "server-block-no-listen")


def test_location_shadowed():
    assert hit("location ~ ^/api/ { } location ~ ^/api/v1/ { }", "location-shadowed")


# ------------------------------------------------------------------ 헤더
def test_add_header_inheritance():
    text = """
    add_header X-Parent 1 always;
    location / { add_header X-Child 2 always; return 200 ok; }
    """
    assert hit(text, "add-header-inheritance")


def test_add_header_inheritance_not_when_child_repeats():
    text = """
    add_header X-Parent 1 always;
    location / { add_header X-Parent 1 always; add_header X-Child 2 always; }
    """
    assert not hit(text, "add-header-inheritance")


def test_add_header_no_always():
    assert hit("location / { add_header X-A 1; try_files $uri =404; }", "add-header-no-always")


def test_add_header_always_is_fine():
    assert not hit("location / { add_header X-A 1 always; try_files $uri =404; }", "add-header-no-always")


def test_hsts_missing():
    assert hit("server { listen 443 ssl; ssl_certificate /a; server_name a.test; }", "hsts-missing")


def test_hsts_short_max_age():
    assert hit('add_header Strict-Transport-Security "max-age=3600" always;', "hsts-short-max-age")


def test_hsts_preload_without_subdomains():
    assert hit('add_header Strict-Transport-Security "max-age=31536000; preload" always;',
               "hsts-preload-no-subdomains")


def test_hsts_over_http():
    assert hit("server { listen 80; add_header Strict-Transport-Security \"max-age=31536000\" always; }",
               "hsts-over-http")


def test_cors_duplicate():
    assert hit("location /api/ { proxy_pass http://127.0.0.1:1; add_header Access-Control-Allow-Origin *; }",
               "cors-duplicate")


def test_cors_hidden_is_fine():
    assert not hit("location /api/ { proxy_pass http://127.0.0.1:1; proxy_hide_header Access-Control-Allow-Origin; }",
                   "cors-duplicate")


def test_cache_control_duplicate():
    assert hit("location /s/ { proxy_pass http://127.0.0.1:1; expires 1d; }", "cache-control-duplicate")


def test_xff_overwrite():
    assert hit("location / { proxy_pass http://127.0.0.1:1; proxy_set_header X-Forwarded-For $remote_addr; }",
               "x-forwarded-for-overwrite")


def test_host_http_host():
    assert hit("location / { proxy_pass http://127.0.0.1:1; proxy_set_header Host $http_host; }",
               "host-header-http-host")


def test_server_tokens_on_by_default():
    assert hit("server { listen 80; }", "server-tokens-on")


def test_server_tokens_off_is_fine():
    assert not hit("server_tokens off; server { listen 80; }", "server-tokens-on")


def test_x_content_type_missing():
    assert hit("server { listen 80; }", "x-content-type-missing")


def test_x_content_type_present_is_fine():
    assert not hit("add_header X-Content-Type-Options nosniff always; server { listen 80; }",
                   "x-content-type-missing")


def test_gzip_no_vary():
    assert hit("gzip on; server { listen 80; }", "gzip-no-vary")


def test_gzip_vary_is_fine():
    assert not hit("gzip on; gzip_vary on; server { listen 80; }", "gzip-no-vary")


def test_expires_html():
    assert hit("location / { expires 1d; }", "expires-html")


# ------------------------------------------------------------------ TLS
def test_tls_old_protocol():
    assert hit("ssl_protocols TLSv1 TLSv1.2;", "tls-old-protocol")


def test_tls_modern_protocols_fine():
    assert not hit("ssl_protocols TLSv1.2 TLSv1.3;", "tls-old-protocol")


def test_tls_weak_ciphers():
    assert hit("ssl_ciphers HIGH:RC4:3DES;", "tls-weak-ciphers")


def test_tls_modern_ciphers_fine():
    assert not hit("ssl_ciphers 'ECDHE-RSA-AES128-GCM-SHA256:ECDHE-RSA-CHACHA20-POLY1305';",
                   "tls-weak-ciphers")


def test_tls_cert_missing():
    assert hit("server { listen 443 ssl; server_name a.test; }", "tls-cert-missing")


def test_tls_stapling_no_resolver():
    assert hit("server { listen 443 ssl; ssl_certificate /a; ssl_stapling on; server_name a; }",
               "tls-stapling-no-resolver")


def test_tls_session_cache_missing():
    assert hit("server { listen 443 ssl; ssl_certificate /a; server_name a; }", "tls-session-cache-missing")


def test_tls_http_redirect_missing():
    text = """
    server { listen 443 ssl; ssl_certificate /a; server_name a.test; }
    server { listen 80; server_name a.test; return 200 ok; }
    """
    assert hit(text, "tls-http-redirect-missing")


def test_tls_http_redirect_present_fine():
    text = """
    server { listen 443 ssl; ssl_certificate /a; server_name a.test; }
    server { listen 80; server_name a.test; return 301 https://$host$request_uri; }
    """
    assert not hit(text, "tls-http-redirect-missing")


def test_tls_verify_client_optional():
    assert hit("ssl_verify_client optional_no_ca;", "tls-verify-client-optional")


def test_tls_proxy_verify_off():
    assert hit("location / { proxy_pass https://127.0.0.1:1; proxy_ssl_verify off; }", "tls-proxy-verify-off")


def test_tls_listen_http2_deprecated():
    assert hit("server { listen 443 ssl http2; ssl_certificate /a; server_name a; }",
               "tls-listen-http2-deprecated")


def test_http2_directive_is_fine():
    assert not hit("server { listen 443 ssl; http2 on; ssl_certificate /a; server_name a; }",
                   "tls-listen-http2-deprecated")


# ------------------------------------------------------------------ 한도
def test_upload_body_default():
    assert hit("location /upload { proxy_pass http://127.0.0.1:1; }", "upload-body-default")


def test_upload_body_set_is_fine():
    assert not hit("location /upload { client_max_body_size 20m; proxy_pass http://127.0.0.1:1; }",
                   "upload-body-default")


def test_sse_buffering_on():
    assert hit("location /events { proxy_pass http://127.0.0.1:1; }", "sse-buffering-on")


def test_sse_buffering_off_fine():
    assert not hit("location /events { proxy_pass http://127.0.0.1:1; proxy_buffering off; }",
                   "sse-buffering-on")


def test_upstream_keepalive_no_http11():
    text = """
    upstream app { server 1.1.1.1:80; keepalive 32; }
    server { listen 80; location / { proxy_pass http://app; } }
    """
    assert hit(text, "upstream-keepalive-no-http11")


def test_upstream_keepalive_with_http11_fine():
    text = """
    upstream app { server 1.1.1.1:80; keepalive 32; }
    server { listen 80; location / {
        proxy_pass http://app; proxy_http_version 1.1; proxy_set_header Connection ""; } }
    """
    assert not hit(text, "upstream-keepalive-no-http11")


def test_auth_no_limit_req():
    assert hit("location /login { proxy_pass http://127.0.0.1:1; }", "auth-no-limit-req")


def test_auth_with_limit_req_fine():
    text = """
    limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;
    server { listen 80; location /login { limit_req zone=auth burst=5 nodelay; proxy_pass http://127.0.0.1:1; } }
    """
    assert not hit(text, "auth-no-limit-req")


def test_worker_connections_low():
    assert hit("events { worker_connections 256; }", "worker-connections-low")


def test_worker_rlimit_missing():
    assert hit("events { worker_connections 2048; } server { listen 80; }", "worker-rlimit-missing")


def test_worker_rlimit_present_fine():
    assert not hit("worker_rlimit_nofile 8192; events { worker_connections 2048; } server { listen 80; }",
                   "worker-rlimit-missing")


def test_keepalive_timeout_zero():
    assert hit("keepalive_timeout 0; server { listen 80; }", "keepalive-timeout-zero")


def test_send_timeout_high():
    assert hit("send_timeout 120s; server { listen 80; }", "send-timeout-high")


def test_proxy_read_timeout_low():
    assert hit("location / { proxy_pass http://127.0.0.1:1; proxy_read_timeout 5s; }", "proxy-read-timeout-low")


def test_client_max_body_zero():
    assert hit("client_max_body_size 0; server { listen 80; }", "client-max-body-zero")


# ------------------------------------------------------------------ upstream·관측
def test_upstream_single_no_backup():
    assert hit("upstream app { server 1.1.1.1:80; } server { listen 80; }", "upstream-single-no-backup")


def test_upstream_two_servers_fine():
    assert not hit("upstream app { server 1.1.1.1:80; server 2.2.2.2:80; }", "upstream-single-no-backup")


def test_upstream_max_fails_zero():
    assert hit("upstream app { server 1.1.1.1:80 max_fails=0; }", "upstream-max-fails-zero")


def test_upstream_all_backup():
    assert hit("upstream app { server 1.1.1.1:80 backup; }", "upstream-all-backup")


def test_upstream_https_no_port():
    text = """
    upstream app { server backend.internal; }
    server { listen 80; location / { proxy_pass https://app; } }
    """
    assert hit(text, "upstream-https-no-port")


def test_upstream_unused():
    assert hit("upstream idle { server 1.1.1.1:80; } server { listen 80; }", "upstream-unused")


def test_map_unused():
    assert hit("map $http_upgrade $connection_upgrade { default upgrade; } server { listen 80; }", "map-unused")


def test_access_log_off():
    assert hit("access_log off; server { listen 80; }", "access-log-off")


def test_error_log_level_high():
    assert hit("error_log /var/log/nginx/error.log crit; server { listen 80; }", "error-log-level-high")


# ------------------------------------------------------------------ 카탈로그·종합
def test_rule_catalog_metadata():
    assert len(RULES) >= 60
    for rule in RULES.values():
        assert rule.area in AREAS
        assert rule.severity in ("block", "warn", "info")
        assert rule.why and rule.fix
        assert rule.id == rule.id.lower()


def test_rule_ids_unique():
    assert len(RULES) == len(set(RULES))


def test_clean_config_has_no_findings():
    result = audit(build_model(clean_config(), includes=True, name="clean.conf"))
    assert result.findings == [], [f"{f.rule} {f.where}" for f in result.findings]
    assert result.score == 100 and result.verdict == "통과"


def test_all_findings_sorted_by_severity():
    result = audit(build_model("listen 80; ssl_protocols TLSv1; gzip on;"))
    order = {"block": 0, "warn": 1, "info": 2}
    weights = [order[f.severity] for f in result.findings]
    assert weights == sorted(weights)
