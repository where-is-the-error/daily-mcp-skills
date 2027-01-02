from __future__ import annotations

import os

import pytest

from helpers import AFTER_DIR, BEFORE_DIR, BEFORE_ACL, BEFORE_CONF, STRONG_HASH
from redis_guard.acl import check_permission, sha256_hex, user_fingerprint
from redis_guard.audit import audit_paths
from redis_guard.bundle import load_bundle
from redis_guard.commands import load_db
from redis_guard.fix import CONF_FIXES, plan_fixes, write_fixed

DB = load_db()


@pytest.fixture(scope="module")
def before_bundle():
    return load_bundle([BEFORE_DIR])


@pytest.fixture(scope="module")
def outcome(before_bundle, tmp_path_factory):
    out = tmp_path_factory.mktemp("fix") / "fixed"
    return write_fixed(before_bundle, out)


def test_plan_counts_and_rules(before_bundle):
    plan = plan_fixes(before_bundle)
    assert plan.count == 17
    assert len(plan.rules_touched()) == 15
    conf_items = [i for i in plan.items if i.kind == "conf"]
    hash_items = [i for i in plan.items if i.kind == "hash"]
    drop_items = [i for i in plan.items if i.kind == "drop-comment"]
    assert len(conf_items) == 13 and len(hash_items) == 3 and len(drop_items) == 1
    assert "protected-mode no → protected-mode yes" in " ".join(f"{i.before} → {i.after}" for i in conf_items)
    assert plan.refused == ""


def test_write_fixed_outcome(outcome):
    b, a, c = outcome["before"], outcome["after"], outcome["compare"]
    assert outcome["meaning_ok"] is True
    assert len(outcome["files"]) == 2
    assert b.counts == {"block": 17, "warn": 72, "note": 23, "hold": 0} and b.score == 0
    assert a.counts == {"block": 16, "warn": 56, "note": 21, "hold": 0} and a.score == 0
    assert len(c["resolved_rules"]) == 17 and c["new_rules"] == []
    assert c["resolved_findings"] == 19
    assert "acl-file-comment-line" in c["resolved_rules"]
    assert "acl-plaintext-password" in c["resolved_rules"]
    assert "aclx" not in " ".join(c["new_rules"])


def test_fixed_files_hash_passwords_and_drop_comments(outcome):
    out = outcome["out_dir"]
    conf = open(os.path.join(out, "redis.conf"), encoding="utf-8").read()
    acl = open(os.path.join(out, "users.acl"), encoding="utf-8").read()
    assert "protected-mode yes" in conf and "protected-mode no" not in conf
    assert "enable-debug-command no" in conf and "enable-debug-command yes" not in conf
    assert "unixsocketperm 700" in conf and "777" not in conf
    assert "appendfsync everysec" in conf
    assert "#ac9689e2272427085e35b9d3e3e8bed88cb3434828b43b86fc0596cad4c6e270" in acl
    assert ">admin1234" not in acl and ">app-password-1234" not in acl and ">password" not in acl
    assert not acl.startswith("# Day 47")
    # 줄 수: 주석 한 줄만 빠졌다
    assert len(acl.splitlines()) == len(open(BEFORE_ACL, encoding="utf-8").read().splitlines()) - 1
    # 원본은 그대로
    assert "protected-mode no" in open(BEFORE_CONF, encoding="utf-8").read()
    assert ">admin1234" in open(BEFORE_ACL, encoding="utf-8").read()


def test_hashed_password_keeps_the_same_password_and_fingerprints(before_bundle, outcome):
    after_bundle = outcome["after"].bundle
    for name in ("admin", "app", "worker"):
        # 평문 → #해시 는 같은 SHA-256 이다
        assert user_fingerprint(before_bundle.users[name]) == user_fingerprint(after_bundle.users[name])
    app_before = before_bundle.users["app"]
    app_after = after_bundle.users["app"]
    assert sha256_hex("app-password-1234") in app_after.passwords
    for cmd, keys in (("GET", ["app:1"]), ("SET", ["app:1"]), ("GET", ["other:1"]), ("FLUSHALL", [])):
        r1 = check_permission(app_before, DB, cmd, keys=keys)
        r2 = check_permission(app_after, DB, cmd, keys=keys)
        assert (r1.allowed, r1.reason) == (r2.allowed, r2.reason)


def test_no_fix_changes_other_config_values(before_bundle, outcome):
    allowed = set(CONF_FIXES) | {"unixsocketperm"}
    assert set(outcome["changed_keys"]) <= allowed
    assert "bind" not in outcome["changed_keys"] and "port" not in outcome["changed_keys"]


def test_plan_is_empty_after_fixing(outcome):
    after_bundle = load_bundle([outcome["out_dir"]])
    plan = plan_fixes(after_bundle)
    assert plan.count == 0


def test_write_fixed_refuses_existing_dir_and_clean_input(before_bundle, outcome, tmp_path):
    with pytest.raises(FileExistsError):
        write_fixed(before_bundle, outcome["out_dir"])
    clean = load_bundle([AFTER_DIR])
    with pytest.raises(ValueError, match="고칠 것이 없습니다"):
        write_fixed(clean, tmp_path / "never")


def test_write_fixed_refuses_broken_quote(tmp_path):
    bad = tmp_path / "redis.conf"
    bad.write_text('requirepass "abc\nport 6379\nbind 127.0.0.1\n', encoding="utf-8")
    bundle = load_bundle([bad])
    plan = plan_fixes(bundle)
    assert plan.refused and "따옴표" in plan.refused
    with pytest.raises(ValueError, match="따옴표"):
        write_fixed(bundle, tmp_path / "out")


def test_conf_fix_map_covers_rules():
    assert CONF_FIXES["protected-mode"] == ({"no"}, "yes")
    assert CONF_FIXES["enable-debug-command"][1] == "no"
    assert CONF_FIXES["unixsocketperm"] if "unixsocketperm" in CONF_FIXES else True


def test_fix_on_text_user_line_hashes_without_touching_other_tokens(tmp_path):
    conf = tmp_path / "redis.conf"
    conf.write_text("port 6379\nbind 127.0.0.1\nuser app on >" + "GoodPass-2027!xyz" + " ~app:* -@all +get\n", encoding="utf-8")
    bundle = load_bundle([conf])
    plan = plan_fixes(bundle)
    assert plan.count == 1 and plan.items[0].kind == "hash"
    line = plan.conf_text.splitlines()[2]
    assert line.startswith("user app on #") and line.endswith("~app:* -@all +get")
    assert "GoodPass-2027!xyz" not in plan.conf_text
