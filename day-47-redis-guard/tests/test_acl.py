from __future__ import annotations

import pytest

from helpers import GOOD_HASH, REDIS_HASH, STRONG, STRONG_HASH
from redis_guard.acl import (COMMON_HASHES, Selector, allowed_entries, apply_tokens, check_permission,
                             default_user, glob_match, new_user, render_acl_line, rule_allows, sha256_hex,
                             user_fingerprint)
from redis_guard.commands import load_db

DB = load_db()
H = "#" + STRONG_HASH


def user(tokens, name="app", pubsub="resetchannels"):
    u = new_user(name, pubsub)
    apply_tokens(u, list(tokens), DB, pubsub)
    return u


# --------------------------------------------------------------------------- 글롭


@pytest.mark.parametrize("pattern,string,ok", [
    ("*", "anything", True),
    ("app:*", "app:1", True),
    ("app:*", "other:1", False),
    ("app:?", "app:1", True),
    ("app:?", "app:12", False),
    ("svc:[0-9]?*", "svc:12", True),
    ("svc:[0-9]?*", "svc:1a", True),
    ("svc:[0-9]?*", "svc:a12", False),
    ("svc:1[0-9]", "svc:123", False),
    ("[a-c]x", "bx", True),
    ("[a-c]x", "dx", False),
    ("[^a-c]x", "dx", True),
    ("[^a-c]x", "ax", False),
    ("a\\*b", "a*b", True),
    ("a\\*b", "axb", False),
    ("a[\\]]b", "a]b", True),
    ("**", "abc", True),
    ("a*b*c", "aXXbYYc", True),
    ("a*b*c", "aXXbYY", False),
    ("", "", True),
    ("", "a", False),
    ("*", "", True),
    ("?", "", False),
    ("app:1", "app:1", True),
    ("APP:*", "app:1", False),         # 대소문자 구분 (Redis stringmatchlen)
    ("[a-", "a", True),                 # Redis 처럼: 클래스가 안 닫혀도 마지막 글자를 패턴으로 본다
    ("a[", "a[", False),
])
def test_glob_match(pattern, string, ok):
    assert glob_match(pattern, string) is ok


# --------------------------------------------------------------------------- 토큰


def test_default_user_shape():
    u = default_user()
    assert u.enabled and u.nopass and u.allkeys and u.allchannels and u.grants_all_commands()
    assert render_acl_line(u) == "user default on nopass ~* &* +@all"


def test_new_user_defaults():
    u = new_user("app")
    assert not u.enabled and not u.nopass and u.passwords == [] and not u.allkeys
    assert not u.allchannels and u.channels == [] and [r.token() for r in u.rules] == ["-@all"]
    u2 = new_user("app", "allchannels")
    assert u2.allchannels is True
    assert render_acl_line(u2).endswith("&* -@all")


def test_basic_tokens_and_render():
    u = user(["on", ">" + STRONG, "resetkeys", "resetchannels", "-@all", "+@read", "+@write",
              "~app:*", "&app:events:*"])
    assert u.enabled and not u.nopass and u.passwords == [STRONG_HASH]
    assert [k.token() for k in u.keys] == ["~app:*"]
    assert u.channels == ["app:events:*"]
    line = render_acl_line(u)
    assert line.startswith(f"user app on #{STRONG_HASH} ~app:* &app:events:* -@all +@read +@write")
    assert ">" + STRONG not in line and STRONG not in line   # 원문은 어디에도 없다


def test_on_off_nopass_and_password_interaction():
    u = user(["on", ">" + STRONG, "nopass"])
    assert u.nopass and u.passwords == []       # nopass 가 비밀번호를 지운다
    u = user(["on", "nopass", ">" + STRONG])
    assert not u.nopass and u.passwords == [STRONG_HASH]  # 비밀번호를 넣으면 nopass 가 꺼진다
    u = user(["on", ">" + STRONG, "resetpass"])
    assert not u.nopass and u.passwords == []
    u = user(["on", "<" + STRONG])
    assert u.passwords == []
    u = user(["on", "<not-there"])
    assert not u.errors


