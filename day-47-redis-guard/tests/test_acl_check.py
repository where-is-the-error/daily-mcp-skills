from __future__ import annotations

import pytest

from helpers import STRONG_HASH
from redis_guard.acl import (allowed_entries, apply_tokens, check_permission, default_user, new_user,
                             resolve_command)
from redis_guard.commands import load_db

DB = load_db()
H = "#" + STRONG_HASH


def u(tokens, name="app"):
    user = new_user(name)
    apply_tokens(user, list(tokens), DB)
    return user


def allowed(user, command, keys=None, channel=None, args=None):
    return check_permission(user, DB, command, keys=keys, channel=channel, args=args).allowed


def test_default_user_allows_everything_and_disabled_denies():
    d = default_user()
    assert allowed(d, "GET", ["x"]) and allowed(d, "SET", ["x"]) and allowed(d, "FLUSHALL")
    off = new_user("off")
    res = check_permission(off, DB, "GET", keys=["x"])
    assert not res.allowed and "꺼져" in res.detail
    assert allowed(u(["on", "nopass", "~x:*", "-@all", "+get"]), "GET", ["x:1"]) is True
    assert allowed(u(["on", "nopass", "~x:*", "-@all", "+get"]), "GET", ["y:1"]) is False


def test_basic_read_write_with_key_scope():
    app = u(["on", "+@read", "+@write", "~app:*", "&app:events:*", "-@dangerous", "-@admin"])
    assert allowed(app, "GET", ["app:1"])
    assert allowed(app, "SET", ["app:1"], args=["app:1", "v"])
    assert not allowed(app, "GET", ["read:1"])
    assert not allowed(app, "SET", ["read:1"])
    assert not allowed(app, "FLUSHALL")
    assert not allowed(app, "CONFIG", args=["GET", "maxmemory"])
    res = check_permission(app, DB, "GET", keys=["read:1"])
    assert res.reason == "key" and "쓰기" not in res.detail


def test_rule_order_last_match_wins():
    usr = u(["on", "+@all", "-config|set", "~*"])
    assert allowed(usr, "CONFIG", args=["GET", "maxmemory"])
    assert not allowed(usr, "CONFIG", args=["SET", "maxmemory", "1"])
    usr = u(["on", "-@all", "+config|get", "+config", "~*"])
    assert allowed(usr, "CONFIG", args=["SET", "maxmemory", "1"])
    usr = u(["on", "-@all", "+@read", "-get", "~*"])
    assert not allowed(usr, "GET", ["x"])
    assert allowed(usr, "MGET", ["x", "y"])
    usr = u(["on", "-@all", "+get", "-get", "~*"])
    assert not allowed(usr, "GET", ["x"])
    usr = u(["on", "+@read", "-@read", "+@read", "~*"])
    assert allowed(usr, "GET", ["x"])


def test_percent_read_write_flags():
    rw = u(["on", "%R~r:*", "%W~w:*", "-@all", "+@read", "+@write"])
    assert allowed(rw, "EXISTS", ["r:1"])
    assert not allowed(rw, "DEL", ["r:1"])
    assert allowed(rw, "SET", ["w:1"], args=["w:1", "v"])
    assert not allowed(rw, "GET", ["w:1"])
    res = check_permission(rw, DB, "DEL", keys=["r:1"])
    assert res.reason == "key"
    both = u(["on", "%RW~x:*", "-@all", "+@read", "+@write"])
    assert allowed(both, "GET", ["x:1"]) and allowed(both, "SET", ["x:1"])
    ro_all = u(["on", "%R~*", "-@all", "+@read", "+@write"])
    assert allowed(ro_all, "GET", ["anything"]) and not allowed(ro_all, "SET", ["anything"])


def test_allkeys_makes_key_check_pass():
    usr = u(["on", "~*", "-@all", "+get"])
    assert allowed(usr, "GET", ["anything:at:all"])
    usr = u(["on", "allkeys", "-@all", "+get"])
    assert allowed(usr, "GET", ["x"])


def test_subcommand_rules():
    cfg = u(["on", "~*", "-@all", "+config|get"])
    assert allowed(cfg, "CONFIG", args=["GET", "maxmemory"])
    assert allowed(cfg, "config|get", args=["maxmemory"])
    assert not allowed(cfg, "CONFIG", args=["SET", "maxmemory", "1"])
    res = check_permission(cfg, DB, "CONFIG", args=["SET", "maxmemory", "1"])
    assert res.entry == "config|set" and res.reason == "command"
    whole = u(["on", "~*", "-@all", "+config"])
    assert allowed(whole, "CONFIG", args=["SET", "maxmemory", "1"])
    assert allowed(whole, "CONFIG", args=["GET", "maxmemory"])


def test_firstarg_rules():
    sel = u(["on", "~*", "-@all", "+select|0"])
    assert allowed(sel, "SELECT", args=["0"])
    assert not allowed(sel, "SELECT", args=["1"])
    assert not allowed(sel, "SELECT")
    getter = u(["on", "~*", "-@all", "+get|foo"])
    assert allowed(getter, "GET", ["foo"], args=["foo"])
    assert not allowed(getter, "GET", ["bar"], args=["bar"])


