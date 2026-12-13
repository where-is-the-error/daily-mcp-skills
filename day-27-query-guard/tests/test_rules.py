"""규칙 — 각 규칙이 실제 계획·스키마에서 걸리는지."""

from __future__ import annotations

import sqlite3

import pytest

from query_guard import audit as auditmod, catalog as C, rules
from query_guard.audit import split_queries

SCHEMA = """
CREATE TABLE a (
  id INTEGER PRIMARY KEY,
  name TEXT,
  city TEXT,
  status TEXT,
  total REAL,
  created TEXT,
  flag INTEGER
);
CREATE INDEX ix_a_name ON a(name);
CREATE INDEX ix_a_status ON a(status);
CREATE INDEX ix_a_city_total ON a(city, total);
CREATE INDEX ix_a_flag ON a(flag);
CREATE TABLE b (id INTEGER PRIMARY KEY, a_id INTEGER, label TEXT, price REAL);
CREATE INDEX ix_b_a ON b(a_id);
CREATE TABLE c (id INTEGER PRIMARY KEY, k TEXT, v INTEGER) WITHOUT ROWID;
CREATE TABLE d (id INTEGER PRIMARY KEY, x INTEGER, y INTEGER);
CREATE INDEX ix_d_x ON d(x);
CREATE INDEX ix_d_xy ON d(x, y);
CREATE INDEX ix_d_x2 ON d(x);
CREATE INDEX ix_d_partial ON d(y) WHERE y > 0;
CREATE INDEX ix_d_expr ON d(lower(k_placeholder)) WHERE 0;
"""


@pytest.fixture(scope="module")
def db():
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA.replace(
        "CREATE INDEX ix_d_expr ON d(lower(k_placeholder)) WHERE 0;", ""))
    catalog = C.read_catalog(conn, path=":memory:")
    catalog.assume_rows = 10000
    yield conn, catalog
    conn.close()


def rules_for(conn, catalog, sql: str) -> set[str]:
    result = auditmod.audit_query("t", sql, conn, catalog, {"first_query": True})
    return {finding["rule"] for finding in result.findings}


