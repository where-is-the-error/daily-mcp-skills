"""인덱스 후보와 측정 — 원본은 그대로, 사본에서만 만든다."""

from __future__ import annotations

import sqlite3

import pytest

from query_guard import advise, catalog as C, predict as PR, query as Q
from conftest import make_shop


@pytest.fixture(scope="module")
def shop():
    conn, catalog = make_shop(400)
    yield conn, catalog
    conn.close()


def candidates_for(sql: str, catalog: C.Catalog) -> list[advise.Candidate]:
    statement = Q.parse(sql)
    prediction = PR.predict(statement.select, catalog)
    return advise.build(catalog, prediction, statement.select)


def test_candidate_from_range(shop):
    _conn, catalog = shop
    items = candidates_for("SELECT * FROM orders WHERE ordered_at > '2026-01-01'", catalog)
    assert items and items[0].columns == ["ordered_at"]
    assert "CREATE INDEX" in items[0].ddl()
    assert items[0].table == "orders"


def test_candidate_equality_order(shop):
    _conn, catalog = shop
    items = candidates_for(
        "SELECT * FROM customer WHERE city = 'x' AND zip = '1'", catalog)
    assert items[0].columns == ["city", "zip"]


def test_candidate_skips_existing_prefix(shop):
    _conn, catalog = shop
    items = candidates_for("SELECT * FROM orders WHERE customer_id = 1", catalog)
    assert items == []


def test_candidate_for_sort(shop):
    _conn, catalog = shop
    items = candidates_for("SELECT * FROM orders ORDER BY total", catalog)
    assert any(candidate.columns == ["total"] for candidate in items)


def test_candidate_ddl_is_quoted():
    candidate = advise.Candidate(table="order", columns=["select", "a b"])
    assert '"idx_order_select_a_b"' in candidate.ddl()
    assert '"a b"' in candidate.ddl()


def test_measure_index_speed_and_rows(shop):
    conn, catalog = shop
    sql = "SELECT id, total FROM orders WHERE ordered_at > '2026-01-20'"
    measurement = advise.measure(conn, sql, "CREATE INDEX ix_tmp ON orders(ordered_at);", repeats=2)
    assert measurement.error is None
    assert measurement.before_ms is not None and measurement.after_ms is not None
    assert measurement.same_rows
    assert "SCAN" in measurement.plan_before
    assert "SEARCH" in measurement.plan_after


def test_measure_does_not_touch_original(shop):
    conn, catalog = shop
    before = len(C.read_catalog(conn).require("orders").indexes)
    advise.measure(conn, "SELECT * FROM orders WHERE total > 1",
                   "CREATE INDEX ix_tmp2 ON orders(total);", repeats=1)
    after = len(C.read_catalog(conn).require("orders").indexes)
    assert before == after


def test_measure_bad_ddl(shop):
    conn, _catalog = shop
    measurement = advise.measure(conn, "SELECT 1", "CREATE INDEX ON;", repeats=1)
    assert measurement.error


def test_measure_rows_differ_is_reported(shop):
    conn, _catalog = shop
    measurement = advise.Measurement(ddl="x", rows_before=3, rows_after=4)
    assert measurement.same_rows is False


def test_speedup_property():
    measurement = advise.Measurement(ddl="x", before_ms=100.0, after_ms=2.0)
    assert measurement.speedup == pytest.approx(50.0)
    assert advise.Measurement(ddl="x").speedup is None


def test_measure_many(shop):
    conn, _catalog = shop
    results = advise.measure_many(
        conn,
        [("a", "SELECT * FROM orders WHERE status='paid'"),
         ("b", "SELECT * FROM orders WHERE ordered_at > '2026-01-01'")],
        "CREATE INDEX ix_tmp3 ON orders(ordered_at, status);", repeats=1)
    assert len(results) == 2
    assert all(result.error is None for result in results)


def test_candidate_as_dict():
    candidate = advise.Candidate(table="t", columns=["a"], reason="이유")
    payload = candidate.as_dict()
    assert payload["columns"] == ["a"] and payload["reason"] == "이유"
    assert payload["ddl"].startswith("CREATE INDEX")


def test_no_candidate_when_seek(shop):
    _conn, catalog = shop
    assert candidates_for("SELECT * FROM orders WHERE id = 1", catalog) == []


def test_candidate_respects_rowid(shop):
    _conn, catalog = shop
    assert candidates_for("SELECT * FROM orders WHERE id BETWEEN 1 AND 5", catalog) == []
