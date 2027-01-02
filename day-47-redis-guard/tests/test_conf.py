from __future__ import annotations

import pytest

from redis_guard.commands import load_db
from redis_guard.conf import (Directive, ConfDoc, bind_addresses, effective_config, looks_like_inline_comment,
                              parse_bool, parse_config_text, parse_config_with_includes, parse_memory,
                              parse_octal, split_args)

DB = load_db()


@pytest.mark.parametrize("line,expected", [
    ('port 6379', ['port', '6379']),
    ('  bind 127.0.0.1 ::1  ', ['bind', '127.0.0.1', '::1']),
    ('requirepass "a b c"', ['requirepass', 'a b c']),
    ("requirepass 'a b'", ['requirepass', 'a b']),
    ('requirepass "\\x41BC"', ['requirepass', 'ABC']),
    ('requirepass "a\\nb"', ['requirepass', 'a\nb']),
    ('requirepass "a\\tb"', ['requirepass', 'a\tb']),
    ('requirepass "a\\rb"', ['requirepass', 'a\rb']),
    ('requirepass "a\\bb"', ['requirepass', 'a\bb']),
    ('logfile ""', ['logfile', '']),
    ("logfile ''", ['logfile', '']),
    ('requirepass "a\\qb"', ['requirepass', 'aqb']),
    ("user app on >'pass word'", ['user', 'app', 'on', '>pass word']),
    ('user app on >"pass word 1234"', ['user', 'app', 'on', '>pass word 1234']),
    ('save ""', ['save', '']),
    ('requirepass "a\'b"', ['requirepass', "a'b"]),
    ("requirepass 'a\"b'", ['requirepass', 'a"b']),
    ('   ', []),
])
def test_split_args_like_redis(line, expected):
    assert split_args(line) == expected


@pytest.mark.parametrize("line", [
    'requirepass "abc',
    "requirepass 'abc",
    'requirepass "abc"x',
    "requirepass 'abc'x",
])
def test_split_args_errors(line):
    assert split_args(line) is None


@pytest.mark.parametrize("text,expected", [
    ("1", 1), ("100", 100), ("1k", 1000), ("1kb", 1024), ("512mb", 512 * 1024 ** 2),
    ("2gb", 2 * 1024 ** 3), ("1g", 1000 ** 3), ("1.5kb", 1536), ("10MB", 10 * 1024 ** 2),
])
def test_parse_memory(text, expected):
    assert parse_memory(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "1zb", "1.5", "kb", "1gbx"])
def test_parse_memory_invalid(text):
    assert parse_memory(text) is None


def test_parse_bool_and_octal():
    assert parse_bool("yes") is True and parse_bool("NO") is False and parse_bool("maybe") is None
    assert parse_octal("700") == 0o700 and parse_octal("777") == 0o777
    assert parse_octal("888") is None and parse_octal("2000") is None


def test_comments_only_at_line_start():
    doc = parse_config_text("# c1\n   # c2\n\t# c3\nport 6379\n", "r.conf", db=DB)
    assert [d.name for d in doc.directives] == ["port"]
    assert len(doc.comments) == 3
    d = parse_config_text("bind 127.0.0.1 # note\n", "r.conf", db=DB)
    assert looks_like_inline_comment(d.directives[0])
    assert "file-inline-comment" in {i.rule for i in d.issues}
    d2 = parse_config_text("maxmemory 1gb # cap\n", "r.conf", db=DB)
    assert "file-wrong-arity" in {i.rule for i in d2.issues}
    assert "file-inline-comment" in {i.rule for i in d2.issues}


def test_case_insensitive_directive_names_and_args_kept():
    doc = parse_config_text("PORT 6379\nProtected-Mode YES\n", "r.conf", db=DB)
    assert [d.name for d in doc.directives] == ["port", "protected-mode"]
    assert doc.directives[1].args == ["Protected-Mode", "YES"]


def test_user_hash_token_is_not_inline_comment():
    doc = parse_config_text("user app on #" + "a" * 64 + " ~app:* +get\n", "r.conf", db=DB)
    assert "file-inline-comment" not in {i.rule for i in doc.issues}
    assert not doc.issues


def test_unknown_and_deprecated_and_alias():
    doc = parse_config_text("fooobar yes\nlist-max-ziplist-entries 512\nslaveof 10.0.0.1 6379\nport 6379\n",
                            "r.conf", db=DB)
    issues = [i.rule for i in doc.issues]
    assert "file-unknown-directive" in issues
    assert "file-deprecated-directive" in issues
    names = [d.name for d in doc.directives]
    assert "replicaof" in names and "slaveof" not in names
    assert doc.last("replicaof").args == ["slaveof", "10.0.0.1", "6379"]


