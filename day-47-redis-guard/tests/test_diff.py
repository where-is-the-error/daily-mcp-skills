from __future__ import annotations

from helpers import AFTER_DIR, BEFORE_DIR, STRONG
from redis_guard.audit import audit_paths, compare_audits
from redis_guard.bundle import load_bundle, load_bundle_text
from redis_guard.diff import diff_bundles


def test_diff_before_after_bundles():
    b = load_bundle([BEFORE_DIR])
    a = load_bundle([AFTER_DIR])
    diff = diff_bundles(b, a)
    changed = {c["key"]: (c["before"], c["after"]) for c in diff["config_changed"]}
    assert changed["protected-mode"] == ("no", "yes")
    assert changed["bind"] == ("0.0.0.0", "127.0.0.1")
    assert changed["appendfsync"] == ("no", "everysec")
    assert changed["port"] == ("6380", "6379")
    assert diff["users_added"] == []
    assert "admin" in diff["users_removed"] and "broken" in diff["users_removed"]
    assert len(diff["users_removed"]) == 20
    changed_users = {u["user"] for u in diff["users_changed"]}
    assert {"default", "app", "worker", "reader"} <= changed_users
    app = next(u for u in diff["users_changed"] if u["user"] == "app")
    assert any("명령 규칙 변경" in f for f in app["fields"])


def test_diff_identical_bundles_empty():
    diff = diff_bundles(load_bundle([AFTER_DIR]), load_bundle([AFTER_DIR]))
    assert diff["config_changed"] == [] and diff["users_changed"] == []
    assert diff["users_added"] == [] and diff["users_removed"] == []


def test_diff_users_added_removed_changed():
    b = load_bundle_text("port 6379\nbind 127.0.0.1\nuser a on nopass ~x:* +get\n")
    a = load_bundle_text("port 6379\nbind 127.0.0.1\nuser b on nopass ~x:* +get\n")
    diff = diff_bundles(b, a)
    assert diff["users_added"] == ["b"] and diff["users_removed"] == ["a"]
    b = load_bundle_text("port 6379\nbind 127.0.0.1\nuser a on nopass ~x:* +get\n")
    a = load_bundle_text("port 6379\nbind 127.0.0.1\nuser a on nopass ~y:* +set\n")
    diff = diff_bundles(b, a)
    fields = diff["users_changed"][0]["fields"]
    assert any("키 패턴" in f for f in fields) and any("명령 규칙" in f for f in fields)


def test_diff_audits_via_compare():
    before = audit_paths([BEFORE_DIR])
    after = audit_paths([AFTER_DIR])
    cmp = compare_audits(before, after)
    assert cmp["before"]["verdict"] == "hold" and cmp["after"]["verdict"] == "pass"
    assert cmp["counts_delta"]["block"] == -17
    assert cmp["counts_delta"]["warn"] == -72
    assert cmp["counts_delta"]["note"] == -23
