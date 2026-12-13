"""정적 예측 — 인덱스를 탈 것인가, 정렬이 공짜인가."""

from __future__ import annotations

import sqlite3

import pytest

from query_guard import catalog as C, plan as P, predict as PR, query as Q
from conftest import make_shop

SCHEMA = """
CREATE TABLE t (
  id INTEGER PRIMARY KEY,
  name TEXT,
  city TEXT,
  status TEXT,
  score INTEGER,
  created TEXT,
  amount REAL
);
CREATE INDEX ix_name ON t(name);
CREATE INDEX ix_name_nocase ON t(name COLLATE NOCASE);
CREATE INDEX ix_city_score ON t(city, score);
CREATE INDEX ix_created ON t(created);
CREATE INDEX ix_status ON t(status);
"""


@pytest.fixture()
def db():
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    catalog = C.read_catalog(conn, path=":memory:")
    yield conn, catalog
    conn.close()


def access(sql: str, catalog: C.Catalog) -> tuple[str, str | None]:
    prediction = PR.predict(Q.parse(sql).select, catalog)
    entry = next(iter(prediction.tables.values()))
    return entry.access, entry.index


@pytest.mark.parametrize("sql,expected", [
    ("SELECT * FROM t WHERE name = 'x'", ("index", "ix_name")),
    ("SELECT * FROM t WHERE id = 1", ("rowid", "rowid")),
    ("SELECT * FROM t WHERE id IN (1,2)", ("rowid", "rowid")),
    ("SELECT * FROM t WHERE city = 'c'", ("index", "ix_city_score")),
    ("SELECT * FROM t WHERE city='c' AND score=1", ("index", "ix_city_score")),
    ("SELECT * FROM t WHERE city='c' AND score>1 AND score<3", ("index", "ix_city_score")),
])
def test_seek_cases(db, sql, expected):
    _conn, catalog = db
    assert access(sql, catalog) == expected


@pytest.mark.parametrize("sql", [
    "SELECT * FROM t WHERE score = 1",
    "SELECT * FROM t WHERE upper(name) = 'X'",
    "SELECT * FROM t WHERE name || '' = 'x'",
    "SELECT * FROM t WHERE id + 0 = 1",
    "SELECT * FROM t WHERE name != 'x'",
    "SELECT * FROM t WHERE name IS NOT NULL",
    "SELECT * FROM t WHERE amount > 1",
])
def test_scan_cases(db, sql):
    _conn, catalog = db
    assert access(sql, catalog)[0] == "scan"


def test_like_needs_nocase_index(db):
    _conn, catalog = db
    # BINARY 인덱스(ix_name)가 아니라 NOCASE 인덱스(ix_name_nocase)를 고른다
    assert access("SELECT * FROM t WHERE name LIKE 'x%'", catalog) == ("index", "ix_name_nocase")


def test_is_null_uses_an_index(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE name IS NULL", catalog)[0] == "index"


def test_glob_uses_binary_index(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE name GLOB 'x*'", catalog) == ("index", "ix_name")


def test_like_leading_wildcard_is_scan(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE name LIKE '%x'", catalog)[0] == "scan"


def test_like_escape_is_scan(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE name LIKE 'x%' ESCAPE '\\'", catalog)[0] == "scan"


def test_leftmost_prefix_only(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE score = 1", catalog)[0] == "scan"


def test_or_all_indexed(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE status='a' OR name='b'", catalog)[0] == "index"


def test_or_with_unindexed_branch_is_scan(db):
    _conn, catalog = db
    assert access("SELECT * FROM t WHERE status='a' OR score=3", catalog)[0] == "scan"


def test_order_by_index_avoids_sort(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t ORDER BY created").select, catalog)
    entry = prediction.get("t")
    assert entry.access == "scan_index" and prediction.temp_sort is False


def test_order_by_unindexed_needs_sort(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t ORDER BY amount").select, catalog)
    assert prediction.temp_sort is True


def test_order_by_rowid_is_free(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t ORDER BY id").select, catalog)
    assert prediction.temp_sort is False


def test_order_by_range_column_is_ordered(db):
    _conn, catalog = db
    prediction = PR.predict(
        Q.parse("SELECT * FROM t WHERE created > '2024' ORDER BY created").select, catalog)
    assert prediction.temp_sort is False


def test_order_by_mixed_direction(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t WHERE city='c' ORDER BY score ASC, name DESC").select,
                            catalog)
    assert prediction.temp_sort is True


def test_group_by_indexed(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT status, COUNT(*) FROM t GROUP BY status").select, catalog)
    assert prediction.temp_group is False


def test_group_by_unindexed(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT amount, COUNT(*) FROM t GROUP BY amount").select, catalog)
    assert prediction.temp_group is True


def test_covering_detected(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT name FROM t WHERE name='x'").select, catalog)
    assert prediction.get("t").covering


def test_not_covering_with_star(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t WHERE name='x'").select, catalog)
    assert not prediction.get("t").covering


def test_join_prediction_both_sides(db):
    _conn, catalog = db
    prediction = PR.predict(
        Q.parse("SELECT t1.name, t2.score FROM t t1 JOIN t t2 ON t2.name = t1.name").select,
        catalog)
    assert prediction.get("t1").access in ("index", "rowid")
    assert prediction.get("t2").access == "index"


def test_join_without_predicate_is_scan(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t a, t b").select, catalog)
    assert all(entry.access == "scan" for entry in prediction.tables.values())


@pytest.mark.parametrize("sql,kind", [
    ("SELECT * FROM t WHERE name BETWEEN 'a' AND 'b'", "range"),
    ("SELECT * FROM t WHERE name IN ('a','b')", "in"),
    ("SELECT * FROM t WHERE name IS NULL", "isnull"),
    ("SELECT * FROM t WHERE name != 'a'", "not_eq"),
    ("SELECT * FROM t WHERE name LIKE 'a%'", "like"),
    ("SELECT * FROM t WHERE name GLOB 'a*'", "glob"),
])
def test_constraint_kinds(db, sql, kind):
    _conn, catalog = db
    prediction = PR.predict(Q.parse(sql).select, catalog)
    kinds = {constraint.kind for constraint in prediction.get("t").constraints}
    assert kind in kinds


def test_function_constraint_is_opaque(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM t WHERE date(created)='2024-01-01'").select,
                            catalog)
    constraint = prediction.get("t").constraints[0]
    assert constraint.kind == "opaque" and not constraint.sargable


@pytest.mark.parametrize("sql", [
    "SELECT * FROM t WHERE name='x'",
    "SELECT * FROM t WHERE id=1",
    "SELECT * FROM t WHERE score=1",
    "SELECT * FROM t ORDER BY created",
    "SELECT * FROM t WHERE name LIKE '%x'",
    "SELECT * FROM t WHERE status='a' OR name='b'",
])
def test_compare_agrees_with_plan(db, sql):
    conn, catalog = db
    prediction = PR.predict(Q.parse(sql).select, catalog)
    plan = P.read_plan(conn, sql)
    diffs = PR.compare(prediction, plan)
    assert all(diff["agree"] is not False for diff in diffs), diffs


def test_prediction_targets_include_joins(db):
    _conn, catalog = db
    prediction = PR.predict(
        Q.parse("SELECT * FROM t a JOIN t b ON b.id = a.id JOIN t c ON c.id = b.id").select,
        catalog)
    assert set(prediction.tables) == {"a", "b", "c"}


def test_unknown_table_marked(db):
    _conn, catalog = db
    prediction = PR.predict(Q.parse("SELECT * FROM nope").select, catalog)
    assert prediction.get("nope").access == "unknown"
