"""명령줄 — exit code 와 출력."""

from __future__ import annotations

import json
import sqlite3

import pytest

from query_guard import cli
from conftest import AFTER, BEFORE, ROOT


def run(capsys, *args):
    code = cli.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_check_before_exits_2(capsys):
    code, out, _err = run(capsys, "check", str(BEFORE))
    assert code == 2
    assert "판정 보류" in out


def test_check_after_exits_0(capsys):
    code, out, _err = run(capsys, "check", str(AFTER))
    assert code == 0
    assert "100/100" in out


def test_check_json(capsys):
    code, out, _err = run(capsys, "check", str(AFTER), "--json")
    payload = json.loads(out)
    assert payload["score"] == 100 and payload["verdict"] == "통과"
    assert code == 0


def test_check_with_queries_list(capsys):
    _code, out, _err = run(capsys, "check", str(BEFORE), "--queries")
    assert "latest-orders" in out


def test_check_fail_on_warn(capsys):
    code, _out, _err = run(capsys, "check", str(BEFORE), "--fail-on", "warn")
    assert code in (1, 2)


def test_check_fail_on_never(capsys):
    code, _out, _err = run(capsys, "check", str(BEFORE), "--fail-on", "never")
    assert code == 0


def test_queries_command(capsys):
    code, out, _err = run(capsys, "queries", str(BEFORE))
    assert code == 0 and "latest-orders" in out


def test_query_command(capsys):
    code, out, _err = run(capsys, "query", str(BEFORE), "top-price")
    assert code == 0 and "[top-price]" in out


def test_query_command_missing(capsys):
    code, _out, err = run(capsys, "query", str(BEFORE), "nope")
    assert code == 1 and "찾지 못" in err


def test_rules_command(capsys):
    code, out, _err = run(capsys, "rules")
    assert code == 0 and "규칙 합계" in out


def test_explain_command(capsys):
    code, out, _err = run(capsys, "explain", "join-left-filter")
    assert code == 0 and "LEFT JOIN" in out


def test_tables_command(capsys):
    code, out, _err = run(capsys, "tables", str(BEFORE))
    assert code == 0 and "order_item" in out


def test_table_command(capsys):
    code, out, _err = run(capsys, "table", str(BEFORE), "orders")
    assert code == 0 and "ix_orders_status" in out


def test_table_command_missing(capsys):
    code, _out, err = run(capsys, "table", str(BEFORE), "nope")
    assert code == 1 and "찾지 못" in err


def test_plan_command(capsys):
    code, out, _err = run(capsys, "plan", "--db", str(BEFORE / "schema.sql"), "--query", "SELECT 1")
    assert code == 3        # schema.sql 은 DB 파일이 아니다


def test_plan_with_db(capsys, tmp_path):
    path = tmp_path / "x.db"
    conn = sqlite3.connect(path)
    conn.executescript((BEFORE / "schema.sql").read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    code, out, _err = run(capsys, "plan", "--db", str(path),
                          "--query", "SELECT * FROM orders WHERE customer_id = 1")
    assert code == 0 and "SEARCH" in out


def test_index_command(capsys):
    code, out, _err = run(capsys, "index", str(BEFORE), "--query", "latest-orders")
    assert code == 0 and "idx_orders_ordered_at" in out


def test_index_command_measure(capsys):
    code, out, _err = run(capsys, "index", str(BEFORE), "--query", "latest-orders",
                          "--measure", "--top", "1", "--repeats", "1")
    assert code == 0 and "측정" in out and "→" in out


def test_measure_command(capsys, tmp_path):
    path = tmp_path / "y.db"
    conn = sqlite3.connect(path)
    conn.executescript((BEFORE / "schema.sql").read_text(encoding="utf-8"))
    conn.executemany("INSERT INTO orders(customer_id,status,ordered_at,total) VALUES(1,'paid',?,1.0)",
                     [(f"2026-01-{i % 28 + 1:02d}",) for i in range(200)])
    conn.commit()
    conn.close()
    code, out, _err = run(capsys, "measure", str(path),
                          "--query", "SELECT * FROM orders WHERE ordered_at LIKE '2026-01-1%'",
                          "--ddl", "CREATE INDEX ix_t ON orders(ordered_at);", "--repeats", "1")
    assert code == 0 and "→" in out


def test_missing_file_exit_3(capsys):
    code, _out, err = run(capsys, "check", str(ROOT / "nope"))
    assert code == 3 and "오류" in err


def test_bad_sql_exit_3(capsys):
    code, _out, err = run(capsys, "plan", "--db", str(BEFORE / "nope.db"), "--query", "SELECT 1")
    assert code == 3