def test_category_matching_and_unknown():
    rd = u(["on", "~*", "-@all", "+@read"])
    assert allowed(rd, "GET", ["x"]) and allowed(rd, "STS", ["x"]) is False
    assert allowed(rd, "EXISTS", ["x"])
    assert not allowed(rd, "SET", ["x"])
    assert allowed(rd, "CONFIG", args=["GET", "maxmemory"]) is False  # config|get 은 admin·dangerous, read 아님


def test_channel_rules_and_pubsub():
    ch = u(["on", "~*", "&news:*", "&alerts:[0-9]", "-@all", "+@pubsub"])
    assert allowed(ch, "PUBLISH", channel="news:1") is True       # publish 는 @pubsub 카테고리
    pub = u(["on", "~*", "&news:*", "&alerts:[0-9]", "-@all", "+publish", "+subscribe"])
    assert allowed(pub, "PUBLISH", channel="news:1")
    assert not allowed(pub, "PUBLISH", channel="other")
    assert allowed(pub, "SUBSCRIBE", channel="alerts:7")
    assert not allowed(pub, "SUBSCRIBE", channel="alerts:x")
    res = check_permission(pub, DB, "SUBSCRIBE", channel="other")
    assert res.reason == "channel"
    allch = u(["on", "~*", "&*", "-@all", "+publish"])
    assert allowed(allch, "PUBLISH", channel="whatever")
    none = u(["on", "~*", "-@all", "+publish"])
    assert not allowed(none, "PUBLISH", channel="x")
    # 채널을 안 주면 채널 검사는 하지 않는다
    assert allowed(none, "PUBLISH") is True


def test_selectors_add_permissions():
    sel = u(["on", "-@all", "+get", "~a:*", "(+set", "~b:*)", "(+publish", "&news:*)"])
    assert allowed(sel, "GET", ["a:1"])
    assert not allowed(sel, "GET", ["b:1"])
    assert allowed(sel, "SET", ["b:1"])
    assert not allowed(sel, "SET", ["a:1"])       # 선택자 키는 root 키를 물려받지 않는다
    assert allowed(sel, "PUBLISH", channel="news:1")
    assert not allowed(sel, "PUBLISH", channel="other")
    res = check_permission(sel, DB, "SET", keys=["b:1"])
    assert res.allowed and res.layer == "selector 1" and res.rule == "+set"
    res = check_permission(sel, DB, "SET", keys=["c:1"])
    assert not res.allowed and res.reason == "key"


def test_selector_allcommands_and_firstarg():
    sel = u(["on", "-@all", "(+@all", "~*)"])
    assert allowed(sel, "SET", ["x"])
    res = check_permission(sel, DB, "SET", keys=["x"])
    assert res.layer == "selector 1"


def test_unknown_command_and_error_user():
    usr = u(["on", "~*", "-@all", "+get"])
    res = check_permission(usr, DB, "NOSUCHCMD")
    assert not res.allowed and res.reason == "unknown-command"
    bad = u(["on", "+nosuchcmd"])
    res = check_permission(bad, DB, "GET", ["x"])
    assert not res.allowed and res.reason == "error"
    res = check_permission(usr, DB, "CONFIG|nosuch")
    assert res.reason == "unknown-command"
    res = check_permission(usr, DB, "NOSUCH|sub")
    assert res.reason == "unknown-command"


def test_unknown_command_with_partial_container_args():
    usr = u(["on", "~*", "-@all", "+@all"])
    res = check_permission(usr, DB, "CONFIG", args=["NOSUCHSUB"])
    # 컨테이너 명령에 모르는 하위 명령 → 컨테이너 자체는 카테고리(slow)뿐, +@all 이라 허용으로 남는다
    assert res.allowed is True
    assert resolve_command(DB, "CONFIG", ["GET", "x"])[0] == ("config", "get", "x", DB.get("config|get"))
    assert resolve_command(DB, "NOSUCH")[1]


def test_allowed_entries_matches_check_permission():
    usr = u(["on", "~*", "resetchannels", "-@all", "+@read", "+@write", "-@dangerous", "-@admin"])
    entries = allowed_entries(usr, DB)
    names = {n for n, ok in entries.items() if ok}
    assert "get" in names and "set" in names
    assert "flushall" not in names and "config|get" not in names and "keys" not in names
    for name in ["get", "set", "del", "mget", "exists", "hsET".lower(), "expire"]:
        entry = DB.get(name)
        res = check_permission(usr, DB, name.upper())
        assert res.allowed == entries[name], name
    # 컨테이너 명령 자체는 실행되지 않으므로 목록에서 빠진다
    assert "config" not in names


def test_commands_that_need_no_keys_ignore_key_patterns():
    p = u(["on", "~a:*", "-@all", "+ping"])
    assert allowed(p, "PING")
    assert allowed(p, "GET", ["a:1"]) is False        # get 권한 자체가 없다
    q = u(["on", "-@all", "+ping"])
    assert allowed(q, "PING")