@pytest.mark.parametrize("text,rule", [
    ('requirepass "abc\n', "file-unbalanced-quote"),
    ("port 6379 6380\n", "file-wrong-arity"),
    ("protected-mode maybe\n", "file-bad-bool"),
    ("port 70000\n", "file-bad-number"),
    ("timeout -5\n", "file-bad-number"),
    ("unixsocketperm 999\n", "file-bad-number"),
    ("maxmemory 1zb\n", "file-bad-memory"),
    ("loglevel loud\n", "file-bad-enum"),
    ("maxmemory-policy nope\n", "file-bad-enum"),
    ("save 0 0\n", "file-save-invalid"),
    ("save 900\n", "file-save-invalid"),
    ("save 900 1 # note\n", "file-save-invalid"),
    ("dbfilename sub/dump.rdb\n", "file-bad-filename"),
    ("appendfilename sub/a.aof\n", "file-bad-filename"),
    ("rename-command NOSUCH xyz\n", "file-rename-unknown"),
    ("rename-command CONFIG GET\n", "file-rename-collision"),
    ("replicaof 10.0.0.1 abc\n", "repl-replicaof-bad-port"),
    ("fooobar yes\n", "file-unknown-directive"),
    ("list-max-ziplist-entries 512\n", "file-deprecated-directive"),
    ("protected-mode maybe\n", "file-bad-bool"),
])
def test_validation_issues(text, rule):
    doc = parse_config_text(text, "r.conf", db=DB)
    assert rule in {i.rule for i in doc.issues}


def test_binary_and_empty_file():
    b = parse_config_text("port 6379\x00\nbind 127.0.0.1\n", "r.conf", db=DB)
    assert b.binary and "file-binary" in {i.rule for i in b.issues}
    e = parse_config_text("# only a comment\n\n", "r.conf", db=DB)
    assert e.empty and "file-empty" in {i.rule for i in e.issues}
    assert parse_config_text("", "r.conf", db=DB).empty


def test_include_inline_and_unresolved_and_cycle():
    doc = parse_config_with_includes("include extra.conf\nport 6379\n", "r.conf",
                                     {"extra.conf": "maxmemory 100mb\n"}, db=DB)
    names = [d.name for d in doc.directives]
    assert names == ["maxmemory", "port"]
    assert doc.directives[0].file == "extra.conf" and doc.directives[0].line == 1
    assert doc.includes[0]["resolved"] == "extra.conf"
    miss = parse_config_with_includes("include nope.conf\nport 6379\n", "r.conf", {}, db=DB)
    assert miss.includes[0]["resolved"] is None
    cyc = parse_config_with_includes("include same.conf\n", "r.conf",
                                     {"same.conf": "include same.conf\n"}, db=DB)
    assert "file-include-cycle" in {i.rule for i in cyc.issues}


def test_effective_config_last_wins_and_defaults():
    doc = parse_config_text("port 6379\nport 6380\nprotected-mode no\nmaxmemory 1gb\nbind 127.0.0.1 -::1\n",
                            "r.conf", db=DB)
    eff = effective_config(doc, DB)
    assert eff["port"] == "6380"
    assert eff["protected-mode"] == "no"
    assert eff["maxmemory"] == str(1024 ** 3)
    assert eff["bind"] == "127.0.0.1 -::1"
    assert eff["appendonly"] == "no"          # 기본값
    assert eff["loglevel"] == "notice"
    assert eff["__bind_explicit__"] == "1"


def test_effective_config_save_and_bind_and_cluster():
    doc = parse_config_text("save 100 5\nsave 200 10\n", "r.conf", db=DB)
    eff = effective_config(doc, DB)
    assert eff["save"] == "100 5 200 10"
    doc = parse_config_text('save ""\n', "r.conf", db=DB)
    assert effective_config(doc, DB)["save"] == ""
    doc = parse_config_text("port 6379\n", "r.conf", db=DB)
    eff = effective_config(doc, DB)
    assert eff["__bind_explicit__"] == "0" and eff["bind"] == "* -::*"
    doc = parse_config_text("cluster-enabled yes\n", "r.conf", db=DB)
    assert effective_config(doc, DB)["databases"] == "1"


def test_bind_addresses_variants():
    def eff(text):
        doc = parse_config_text(text, "r.conf", db=DB)
        return effective_config(doc, DB)

    def info(text):
        e = eff(text)
        b = bind_addresses(e)
        b["explicit"] = "bind" in e and e.get("__bind_explicit__") == "1"
        return b

    assert info("port 6379\n")["wildcard_v4"] is True          # 기본 '* -::*'
    assert info("port 6379\n")["explicit"] is False
    assert info("bind 127.0.0.1\n")["loopback_only"] is True
    assert info("bind 0.0.0.0\n")["wildcard_v4"] is True
    assert info("bind *\n")["wildcard_v4"] is True
    assert info("bind 127.0.0.1 -::*\n")["wildcard_v6"] is False
    assert info("bind 127.0.0.1 ::\n")["wildcard_v6"] is True
    assert info("bind 10.1.2.3\n")["public"] == ["10.1.2.3"]
    assert info("bind 127.0.0.1 127.0.0.2\n")["loopback_only"] is True