@pytest.mark.parametrize("sql,rule_id", [
    # 접근
    ("SELECT * FROM a WHERE total > 1", "access-full-scan"),
    ("SELECT * FROM a WHERE total > 1", "access-missing-index"),
    ("SELECT * FROM a WHERE total = 1", "access-leftmost-prefix"),
    ("SELECT * FROM a WHERE city >= 'c' AND total = 1", "access-range-before-equality"),
    ("SELECT * FROM b WHERE label = 'x'", "access-full-scan"),
    ("SELECT * FROM a, b", "access-join-no-predicate"),
    ("SELECT status FROM a WHERE status = 'x'", "access-covering-index"),
    ("SELECT COUNT(*) FROM a", "access-count-full-scan"),
    ("SELECT * FROM a WHERE status='x' OR name='y'", "access-multi-index-or"),
    ("SELECT * FROM d WHERE id = 1", "access-rowid-seek"),
    ("SELECT * FROM a", "access-unfiltered-table"),
    # 조건
    ("SELECT * FROM a WHERE strftime('%Y', created) = '2026'", "pred-function-on-column"),
    ("SELECT * FROM a WHERE CAST(id AS TEXT) = '1'", "pred-cast-column"),
    ("SELECT * FROM a WHERE id + 0 = 1", "pred-arithmetic-on-column"),
    ("SELECT * FROM a WHERE name LIKE '%x'", "pred-leading-wildcard"),
    ("SELECT * FROM a WHERE name LIKE 'x%'", "pred-like-case-insensitive"),
    ("SELECT * FROM a WHERE name LIKE 'x%' ESCAPE '\\'", "pred-like-escape"),
    ("SELECT * FROM a WHERE name COLLATE NOCASE = 'x'", "pred-collate-mismatch"),
    ("SELECT * FROM a WHERE status != 'x'", "pred-not-equal"),
    ("SELECT * FROM a WHERE status NOT IN ('x')", "pred-not-in"),
    ("SELECT * FROM a WHERE status IS NOT NULL", "pred-is-not-null"),
    ("SELECT * FROM a WHERE status = 'x' OR total = 1", "pred-or-unindexed-branch"),
    ("SELECT * FROM a WHERE city = 123", "pred-string-number"),
    ("SELECT * FROM a WHERE 1 = 1", "pred-tautology"),
    ("SELECT * FROM a WHERE name REGEXP 'x'", "pred-regexp"),
    ("SELECT * FROM a WHERE created > '2026-1-1'", "pred-date-format"),
    ("SELECT * FROM a WHERE name IN (SELECT name FROM a)", "pred-subquery-in"),
    ("SELECT * FROM a WHERE EXISTS (SELECT 1 FROM b WHERE b.a_id = a.id)", "pred-exists"),
    ("SELECT * FROM a WHERE total BETWEEN 1 AND 2", "pred-between"),
    ("SELECT * FROM a WHERE created IS NULL", "pred-is-null-index"),
    ("SELECT * FROM a WHERE name = NULL", "pred-null-equality"),
    # 정렬
    ("SELECT * FROM a ORDER BY total", "sort-temp-btree"),
    ("SELECT * FROM a ORDER BY lower(name)", "sort-expression"),
    ("SELECT * FROM a LIMIT 5", "sort-limit-without-order"),
    ("SELECT * FROM a ORDER BY RANDOM()", "sort-random"),
    ("SELECT * FROM a ORDER BY id LIMIT 5 OFFSET 5000", "sort-deep-offset"),
    ("SELECT * FROM a ORDER BY city", "sort-null-first"),
    ("SELECT total, COUNT(*) FROM a GROUP BY total", "sort-temp-group"),
    ("SELECT DISTINCT total FROM a", "sort-temp-distinct"),
    ("SELECT * FROM a ORDER BY total", "sort-no-limit"),
    ("SELECT * FROM a WHERE city='c' ORDER BY total ASC, name DESC", "sort-temp-btree"),
    # 조인
    ("SELECT * FROM a, b WHERE a.id = b.a_id", "join-comma"),
    ("SELECT * FROM a LEFT JOIN b ON b.a_id = a.id WHERE b.label = 'x'", "join-left-filter"),
    ("SELECT * FROM a JOIN b ON a.id < b.a_id", "join-inequality"),
    ("SELECT * FROM a JOIN b ON lower(a.name) = lower(b.label)", "join-function-key"),
    ("SELECT * FROM a JOIN c USING (k)", "join-using-no-index"),
    ("SELECT * FROM a WHERE EXISTS (SELECT 1 FROM b WHERE b.a_id = a.id)", "join-correlated-subquery"),
    ("SELECT * FROM a JOIN b ON b.a_id=a.id JOIN c ON 1=1 JOIN d ON 1=1 JOIN a a2 ON 1=1",
     "join-many-tables"),
    ("SELECT * FROM a JOIN b ON b.a_id = a.id", "join-outer-table"),
    # 타입
    ("SELECT * FROM b WHERE price = 1.5", "type-real-equality"),
    ("SELECT * FROM a WHERE city = '005'", "type-leading-zero"),
    ("SELECT * FROM a WHERE created > '2026-01-01'", "type-date-text"),
    ("SELECT * FROM a WHERE flag = 1", "type-boolean-index"),
    # 인덱스
    ("SELECT * FROM d WHERE x = 1", "idx-duplicate"),
    ("SELECT * FROM d WHERE x = 1", "idx-redundant-prefix"),
    ("SELECT * FROM a WHERE name = 'x'", "idx-no-stats"),
    ("SELECT * FROM d WHERE y = 1", "idx-partial"),
    # 문장
    ("SELECT * FROM a WHERE name = 'x'", "stmt-select-star"),
    ("INSERT INTO a(name) VALUES ('x')", "stmt-mutation"),
    ("DELETE FROM a", "stmt-no-where"),
    ("UPDATE a SET name = 'x'", "stmt-no-where"),
    ("SELECT name FROM a UNION SELECT name FROM a", "stmt-union"),
    ("CREATE INDEX ix_new ON a(name)", "stmt-ddl"),
    ("PRAGMA case_sensitive_like = ON", "stmt-pragma"),
    ("SELECT * FROM a", "stmt-unbounded"),
    ("SELECT * FROM a WHERE", "stmt-parse-error"),
    ("WITH x AS (SELECT 1) SELECT * FROM x", "stmt-cte"),
    ("SELECT * FROM a WHERE total > RANDOM()", "stmt-nondeterministic"),
    ("SELECT * FROM missing_table", "stmt-plan-error"),
])
def test_rule_fires(db, sql, rule_id):
    conn, catalog = db
    assert rule_id in rules_for(conn, catalog, sql)


