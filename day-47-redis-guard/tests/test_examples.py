from __future__ import annotations

from helpers import AFTER_ACL, AFTER_CONF, BEFORE_ACL, BEFORE_CONF, AFTER_DIR, BEFORE_DIR
from redis_guard.audit import audit_paths
from redis_guard.bundle import load_bundle
from redis_guard.conf import split_args


def test_before_example_is_hold_at_zero():
    r = audit_paths([BEFORE_DIR])
    assert r.score == 0 and r.verdict == "hold"
    assert r.counts == {"block": 17, "warn": 72, "note": 23, "hold": 0}
    assert len(r.findings) == 112
    hit = {f.rule for f in r.findings}
    for rule in ("file-aclfile-and-user", "file-wrong-arity", "file-unknown-directive",
                 "auth-open-remote", "acl-file-comment-line", "acl-file-duplicate-user",
                 "acl-pattern-after-allkeys", "acl-command-unknown", "acl-category-unknown",
                 "acl-user-token-unknown", "acl-selector-unbalanced", "acl-hash-invalid",
                 "acl-file-not-user-line", "acl-file-syntax", "acl-user-empty-name"):
        assert rule in hit, rule
    assert r.stats["directives"] == 48 and r.stats["users"] == 24
    assert r.stats["include_unresolved"] == 1


def test_after_example_is_clean_pass():
    r = audit_paths([AFTER_DIR])
    assert r.score == 100 and r.verdict == "pass" and r.findings == []
    assert r.stats["directives"] == 43 and r.stats["users"] == 4
    assert r.stats["users_enabled"] == 3 and r.stats["users_nopass"] == 0
    assert r.stats["users_with_selectors"] == 0


def test_after_example_users_are_scoped_and_hashed():
    b = load_bundle([AFTER_DIR])
    users = b.users
    assert set(users) == {"default", "app", "reader", "worker"}
    assert not users["default"].enabled
    for name in ("app", "reader", "worker"):
        u = users[name]
        assert u.enabled and not u.nopass and len(u.passwords) == 1
        assert not u.allkeys and not u.allchannels and not u.grants_all_commands()
        assert all(len(p) == 64 for p in u.passwords)
    # 파일에 평문 비밀번호가 없다
    acl_text = open(AFTER_ACL, encoding="utf-8").read()
    for line in acl_text.splitlines():
        for tok in split_args(line)[2:]:
            assert not tok.startswith(">"), tok


def test_after_conf_has_no_inline_comments_or_unknown_directives():
    conf_text = open(AFTER_CONF, encoding="utf-8").read()
    assert " #" not in "\n".join(l for l in conf_text.splitlines() if l.strip() and not l.strip().startswith("#"))
    r = audit_paths([AFTER_DIR])
    assert not r.by_rule("file-unknown-directive") and not r.by_rule("file-inline-comment")


def test_examples_are_distinct_and_same_intent():
    before = load_bundle([BEFORE_DIR])
    after = load_bundle([AFTER_DIR])
    assert "admin" in before.users and "admin" not in after.users   # after 는 최소 사용자만
    assert "app" in before.users and "app" in after.users