def test_hash_tokens_and_invalid_hash():
    u = user(["on", H])
    assert u.passwords == [STRONG_HASH]
    u = user(["on", "!" + STRONG_HASH, "on", H, "!" + STRONG_HASH])
    assert u.passwords == []
    bad = user(["on", "#abcd"])
    assert [e.rule for e in bad.errors] == ["acl-hash-invalid"]
    bad2 = user(["on", "#" + "A" * 64])
    assert [e.rule for e in bad2.errors] == ["acl-hash-invalid"]


def test_percent_read_write_key_patterns():
    u = user(["on", "%R~r:*", "%W~w:*", "%RW~rw:*", "~all:*"])
    assert [(k.pattern, k.read, k.write) for k in u.keys] == [
        ("r:*", True, False), ("w:*", False, True), ("rw:*", True, True), ("all:*", True, True)]
    assert [k.token() for k in u.keys] == ["%R~r:*", "%W~w:*", "~rw:*", "~all:*"]


def test_allkeys_and_pattern_after_allkeys():
    u = user(["on", "allkeys"])
    assert u.allkeys and u.keys == []
    u = user(["on", "~app:*", "~*"])
    assert u.allkeys and u.keys == []
    u = user(["on", "~*", "~*"])                 # ~* 반복은 허용
    assert not u.errors and u.allkeys
    u = user(["on", "~*", "~app:*"])
    assert [e.rule for e in u.errors] == ["acl-pattern-after-allkeys"]
    u = user(["on", "allkeys", "resetkeys", "~app:*"])
    assert not u.errors and not u.allkeys and [k.pattern for k in u.keys] == ["app:*"]
    u = user(["on", "%R~*"])
    assert not u.allkeys and [(k.pattern, k.read, k.write) for k in u.keys] == [("*", True, False)]


def test_channels_rules():
    u = user(["on", "&news:*", "&alerts"])
    assert u.channels == ["news:*", "alerts"] and not u.allchannels
    u = user(["on", "&*"])
    assert u.allchannels and u.channels == []
    u = user(["on", "allchannels", "&*"])
    assert not u.errors and u.allchannels
    u = user(["on", "&*", "&x"])
    assert [e.rule for e in u.errors] == ["acl-channel-after-allchannels"]
    u = user(["on", "&*", "resetchannels", "&x"])
    assert not u.errors and u.channels == ["x"]
    u = user(["on", "allchannels", "&x"])
    assert [e.rule for e in u.errors] == ["acl-channel-after-allchannels"]


def test_command_rules_categories_subcommands_firstarg():
    u = user(["on", "-@all", "+@read", "+get", "+config|get", "+select|0", "+@dangerous"])
    kinds = [(r.op, r.kind, r.target, r.arg) for r in u.rules]
    assert kinds == [("-", "all", "all", ""), ("+", "category", "read", ""), ("+", "command", "get", ""),
                     ("+", "subcommand", "config", "get"), ("+", "firstarg", "select", "0"),
                     ("+", "category", "dangerous", "")]
    assert u.grants_all_commands() is False
    u = user(["on", "+@all"])
    assert u.grants_all_commands() is True and [r.token() for r in u.rules] == ["+@all"]
    u = user(["on", "-@all", "+get", "+@all"])
    assert [r.token() for r in u.rules] == ["+@all"]     # 앞의 규칙은 가려진다
    u = user(["on", "+@all", "-config|set"])
    assert [r.token() for r in u.rules] == ["+@all", "-config|set"]
    u = user(["on", "allcommands", "-@dangerous"])
    assert [r.token() for r in u.rules] == ["+@all", "-@dangerous"]
    u = user(["on", "allcommands", "nocommands"])
    assert [r.token() for r in u.rules] == ["-@all"]


