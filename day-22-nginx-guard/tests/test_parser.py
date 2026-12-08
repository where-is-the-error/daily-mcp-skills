"""렉서·파서 — 문법을 정확히 읽는가."""

from __future__ import annotations

from pathlib import Path

import pytest

from nginx_guard.parser import ConfigFile, Directive, lex, load, parse_text


def test_simple_directive():
    tree, errors = parse_text("worker_processes auto;\n")
    assert errors == []
    assert tree[0].name == "worker_processes"
    assert tree[0].args == ["auto"]
    assert tree[0].block is None


def test_block_and_nested():
    tree, errors = parse_text("http { server { listen 80; } }")
    assert errors == []
    assert tree[0].name == "http"
    assert tree[0].block[0].name == "server"
    assert tree[0].block[0].block[0].args == ["80"]


def test_multiple_args():
    tree, _ = parse_text("listen 127.0.0.1:8080 ssl http2;")
    assert tree[0].args == ["127.0.0.1:8080", "ssl", "http2"]


def test_comment_to_end_of_line():
    tree, _ = parse_text("listen 80; # 주석\nserver_name a.test;")
    assert [d.name for d in tree] == ["listen", "server_name"]


def test_hash_inside_quoted_value():
    tree, _ = parse_text('return 200 "a#b";')
    assert tree[0].args == ["200", "a#b"]


def test_hash_inside_word_is_literal():
    tree, _ = parse_text("server_name a#b;")
    assert tree[0].args == ["a#b"]


def test_quoted_argument_with_spaces():
    tree, _ = parse_text('add_header X "a b c";')
    assert tree[0].args == ["X", "a b c"]


def test_escaped_quote_inside_quotes():
    tree, _ = parse_text(r'return 200 "say \"hi\"";')
    assert tree[0].args[1] == 'say "hi"'


def test_unknown_escape_keeps_backslash():
    tree, _ = parse_text(r"location ~ \.php$ { }")
    assert tree[0].args == ["~", r"\.php$"]


def test_variable_braces_are_part_of_word():
    tree, _ = parse_text("listen ${NGINX_PORT};")
    assert tree[0].args == ["${NGINX_PORT}"]


def test_variable_braces_with_default():
    tree, _ = parse_text("proxy_set_header X-Test ${msec}${request_id};")
    assert tree[0].args[1] == "${msec}${request_id}"


def test_escaped_semicolon_in_word():
    tree, _ = parse_text(r"return 200 a\;b;")
    assert tree[0].args[1] == "a;b"


def test_if_parentheses_removed():
    tree, _ = parse_text("if ($host = a.test) { return 200 ok; }")
    assert tree[0].args == ["$host", "=", "a.test"]


def test_if_without_space_after_paren():
    tree, _ = parse_text("if (!-e $request_filename) { break; }")
    assert tree[0].args == ["!-e", "$request_filename"]


def test_lua_block_raw_text():
    text = "location / { content_by_lua_block {\n  local x = 1\n  if x then return end\n} }"
    tree, errors = parse_text(text)
    assert errors == []
    lua = tree[0].block[0]
    assert lua.name == "content_by_lua_block"
    assert "local x = 1" in lua.args[-1]
    assert lua.block == []


def test_lua_block_nested_braces():
    text = "access_by_lua_block { if x then y() end }"
    tree, errors = parse_text(text)
    assert errors == []
    assert "if x then y() end" in tree[0].args[-1]


def test_missing_semicolon_is_reported():
    _, errors = parse_text("listen 80")
    assert any("`;`" in error.message for error in errors)


def test_unclosed_brace_is_reported():
    _, errors = parse_text("http { server { listen 80; }")
    assert any("닫히지" in error.message for error in errors)


def test_unclosed_quote_is_reported():
    _, errors = parse_text('return 200 "no end;')
    assert any("따옴표" in error.message for error in errors)


def test_stray_close_brace_is_reported():
    _, errors = parse_text("}")
    assert any("짝이 없는" in error.message for error in errors)


def test_empty_semicolon_is_reported():
    _, errors = parse_text(";")
    assert any("빈 지시어" in error.message for error in errors)


def test_bom_is_ignored():
    tree, errors = parse_text("\ufeffworker_processes auto;")
    assert errors == []
    assert tree[0].name == "worker_processes"


