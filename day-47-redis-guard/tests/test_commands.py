from __future__ import annotations

import pytest

from redis_guard.commands import (CATEGORIES, CommandDB, load_aliases, load_db, load_deprecated,
                                  reset_db, reset_tables)


def test_table_loads_redis_8_facts():
    db = load_db()
    assert len(db.commands) == 394
    assert len(db.params) == 203
    assert sum(1 for c in db.commands.values() if c.is_subcommand) == 129
    assert db.get("GET").categories == ("read", "string", "fast")
    assert db.get("SET").is_write and not db.get("SET").is_readonly
    assert db.get("GET").is_readonly and db.get("GET").needs_keys
    assert db.get("PING").needs_keys is False
    assert db.get("CONFIG|get").is_dangerous and db.get("CONFIG|get").is_admin
    assert db.is_container("config")
    assert sorted(db.subcommands("config")) == ["get", "help", "resetstat", "rewrite", "set"]


def test_categories_are_the_21_redis_lists():
    assert len(CATEGORIES) == 21
    db = load_db()
    for cat in CATEGORIES:
        assert db.in_category(cat), cat
    assert "config|get" in db.in_category("admin")
    assert "flushall" in db.in_category("dangerous")


def test_search_and_json_fields():
    db = load_db()
    rows = db.search("get", "", limit=50)
    assert any(c.name == "get" for c in rows)
    cats = db.search("", "@dangerous", limit=200)
    assert all(c.is_dangerous for c in cats) and len(cats) > 50
    assert db.search("zzzznosuch", limit=5) == []
    assert db.param("maxmemory") == "0"
    assert db.know_param("maxmemory") and not db.know_param("definitely-not-a-param")


@pytest.mark.parametrize("alias,canon", [
    ("slaveof", "replicaof"), ("slave-read-only", "replica-read-only"),
    ("slave-priority", "replica-priority"), ("hash-max-ziplist-entries", "hash-max-listpack-entries"),
])
def test_aliases_map_to_canonical(alias, canon):
    assert load_aliases()[alias] == canon


def test_aliases_keep_lua_time_limit_and_deprecated_list():
    assert "lua-time-limit" not in load_aliases()
    dep = load_deprecated()
    assert {"list-max-ziplist-entries", "list-max-ziplist-value", "io-threads-do-reads",
            "lua-replicate-commands"} <= dep


def test_db_can_be_empty_and_reset():
    reset_db()
    empty = CommandDB({}, {})
    assert empty.commands == {} and not empty.has("get")
    loaded = load_db(force=True)
    assert len(loaded.commands) == 394
    reset_tables()
    assert load_aliases()["slaveof"] == "replicaof"
