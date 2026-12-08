"""해석기 — 요청이 어디로 가는가 (실제 nginx 로 대조한 규칙)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nginx_guard.resolver import Request, match_location, match_server, normalize_uri, resolve

from conftest import build_model


def req(uri="/", host="t.test", **kwargs):
    return Request(uri=uri, host=host, **kwargs)


def test_normalize_collapses_slashes():
    assert normalize_uri("//a///b") == "/a/b"


def test_normalize_dot_segments():
    assert normalize_uri("/a/./b/../c") == "/a/c"


def test_normalize_percent_decodes():
    assert normalize_uri("/a%20b") == "/a b"


def test_normalize_keeps_trailing_slash():
    assert normalize_uri("/a/") == "/a/"


def test_normalize_keeps_query():
    assert normalize_uri("/a?x=1&y=2") == "/a?x=1&y=2"


def test_normalize_adds_leading_slash():
    assert normalize_uri("a/b") == "/a/b"


def test_server_exact_name():
    model = build_model("server { listen 80; server_name a.test; return 200 a; }")
    server, trace = match_server(model, req(host="A.TEST"))
    assert server.names == ["a.test"]
    assert any(c.reason == "정확한 이름" for c in trace)


def test_server_wildcard_prefix():
    model = build_model("server { listen 80; server_name *.wild.test; return 200 w; }")
    server, _ = match_server(model, req(host="a.b.wild.test"))
    assert server.names == ["*.wild.test"]


def test_server_wildcard_does_not_match_bare_domain():
    model = build_model("""
    server { listen 80 default_server; server_name _; return 200 d; }
    server { listen 80; server_name *.wild.test; return 200 w; }
    """)
    server, _ = match_server(model, req(host="wild.test"))
    assert server.names == ["_"]


def test_server_wildcard_suffix():
    model = build_model("server { listen 80; server_name mail.*; return 200 m; }")
    server, _ = match_server(model, req(host="mail.foo.com"))
    assert server.names == ["mail.*"]


def test_server_regex():
    model = build_model("server { listen 80; server_name ~^re[0-9]+\\.test$; return 200 r; }")
    server, _ = match_server(model, req(host="re12.test"))
    assert server.names[0].startswith("~")


def test_server_default_server():
    model = build_model("""
    server { listen 80 default_server; server_name _; return 200 d; }
    server { listen 80; server_name a.test; return 200 a; }
    """)
    server, trace = match_server(model, req(host="other.test"))
    assert server.names == ["_"]
    assert any(c.reason == "default_server" for c in trace)


def test_server_first_when_no_default():
    model = build_model("server { listen 80; server_name a.test; } server { listen 80; server_name b.test; }")
    server, trace = match_server(model, req(host="z.test"))
    assert server.names == ["a.test"]
    assert any(c.reason == "그 포트의 첫 server" for c in trace)


def test_server_wrong_port():
    model = build_model("server { listen 8080; server_name a.test; }")
    server, trace = match_server(model, req(host="a.test", port=80))
    assert server is None and trace == []


def test_server_exact_beats_wildcard():
    model = build_model("""
    server { listen 80; server_name *.test; return 200 w; }
    server { listen 80; server_name a.test; return 200 e; }
    """)
    server, _ = match_server(model, req(host="a.test"))
    assert server.names == ["a.test"]


def test_location_exact_wins():
    model = build_model("location = /a { return 200 e; } location /a { return 200 p; }")
    loc, _ = match_location(model.servers[0].locations, "/a")
    assert loc.modifier == "="


def test_location_longest_prefix():
    model = build_model("location /a/ { } location /a/b/ { } location / { }")
    loc, _ = match_location(model.servers[0].locations, "/a/b/c")
    assert loc.pattern == "/a/b/"


def test_location_regex_order():
    model = build_model("location ~ ^/api/ { } location ~ ^/api/v1/ { }")
    loc, _ = match_location(model.servers[0].locations, "/api/v1/x")
    assert loc.pattern == "^/api/"


def test_location_caret_stops_regex():
    model = build_model("location ^~ /static/ { } location ~ \\.png$ { }")
    loc, _ = match_location(model.servers[0].locations, "/static/a.png")
    assert loc.modifier == "^~"


def test_location_caret_nested_descends():
    model = build_model("""
    location ^~ /a/ { location /a/b/ { } }
    location ~ b { }
    """)
    loc, _ = match_location(model.servers[0].locations, "/a/b/c")
    assert loc.pattern == "/a/b/"


def test_location_nested_prefix():
    model = build_model("location /a/ { location /a/b/ { } }")
    loc, _ = match_location(model.servers[0].locations, "/a/b/c")
    assert loc.pattern == "/a/b/"


def test_location_regex_beats_nested():
    model = build_model("""
    location /a/ { location /a/b/ { } }
    location ~ ^/a/ { }
    """)
    loc, _ = match_location(model.servers[0].locations, "/a/b/c")
    assert loc.modifier == "~"


def test_location_case_sensitive():
    model = build_model("location /API/ { } location /api/ { }")
    loc, _ = match_location(model.servers[0].locations, "/API/x")
    assert loc.pattern == "/API/"


def test_location_regex_ci():
    model = build_model("location ~* \\.PNG$ { }")
    loc, _ = match_location(model.servers[0].locations, "/a.png")
    assert loc.modifier == "~*"


def test_location_no_match():
    model = build_model("location /a/ { }")
    loc, _ = match_location(model.servers[0].locations, "/b")
    assert loc is None


def test_location_named_not_selected_by_uri():
    model = build_model("location @app { } location / { }")
    loc, _ = match_location(model.servers[0].locations, "/app")
    assert loc.pattern == "/"


def test_resolve_query_ignored_for_match():
    model = build_model("location = /q { return 200 q; } location / { return 200 r; }")
    resolution = resolve(model, req("/q?x=1"))
    assert resolution.location.pattern == "/q"


def test_resolve_return_text():
    model = build_model("location / { return 201 created; }")
    resolution = resolve(model, req("/"))
    assert resolution.handler == "return" and resolution.status == 201
    assert resolution.target == "created"


def test_resolve_server_level_return():
    model = build_model("server { listen 80; server_name t.test; return 301 https://$host$request_uri; }")
    resolution = resolve(model, req("/x", host="t.test"))
    assert resolution.handler == "return" and resolution.status == 301


def test_resolve_proxy_no_uri():
    model = build_model("location /api/ { proxy_pass http://127.0.0.1:8080; }")
    resolution = resolve(model, req("/api/users"))
    assert resolution.handler == "proxy"
    assert resolution.uri == "/api/users"


def test_resolve_proxy_trailing_slash():
    model = build_model("location /api/ { proxy_pass http://127.0.0.1:8080/v1/; }")
    resolution = resolve(model, req("/api/users/1"))
    assert resolution.uri == "/v1/users/1"


def test_resolve_proxy_no_trailing_slash():
    model = build_model("location /api/ { proxy_pass http://127.0.0.1:8080/v1; }")
    resolution = resolve(model, req("/api/users"))
    assert resolution.uri == "/v1users"


def test_resolve_proxy_location_without_slash():
    model = build_model("location /api { proxy_pass http://127.0.0.1:8080/v1/; }")
    resolution = resolve(model, req("/api/users"))
    assert resolution.uri == "/v1//users"


def test_resolve_proxy_regex_with_uri_is_error():
    model = build_model("location ~ ^/api/ { proxy_pass http://127.0.0.1:8080/v1/; }")
    resolution = resolve(model, req("/api/x"))
    assert "정규식 location" in resolution.error


def test_resolve_proxy_variable_notes_unknown():
    model = build_model("location /dyn { proxy_pass http://$backend; }")
    resolution = resolve(model, req("/dyn"))
    assert resolution.handler == "proxy"
    assert any("backend" in note for note in resolution.notes)


def test_resolve_upstream_link():
    model = build_model("""
    http {
      upstream app { server 10.0.0.1:8080; }
      server { listen 80; server_name t.test; location / { proxy_pass http://app; } }
    }
    """)
    resolution = resolve(model, req("/"))
    assert resolution.upstream.name == "app"


def test_resolve_static_root(tmp_path: Path):
    (tmp_path / "www").mkdir()
    (tmp_path / "www" / "hello.txt").write_text("HI")
    model = build_model("root /www; location / { }")
    # root 는 절대 경로라 그대로 쓴다
    model.servers[0].directives[0].args = [str(tmp_path / "www")]
    resolution = resolve(model, req("/hello.txt"), root_dir=str(tmp_path))
    assert resolution.handler == "static"
    assert resolution.target.endswith("hello.txt")


def test_resolve_alias(tmp_path: Path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_text("A")
    model = build_model(f"location /files/ {{ alias {tmp_path}/data/; }}")
    resolution = resolve(model, req("/files/a.txt"), root_dir=str(tmp_path))
    assert resolution.target == f"{tmp_path}/data/a.txt"


def test_resolve_index(tmp_path: Path):
    (tmp_path / "www").mkdir()
    (tmp_path / "www" / "index.html").write_text("IDX")
    model = build_model(f"root {tmp_path}/www; location / {{ }}")
    resolution = resolve(model, req("/"), root_dir=str(tmp_path))
    assert resolution.handler == "static"
    assert resolution.target.endswith("index.html")


def test_resolve_try_files_hit(tmp_path: Path):
    (tmp_path / "have").mkdir()
    (tmp_path / "have" / "a.txt").write_text("A")
    model = build_model(f"root {tmp_path}; location /have {{ try_files $uri /fallback; }} location /fallback {{ return 200 f; }}")
    resolution = resolve(model, req("/have/a.txt"), root_dir=str(tmp_path))
    assert resolution.handler == "static"
    assert resolution.target.endswith("a.txt")


def test_resolve_try_files_404(tmp_path: Path):
    model = build_model(f"root {tmp_path}; location /miss {{ try_files $uri =404; }}")
    resolution = resolve(model, req("/miss/x"), root_dir=str(tmp_path))
    assert resolution.handler == "return" and resolution.status == 404


def test_resolve_try_files_named_return():
    model = build_model("""
    location /n { try_files $uri @app; }
    location @app { return 200 named; }
    """)
    resolution = resolve(model, req("/n/x"), root_dir="/nonexistent")
    assert resolution.handler == "return" and resolution.target == "named"
    assert resolution.location.pattern == "app"


def test_resolve_try_files_named_proxy():
    model = build_model("""
    location /n { try_files $uri @app; }
    location @app { proxy_pass http://127.0.0.1:9000; }
    """)
    resolution = resolve(model, req("/n/x"), root_dir="/nonexistent")
    assert resolution.handler == "proxy"
    assert resolution.uri == "/n/x"


def test_resolve_try_files_internal_redirect():
    model = build_model("""
    location /old { try_files $uri /new; }
    location /new { return 200 new; }
    """)
    resolution = resolve(model, req("/old/x"), root_dir="/nonexistent")
    assert resolution.handler == "return" and resolution.target == "new"


def test_resolve_try_files_stops_without_root():
    model = build_model("location / { try_files $uri /index.html; } location /index.html { return 200 i; }")
    resolution = resolve(model, req("/x"))
    assert resolution.handler == "try_files"
    assert any("root 폴더" in note for note in resolution.notes)


def test_resolve_try_files_cycle_is_stopped(tmp_path: Path):
    model = build_model("location / { try_files $uri /x; } location /x { try_files $uri /x; }")
    resolution = resolve(model, req("/nope"), root_dir=str(tmp_path))
    assert any("반복" in note for note in resolution.notes)


def test_resolve_rewrite_last():
    model = build_model("""
    location /old { rewrite ^/old/(.*)$ /new/$1 last; }
    location /new/ { return 200 new; }
    """)
    resolution = resolve(model, req("/old/a"))
    assert resolution.target == "new"
    assert resolution.uri == "/new/a"


def test_resolve_rewrite_break():
    model = build_model("""
    location /a { rewrite ^/a/(.*)$ /b/$1 break; }
    """)
    resolution = resolve(model, req("/a/x"))
    assert resolution.uri == "/b/x"


def test_resolve_rewrite_redirect():
    model = build_model("location /old { rewrite ^ /new permanent; }")
    resolution = resolve(model, req("/old"))
    assert resolution.handler == "return" and resolution.status == 301


def test_resolve_if_return():
    model = build_model("""
    location /if { if ($host = t.test) { return 200 hit; } return 200 miss; }
    """)
    resolution = resolve(model, req("/if", host="t.test"))
    assert resolution.target == "hit"


def test_resolve_if_false_falls_through():
    model = build_model("""
    location /if { if ($host = other.test) { return 200 hit; } return 200 miss; }
    """)
    resolution = resolve(model, req("/if", host="t.test"))
    assert resolution.target == "miss"


def test_resolve_if_unknown_variable_notes():
    model = build_model("location /if { if ($remote_user = admin) { return 200 hit; } return 200 miss; }")
    resolution = resolve(model, req("/if"))
    assert resolution.target == "miss"
    assert any("remote_user" in note for note in resolution.notes)


def test_resolve_headers_inherit_server():
    model = build_model("add_header X-A 1 always; location / { return 200 ok; }")
    resolution = resolve(model, req("/"))
    assert [(n, v, s) for n, v, s, _ in resolution.headers] == [("X-A", "1", "server")]


def test_resolve_headers_child_drops_parent():
    model = build_model("""
    add_header X-Parent 1 always;
    location / { add_header X-Child 2 always; return 200 ok; }
    """)
    resolution = resolve(model, req("/"))
    assert [n for n, _, _, _ in resolution.headers] == ["X-Child"]


def test_resolve_proxy_headers():
    model = build_model("""
    location / { proxy_pass http://127.0.0.1:1; proxy_set_header Host $host; }
    """)
    resolution = resolve(model, req("/"))
    assert (("Host", "$host", "location /")) in resolution.proxy_headers


def test_resolve_no_location_static():
    model = build_model("server { listen 80; root /srv; server_name t.test; }")
    resolution = resolve(model, req("/x", host="t.test"))
    assert resolution.handler == "static"
    assert resolution.target == "/srv/x"


def test_resolve_error_when_no_server():
    model = build_model("server { listen 8080; }")
    resolution = resolve(model, req("/", port=80))
    assert "listen" in resolution.error


def test_resolve_documented_uri_keeps_query_for_proxy():
    model = build_model("location /api/ { proxy_pass http://127.0.0.1:1/v1/; }")
    resolution = resolve(model, req("/api/x?y=1"))
    assert resolution.uri == "/v1/x?y=1"
