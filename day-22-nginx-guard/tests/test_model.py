"""모델 — listen·server_name·location·upstream·상속."""

from __future__ import annotations

from nginx_guard.model import build, load_model, parse_listen, split_upstream_server
from nginx_guard.parser import ConfigFile, Directive, Loaded, parse_text

from conftest import build_model


def test_listen_port_only():
    tree, _ = parse_text("listen 8080;")
    listen = parse_listen(tree[0])
    assert (listen.address, listen.port, listen.ssl) == ("*", 8080, False)


def test_listen_address_and_port():
    tree, _ = parse_text("listen 127.0.0.1:9000;")
    listen = parse_listen(tree[0])
    assert (listen.address, listen.port) == ("127.0.0.1", 9000)


def test_listen_ipv6():
    tree, _ = parse_text("listen [::]:443 ssl;")
    listen = parse_listen(tree[0])
    assert listen.address == "::"
    assert listen.port == 443 and listen.ssl


def test_listen_default_server():
    tree, _ = parse_text("listen 80 default_server;")
    assert parse_listen(tree[0]).default_server is True


def test_listen_http2_flag():
    tree, _ = parse_text("listen 443 ssl http2;")
    listen = parse_listen(tree[0])
    assert listen.http2 is True and listen.ssl is True


def test_listen_unix_socket():
    tree, _ = parse_text("listen unix:/tmp/nginx.sock;")
    listen = parse_listen(tree[0])
    assert listen.unix == "/tmp/nginx.sock" and listen.port == 0


def test_listen_no_arg_defaults_80():
    tree, _ = parse_text("listen;")
    assert parse_listen(tree[0]).port == 80


def test_server_properties():
    model = build_model("server { listen 443 ssl; server_name a.test b.test; }")
    server = model.servers[0]
    assert server.names == ["a.test", "b.test"]
    assert server.ssl and server.ports == {443}


def test_server_without_name_gets_empty():
    model = build_model("server { listen 80; }")
    assert model.servers[0].names == [""]


def test_server_default_flag():
    model = build_model("listen 80 default_server;")
    assert model.servers[0].is_default(80)


def test_location_prefix_and_children():
    model = build_model("""
    location /a/ { location /a/b/ { return 200 b; } return 200 a; }
    location / { return 200 root; }
    """)
    server = model.servers[0]
    assert [loc.pattern for loc in server.locations] == ["/a/", "/"]
    assert server.locations[0].children[0].pattern == "/a/b/"
    assert server.locations[0].children[0].parent is server.locations[0]


def test_location_modifiers_separate():
    model = build_model("""
    location = /x { return 200 x; }
    location ^~ /s/ { return 200 s; }
    location ~ \\.php$ { return 200 p; }
    location ~* \\.PNG$ { return 200 i; }
    location @fallback { return 200 f; }
    """)
    locs = {loc.pattern: loc.modifier for loc in model.servers[0].locations}
    assert locs["/x"] == "="
    assert locs["/s/"] == "^~"
    assert locs[r"\.php$"] == "~"
    assert locs[r"\.PNG$"] == "~*"
    assert locs["fallback"] == "@"


def test_location_modifier_attached():
    model = build_model("""
    location =/exact { return 200 x; }
    location ^~/static/ { return 200 s; }
    location ~*\\.png$ { return 200 i; }
    location @named { return 200 n; }
    """)
    locs = {loc.pattern: loc.modifier for loc in model.servers[0].locations}
    assert locs["/exact"] == "="
    assert locs["/static/"] == "^~"
    assert locs[r"\.png$"] == "~*"
    assert locs["named"] == "@"


def test_location_kind_labels():
    model = build_model("""
    location = /a { }
    location ^~ /b/ { }
    location ~ c { }
    location /d/ { }
    location @e { }
    """)
    kinds = {loc.pattern: loc.kind for loc in model.servers[0].locations}
    assert kinds == {"/a": "exact", "/b/": "prefix-noregex", "c": "regex",
                     "/d/": "prefix", "e": "named"}


def test_named_location_lookup():
    model = build_model("location @app { return 200 ok; }")
    server = model.servers[0]
    assert server.named_location("@app") is server.locations[0]
    assert server.named_location("app") is server.locations[0]
    assert server.named_location("@nope") is None