def test_crlf():
    tree, errors = parse_text("listen 80;\r\nserver_name a.test;\r\n")
    assert errors == []
    assert [d.name for d in tree] == ["listen", "server_name"]


def test_order_is_kept():
    tree, _ = parse_text("b 1; a 2;")
    assert [d.name for d in tree] == ["b", "a"]
    assert tree[0].order < tree[1].order


def test_lexer_token_positions():
    tokens, errors = lex("listen 80;")
    assert errors == []
    assert [t.kind for t in tokens] == ["word", "word", ";"]
    assert tokens[0].line == 1 and tokens[0].col == 1
    assert tokens[2].offset == 9


def test_include_glob_expands_in_order(tmp_path: Path):
    (tmp_path / "conf.d").mkdir()
    (tmp_path / "conf.d" / "b.conf").write_text("server_name b.test;", encoding="utf-8")
    (tmp_path / "conf.d" / "a.conf").write_text("server_name a.test;", encoding="utf-8")
    (tmp_path / "nginx.conf").write_text("http { include conf.d/*.conf; }", encoding="utf-8")
    loaded = load(tmp_path / "nginx.conf")
    assert loaded.errors == []
    assert [d.args[0] for d in loaded.directives[0].block] == ["a.test", "b.test"]
    assert len(loaded.files) == 3


def test_include_missing_is_error(tmp_path: Path):
    (tmp_path / "nginx.conf").write_text("include nope.conf;", encoding="utf-8")
    loaded = load(tmp_path / "nginx.conf")
    assert any(error.kind == "include" for error in loaded.errors)
    assert loaded.includes[0].missing is True


def test_include_cycle_is_reported(tmp_path: Path):
    (tmp_path / "a.conf").write_text("include b.conf;", encoding="utf-8")
    (tmp_path / "b.conf").write_text("include a.conf;", encoding="utf-8")
    (tmp_path / "nginx.conf").write_text("include a.conf;", encoding="utf-8")
    loaded = load(tmp_path / "nginx.conf")
    assert any("순환" in error.message for error in loaded.errors)


def test_include_relative_to_explicit_prefix(tmp_path: Path):
    (tmp_path / "snippets").mkdir()
    (tmp_path / "snippets" / "x.conf").write_text("server_name x.test;", encoding="utf-8")
    (tmp_path / "conf" / "nginx.conf").parent.mkdir()
    (tmp_path / "conf" / "nginx.conf").write_text("include snippets/x.conf;", encoding="utf-8")
    loaded = load(tmp_path / "conf" / "nginx.conf", prefix=tmp_path)
    assert loaded.errors == []
    assert loaded.directives[0].args == ["x.test"]


def test_no_includes_keeps_directive(tmp_path: Path):
    (tmp_path / "nginx.conf").write_text("include conf.d/*.conf;", encoding="utf-8")
    loaded = load(tmp_path / "nginx.conf", follow_includes=False)
    assert loaded.directives[0].name == "include"


def test_latin1_fallback(tmp_path: Path):
    (tmp_path / "nginx.conf").write_bytes("server_name café.test;".encode("latin-1"))
    loaded = load(tmp_path / "nginx.conf")
    assert "café.test" in loaded.files[0].text


def test_include_in_block(tmp_path: Path):
    (tmp_path / "snippets").mkdir()
    (tmp_path / "snippets" / "h.conf").write_text("add_header X-Test 1 always;", encoding="utf-8")
    (tmp_path / "nginx.conf").write_text("http { include snippets/h.conf; }", encoding="utf-8")
    loaded = load(tmp_path / "nginx.conf")
    assert loaded.directives[0].block[0].name == "add_header"


def test_directive_text_roundtrip():
    tree, _ = parse_text('add_header X-Frame-Options "SAMEORIGIN";')
    assert tree[0].text() == "add_header X-Frame-Options SAMEORIGIN"


def test_directive_text_quotes_spaces():
    tree, _ = parse_text('add_header X "a b";')
    assert '"a b"' in tree[0].text()


def test_parse_empty_file():
    tree, errors = parse_text("")
    assert tree == [] and errors == []


def test_comments_only():
    tree, errors = parse_text("# a\n# b\n")
    assert tree == [] and errors == []


def test_directive_where():
    tree, _ = parse_text("\n\nlisten 80;")
    assert tree[0].where().endswith(":3")