@pytest.mark.parametrize("tok,rule", [
    ("+nosuchcmd", "acl-command-unknown"),
    ("-nosuchcmd", "acl-command-unknown"),
    ("+config|nosuch", "acl-command-unknown"),
    ("+config|0", "acl-command-unknown"),
    ("+@nosuch", "acl-category-unknown"),
    ("bogus", "acl-user-token-unknown"),
    ("+", "acl-user-token-unknown"),
    ("run", "acl-user-token-unknown"),
])
def test_bad_tokens(tok, rule):
    u = user(["on", tok])
    assert [e.rule for e in u.errors] == [rule]


def test_empty_password_and_uppercase_commands():
    u = user(["on", ">", "~*", "+GET"])
    assert not u.errors and u.passwords == [sha256_hex("")]
    assert [r.token() for r in u.rules] == ["-@all", "+get"]


def test_reset_clears_everything():
    u = user(["on", "+@all", "~*", "&*", ">" + STRONG, "reset"])
    assert not u.enabled and not u.nopass and u.passwords == []
    assert not u.allkeys and u.keys == [] and not u.allchannels and u.channels == []
    assert [r.token() for r in u.rules] == ["-@all"]
    assert u.selectors == [] and render_acl_line(u).endswith("resetchannels -@all")


def test_selectors_parse_and_render():
    u = user(["on", "nopass", "~app:*", "-@all", "+get", "(+set", "~cache:*", ")"])
    assert not u.errors and len(u.selectors) == 1
    sel = u.selectors[0]
    assert [r.token() for r in sel.rules] == ["+set"]
    assert [k.token() for k in sel.keys] == ["~cache:*"]
    assert not sel.allkeys and sel.channels == [] and not sel.allchannels
    assert "(~cache:* resetchannels -@all +set)" in render_acl_line(u)
    u = user(["on", "()", "(+get", "~a:*)", "(+set", "~b:*)"])
    assert not u.errors and len(u.selectors) == 3
    assert [k.pattern for k in u.selectors[1].keys] == ["a:*"]
    assert [k.pattern for k in u.selectors[2].keys] == ["b:*"]
    u = user(["on", "(+get", "~*)"])
    assert u.selectors[0].allkeys is True
    u = user(["on", "(+get", "~a:*"])
    assert [e.rule for e in u.errors] == ["acl-selector-unbalanced"]
    u = user(["on", "+get", ")"])
    assert [e.rule for e in u.errors] == ["acl-selector-unbalanced"]
    u = user(["on", "(+get", "(+set", ")"])
    assert [e.rule for e in u.errors] == ["acl-selector-unbalanced"]
    u = user(["on", "(on)", "(>pw)"])
    assert [e.rule for e in u.errors] == ["acl-user-token-unknown"]


def test_selector_channels_and_allchannels():
    u = user(["on", "resetchannels", "-@all", "(+publish", "&news:*", ")"])
    assert u.selectors[0].channels == ["news:*"] and not u.selectors[0].allchannels
    u = user(["on", "(+publish", "&*)"])
    assert u.selectors[0].allchannels is True


def test_sanitize_flag():
    u = user(["on", "skip-sanitize-payload"])
    assert u.sanitize_payload is False
    u = user(["on", "skip-sanitize-payload", "sanitize-payload"])
    assert u.sanitize_payload is True


def test_user_fingerprint_ignores_plaintext_and_raw():
    a = user(["on", ">" + STRONG, "~app:*", "-@all", "+get"])
    b = user(["on", H, "~app:*", "-@all", "+get"])
    assert user_fingerprint(a) == user_fingerprint(b)
    c = user(["on", H, "~app:*", "-@all", "+set"])
    assert user_fingerprint(a) != user_fingerprint(c)
    assert STRONG not in str(user_fingerprint(a))


def test_common_hashes_cover_list():
    assert sha256_hex("redis") in COMMON_HASHES
    assert sha256_hex(STRONG) not in COMMON_HASHES


def test_apply_tokens_stops_at_first_error():
    u = user(["on", ">pw", "+nosuchcmd", "+get"])
    assert [e.rule for e in u.errors] == ["acl-command-unknown"]