def test_add_header_server_inherited():
    model = build_model("add_header X-A 1 always; location / { return 200 ok; }")
    loc = model.servers[0].locations[0]
    assert [d.args[0] for d in loc.effective("add_header")] == ["X-A"]
    assert loc.inherited_from("add_header") == "server"


def test_add_header_child_drops_parent():
    model = build_model("""
    add_header X-Parent 1 always;
    location / { add_header X-Child 2 always; return 200 ok; }
    """)
    loc = model.servers[0].locations[0]
    assert [d.args[0] for d in loc.effective("add_header")] == ["X-Child"]
    assert loc.inherited_from("add_header") == "location /"


def test_add_header_http_fallback():
    model = build_model("http { add_header X-H 1 always; server { listen 80; location / { return 200 ok; } } }")
    loc = model.servers[0].locations[0]
    assert loc.inherited_from("add_header") == "http"


def test_effective_single_value_override():
    model = build_model("client_max_body_size 1m; location /up { client_max_body_size 20m; }")
    loc = model.servers[0].locations[0]
    assert loc.one("client_max_body_size") == "20m"


def test_upstream_parsing():
    model = build_model("""
    upstream app { server 10.0.0.1:8080 weight=2 backup; server 10.0.0.2 max_fails=0; keepalive 32; }
    """)
    upstream = model.upstreams[0]
    assert upstream.name == "app" and upstream.keepalive
    assert upstream.servers[0].port == 8080
    assert upstream.servers[0].weight == "2" and upstream.servers[0].backup
    assert upstream.servers[1].port is None and upstream.servers[1].max_fails == "0"


def test_upstream_server_down():
    server = split_upstream_server(["10.0.0.1:80", "down"])
    assert server.down is True


def test_map_parsing():
    model = build_model("""
    map $http_upgrade $connection_upgrade { default upgrade; '' close; }
    server { listen 80; location / { return 200 ok; } }
    """)
    block = model.maps[0]
    assert block.source == "$http_upgrade" and block.target == "$connection_upgrade"
    assert {entry.key for entry in block.entries} == {"default", ""}
    assert {entry.value for entry in block.entries} == {"upgrade", "close"}


def test_model_summary_counts():
    model = build_model("""
    upstream a { server 127.0.0.1:1; }
    server { listen 80; location / { location /x { } } }
    """)
    summary = model.summary()
    assert summary["servers"] == 1
    assert summary["locations"] == 2
    assert summary["upstreams"] == 1


def test_multiple_http_blocks_warning():
    tree, errors = parse_text("http { } http { }")
    loaded = Loaded("x", ".", tree, [ConfigFile("x", "", tree)], [], list(errors))
    model = build(loaded)
    assert any("http" in warning for warning in model.warnings)


def test_stream_block_counted():
    tree, _ = parse_text("stream { server { listen 9000; } }")
    loaded = Loaded("x", ".", tree, [ConfigFile("x", "", tree)], [], [])
    model = build(loaded)
    assert model.stream_blocks == 1
    assert model.servers == []


def test_server_outside_http_warning():
    tree, _ = parse_text("server { listen 80; }")
    loaded = Loaded("x", ".", tree, [ConfigFile("x", "", tree)], [], [])
    model = build(loaded)
    assert any("http" in warning for warning in model.warnings)


def test_http_directives_available():
    model = build_model("http { server_tokens off; server { listen 80; } }")
    assert model.servers[0].effective("server_tokens")[0].args == ["off"]


def test_location_chain():
    model = build_model("location /a/ { location /a/b/ { } }")
    child = model.servers[0].locations[0].children[0]
    assert [loc.pattern for loc in child.chain()] == ["/a/", "/a/b/"]


def test_server_iter_locations():
    model = build_model("location /a/ { location /a/b/ { } } location /c/ { }")
    assert len(model.servers[0].iter_locations()) == 3


def test_ports_set():
    model = build_model("listen 80; listen [::]:80;")
    assert model.servers[0].ports == {80}


def test_default_server_lookup():
    model = build_model("""
    server { listen 80 default_server; server_name _; }
    server { listen 80; server_name a.test; }
    """)
    assert model.default_server(80).names == ["_"]


def test_servers_on_port():
    model = build_model("server { listen 8080; } server { listen 80; }")
    assert len(model.servers_on(8080)) == 1
