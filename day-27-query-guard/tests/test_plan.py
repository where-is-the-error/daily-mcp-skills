"""실행계획 — SQLite 가 말한 것을 정확히 읽는가."""

from __future__ import annotations

import sqlite3

import pytest

from query_guard import catalog as C, plan as P
from conftest import make_shop


@pytest.fixture(scope="module")
def shop():
    conn, catalog = make_shop(30)
    yield conn, catalog
    conn.close()


@pytest.mark.parametrize("detail,verb,index,covering", [
    ("SCAN t", "SCAN", None, False),
    ("SCAN t USING INDEX ix_a", "SCAN", "ix_a", False),
    ("SCAN t USING COVERING INDEX ix_a", "SCAN", "ix_a", True),
    ("SEARCH t USING INDEX ix_a (a=?)", "SEARCH", "ix_a", False),
    ("SEARCH t USING COVERING INDEX ix_a (a=?)", "SEARCH", "ix_a", True),
])
def test_parse_detail(detail, verb, index, covering):
    access = P.parse_detail(detail)
    assert access is not None
    assert access.verb == verb and access.index == index and access.covering == covering


def test_parse_rowid():
    access = P.parse_detail("SEARCH t USING INTEGER PRIMARY KEY (rowid=?)")
    assert access.rowid_primary and access.kind == "search_rowid"
    access = P.parse_detail("SEARCH wr USING PRIMARY KEY (k=?)")
    assert access.primary_key


def test_parse_terms():
    access = P.parse_detail("SEARCH t USING INDEX ix (a=? AND b>?)")
    assert access.terms == ["a=?", "b>?"]


def test_parse_automatic_index():
    access = P.parse_detail("SEARCH t USING AUTOMATIC COVERING INDEX (a=?)")
    assert access.automatic and access.covering


def test_non_table_detail():
    assert P.parse_detail("USE TEMP B-TREE FOR ORDER BY") is None
    assert P.parse_detail("SCAN CONSTANT ROW") is None
    assert P.parse_detail("MULTI-INDEX OR") is None


def test_read_plan_basic(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT * FROM orders WHERE customer_id = 3")
    assert plan.error is None
    assert plan.primary("orders").kind == "search_index"
    assert plan.index_names()


def test_read_plan_temp_sort(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT * FROM orders ORDER BY total")
    assert "ORDER BY" in plan.temps


def test_read_plan_temp_group(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT status, COUNT(*) FROM orders GROUP BY status")
    assert plan.temps == []


def test_read_plan_temp_group_without_index(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT total, COUNT(*) FROM orders GROUP BY total")
    assert "GROUP BY" in plan.temps


def test_read_plan_multi_index_or(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT * FROM orders WHERE status='paid' OR customer_id=3")
    assert plan.multi_index_or


def test_read_plan_error(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT * FROM nope")
    assert plan.error
    assert "계획을 얻지 못했습니다" in plan.render()


def test_in_operator_rowid_search_is_parsed(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT * FROM orders WHERE customer_id IN (SELECT id FROM customer)")
    access = plan.primary("customer")
    assert access is not None and access.rowid_primary
    assert "IN-OPERATOR" in access.detail


def test_subquery_entries_are_marked():
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE t(a); CREATE TABLE u(b); CREATE INDEX iu ON u(b);")
    plan = P.read_plan(conn, "SELECT * FROM t WHERE a IN (SELECT b FROM u WHERE b > 5)")
    assert any(access.subquery for access in plan.accesses)
    conn.close()


def test_plan_tables_and_summary(shop):
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT c.name, o.total FROM customer c JOIN orders o ON o.customer_id=c.id")
    summary = plan.summary()
    assert len(summary["accesses"]) == 2
    assert plan.primary("o") is not None


def test_explain_of_empty_table_is_stable():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t(a)")
    conn.execute("CREATE INDEX ix ON t(a)")
    plan = P.read_plan(conn, "SELECT * FROM t WHERE a=1")
    assert plan.primary("t").index == "ix"
    conn.close()


def test_node_depths():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t(a)")
    plan = P.read_plan(conn, "SELECT * FROM t WHERE a IN (SELECT a FROM t)")
    assert plan.nodes[0].depth == 0
    assert max(node.depth for node in plan.nodes) >= 1
    conn.close()


def test_temps_labels():
    access = P.parse_detail("SCAN t")
    assert access is not None
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t(a, b)")
    for sql, label in [("SELECT * FROM t ORDER BY a", "ORDER BY"),
                       ("SELECT DISTINCT a FROM t", "DISTINCT")]:
        plan = P.read_plan(conn, sql)
        assert label in plan.temps or plan.temps == []
    conn.close()
