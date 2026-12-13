"""공통 픽스처 — 예제 폴더와 작은 데이터베이스."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from query_guard import audit as auditmod, catalog as C, plan as P, predict as PR, query as Q

EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before"
AFTER = EXAMPLES / "after"

SHOP_SCHEMA = (BEFORE / "schema.sql").read_text(encoding="utf-8")


def make_shop(rows: int = 0) -> tuple[sqlite3.Connection, C.Catalog]:
    conn = sqlite3.connect(":memory:")
    conn.executescript(SHOP_SCHEMA)
    if rows:
        conn.executemany("INSERT INTO customer(name,email,city,zip,created_at) VALUES(?,?,?,?,?)",
                         [(f"name{i}", f"u{i}@example.com", f"city{i % 10}",
                           f"{i % 100000:05d}", "2026-01-01") for i in range(rows)])
        conn.executemany("INSERT INTO product(name,category,price) VALUES(?,?,?)",
                         [(f"p{i}", f"c{i % 5}", i * 1.5) for i in range(rows // 2)])
        conn.executemany(
            "INSERT INTO orders(customer_id,status,ordered_at,total) VALUES(?,?,?,?)",
            [(i % max(1, rows) + 1, ("paid", "shipped", "cancelled")[i % 3],
              f"2026-01-{i % 28 + 1:02d}", i * 2.0) for i in range(rows * 2)])
        conn.executemany(
            "INSERT INTO order_item(order_id,product_id,qty,unit_price) VALUES(?,?,?,?)",
            [(i % max(1, rows * 2) + 1, i % max(1, rows // 2) + 1, i % 7 + 1, 1.0)
             for i in range(rows * 4)])
        conn.commit()
    catalog = C.read_catalog(conn, path=":memory:")
    return conn, catalog


@pytest.fixture(scope="session")
def shop_schema() -> str:
    return SHOP_SCHEMA


@pytest.fixture()
def shop() -> tuple[sqlite3.Connection, C.Catalog]:
    conn, catalog = make_shop()
    yield conn, catalog
    conn.close()


@pytest.fixture(scope="session")
def shop_data() -> tuple[sqlite3.Connection, C.Catalog]:
    conn, catalog = make_shop(40)
    yield conn, catalog
    conn.close()


@pytest.fixture(scope="session")
def before_audit():
    return auditmod.audit_workspace(BEFORE)


@pytest.fixture(scope="session")
def after_audit():
    return auditmod.audit_workspace(AFTER)


def plan_of(conn: sqlite3.Connection, sql: str) -> P.Plan:
    return P.read_plan(conn, sql)


def predict_of(sql: str, catalog: C.Catalog) -> PR.Prediction:
    statement = Q.parse(sql)
    assert statement.select is not None
    return PR.predict(statement.select, catalog)


def rules_of(conn: sqlite3.Connection, catalog: C.Catalog, sql: str,
             name: str = "q") -> list[str]:
    result = auditmod.audit_query(name, sql, conn, catalog, {"first_query": False})
    return [finding["rule"] for finding in result.findings]


def findings_of(conn: sqlite3.Connection, catalog: C.Catalog, sql: str) -> list[dict]:
    return auditmod.audit_query("q", sql, conn, catalog, {"first_query": False}).findings