@pytest.mark.parametrize("sql,rule_id", [
    ("SELECT name FROM a WHERE name = 'x'", "stmt-select-star"),
    ("SELECT * FROM a WHERE name = 'x' LIMIT 1", "stmt-unbounded"),
    ("SELECT * FROM a WHERE status = 'x' AND name = 'y'", "pred-or-unindexed-branch"),
    ("SELECT * FROM a WHERE name GLOB 'x*'", "pred-like-case-insensitive"),
    ("SELECT * FROM a WHERE name LIKE 'x%' COLLATE NOCASE", "pred-leading-wildcard"),
    ("SELECT * FROM a ORDER BY id", "sort-temp-btree"),
    ("SELECT * FROM a WHERE id = 1", "access-full-scan"),
])
def test_rule_does_not_fire(db, sql, rule_id):
    conn, catalog = db
    assert rule_id not in rules_for(conn, catalog, sql)


def test_rule_catalog_shape():
    assert len(rules.RULES) >= 70
    ids = list(rules.RULES)
    assert len(ids) == len(set(ids))
    assert {rule.area for rule in rules.RULES.values()} <= set(rules.AREAS)
    assert all(rule.title and rule.why and rule.fix and rule.ok_when
               for rule in rules.RULES.values())


def test_every_area_has_rules():
    for area in rules.AREAS:
        assert any(rule.area == area for rule in rules.RULES.values()), area


def test_score_only_counts_block_andwarn():
    findings = [{"severity": "info"}, {"severity": "warn"}]
    assert rules.score(findings) == 97
    assert rules.score([{"severity": "block"}]) == 90
    assert rules.score([{"severity": "block"}] * 20) == 0


def test_verdict_levels():
    assert rules.verdict([]) == "통과"
    assert rules.verdict([{"severity": "info"}]) == "통과"
    assert rules.verdict([{"severity": "warn"}]) == "주의"
    assert rules.verdict([{"severity": "block"}, {"severity": "warn"}]) == "보류"


def test_findings_are_deduped(db):
    conn, catalog = db
    result = auditmod.audit_query("t", "SELECT * FROM a WHERE total > 1", conn, catalog,
                                  {"first_query": False})
    keys = [(finding["rule"], finding["table"], finding["message"]) for finding in result.findings]
    assert len(keys) == len(set(keys))


def test_findings_sorted_by_severity(db):
    conn, catalog = db
    result = auditmod.audit_query("t", "SELECT * FROM a WHERE name LIKE '%x'", conn, catalog,
                                  {"first_query": False})
    order = {"block": 0, "warn": 1, "info": 2}
    values = [order[finding["severity"]] for finding in result.findings]
    assert values == sorted(values)


def test_split_queries_names():
    queries = split_queries("-- name: first\nSELECT 1;\nSELECT 2 FROM a;\n-- name: third\nSELECT 3")
    assert [name for name, _sql in queries] == ["first", "q02", "third"]


def test_split_queries_ignores_comments_only():
    assert split_queries("-- just a comment\n") == []


def test_split_queries_semicolon_in_string():
    queries = split_queries("SELECT ';' FROM a; SELECT 2 FROM b")
    assert len(queries) == 2
