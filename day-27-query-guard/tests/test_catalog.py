"""카탈로그 — 스키마를 읽는 방법과 행 수."""

from __future__ import annotations

import sqlite3

import pytest

from query_guard import catalog as C

EXTRA = """
CREATE TABLE weird (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL COLLATE NOCASE,
  amount NUMERIC,
  note BLOB,
  real_value DOUBLE,
  flag BOOLEAN,
  total INTEGER GENERATED ALWAYS AS (amount * 2) VIRTUAL
);
CREATE UNIQUE INDEX ux_weird_code ON weird(code);
CREATE INDEX ix_weird_amount_desc ON weird(amount DESC);
CREATE INDEX ix_weird_partial ON weird(flag) WHERE flag = 1;
CREATE TABLE wr (k TEXT PRIMARY KEY, v INTEGER) WITHOUT ROWID;
CREATE VIEW v_weird AS SELECT id, code FROM weird;
"""


@pytest.fixture()
def conn_catalog():
    conn = sqlite3.connect(":memory:")
    conn.executescript(EXTRA)
    catalog = C.read_catalog(conn)
    yield conn, catalog
    conn.close()


def test_tables_and_views(conn_catalog):
    _conn, catalog = conn_catalog
    assert "weird" in catalog.tables and "wr" in catalog.tables
    assert "v_weird" in catalog.views
    assert catalog.table("V_WEIRD") is not None      # 대소문자 무시


def test_columns_and_types(conn_catalog):
    _conn, catalog = conn_catalog
    table = catalog.require("weird")
    names = [column.name for column in table.columns]
    assert names == ["id", "code", "amount", "note", "real_value", "flag", "total"]
    assert table.column("code").notnull
    assert table.column("total").generated


@pytest.mark.parametrize("name,affinity", [
    ("id", "INTEGER"), ("code", "TEXT"), ("amount", "NUMERIC"),
    ("note", "BLOB"), ("real_value", "REAL"), ("flag", "NUMERIC"),
])
def test_affinity(conn_catalog, name, affinity):
    _conn, catalog = conn_catalog
    assert catalog.require("weird").column(name).affinity == affinity


def test_rowid_alias(conn_catalog):
    _conn, catalog = conn_catalog
    assert catalog.require("weird").rowid_alias.name == "id"
    assert catalog.require("weird").has_rowid
    assert catalog.require("wr").rowid_alias is None
    assert not catalog.require("wr").has_rowid


def test_unique_and_partial_index(conn_catalog):
    _conn, catalog = conn_catalog
    table = catalog.require("weird")
    code_index = next(index for index in table.indexes if index.name == "ux_weird_code")
    assert code_index.unique and code_index.columns == ["code"]
    assert code_index.collations == ["NOCASE"]
    partial = next(index for index in table.indexes if index.name == "ix_weird_partial")
    assert partial.partial


def test_index_desc_order(conn_catalog):
    _conn, catalog = conn_catalog
    table = catalog.require("weird")
    index = next(index for index in table.indexes if index.name == "ix_weird_amount_desc")
    assert index.desc == [True]


def test_without_rowid_primary_key_index(conn_catalog):
    _conn, catalog = conn_catalog
    table = catalog.require("wr")
    assert table.indexes and table.indexes[0].origin == "pk"


def test_row_count_empty_is_exact(conn_catalog):
    _conn, catalog = conn_catalog
    assert catalog.require("weird").rows == 0
    assert catalog.require("weird").rows_exact


def test_row_count_with_data():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t(a)")
    conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(25)])
    catalog = C.read_catalog(conn)
    assert catalog.require("t").rows == 25 and catalog.require("t").rows_exact
    conn.close()


def test_stats_flag():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t(a)")
    conn.execute("CREATE INDEX ix ON t(a)")
    catalog = C.read_catalog(conn)
    assert catalog.has_stats is False
    conn.execute("ANALYZE")
    catalog = C.read_catalog(conn)
    assert catalog.has_stats is True
    conn.close()


def test_readonly_blocks_writes(tmp_path):
    path = tmp_path / "x.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t(a)")
    conn.commit()
    conn.close()
    ro = C.connect_readonly(path)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO t VALUES (1)")
    ro.close()


def test_missing_file(tmp_path):
    with pytest.raises(C.CatalogError):
        C.connect_readonly(tmp_path / "none.db")


def test_load_schema_assumes_rows(shop_schema):
    conn, catalog = C.load_schema(shop_schema)
    assert catalog.assume_rows == 10000
    assert catalog.require("orders").rows == 0
    conn.close()


def test_summary_shape(conn_catalog):
    _conn, catalog = conn_catalog
    summary = catalog.summary()
    assert summary["tables"] == 2
    assert summary["views"] == 1
    assert summary["indexes"] >= 4


def test_clone_to_memory_is_independent():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t(a)")
    conn.execute("INSERT INTO t VALUES (1)")
    clone = C.clone_to_memory(conn)
    clone.execute("CREATE INDEX ix ON t(a)")
    assert len(C.read_catalog(clone).require("t").indexes) == 1
    assert C.read_catalog(conn).require("t").indexes == []
    clone.close()
    conn.close()


@pytest.mark.parametrize("value,exact,expected", [
    (1234, True, "1,234"), (1234, False, "~1,234"), (None, True, "?"),
])
def test_format_rows(value, exact, expected):
    assert C.format_rows(value, exact) == expected


def test_table_lookup_missing(conn_catalog):
    _conn, catalog = conn_catalog
    with pytest.raises(C.CatalogError):
        catalog.require("nope")


def test_index_prefix(conn_catalog):
    _conn, catalog = conn_catalog
    index = catalog.require("weird").indexes[0]
    assert index.prefix(1) == index.columns[:1]


def test_view_columns(conn_catalog):
    _conn, catalog = conn_catalog
    view = catalog.views["v_weird"]
    assert [column.name for column in view.columns] == ["id", "code"]
    assert view.is_view
