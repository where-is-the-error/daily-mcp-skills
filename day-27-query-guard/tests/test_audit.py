"""감사 — 폴더·DB·인라인, 그리고 점수와 판정."""

from __future__ import annotations

import json
import sqlite3

import pytest

from query_guard import audit as auditmod, catalog as C, report
from conftest import AFTER, BEFORE


def test_before_score_and_verdict(before_audit):
    assert before_audit.verdict == "보류"
    assert before_audit.score < 100
    assert len(before_audit.queries) == 15
    assert before_audit.counts()["block"] > 0


def test_after_is_clean(after_audit):
    assert after_audit.verdict == "통과"
    assert after_audit.score == 100
    assert after_audit.counts()["block"] == 0
    assert after_audit.counts()["warn"] == 0


def test_after_uses_indexes_file(after_audit):
    assert "ix_orders_ordered_at" in after_audit.indexes_sql
    assert any(index.name == "ix_orders_ordered_at"
               for index in after_audit.catalog.require("orders").indexes)


def test_workspace_summary(before_audit):
    summary = before_audit.catalog.summary()
    assert summary["tables"] == 4
    assert before_audit.source.endswith("before")


def test_audit_as_dict_is_json(before_audit):
    payload = json.dumps(before_audit.as_dict(), ensure_ascii=False)
    parsed = json.loads(payload)
    assert parsed["verdict"] == "보류"
    assert len(parsed["queries"]) == 15
    assert parsed["queries"][0]["plan"]["accesses"]


def test_audit_query_parse_error(shop):
    conn, catalog = shop
    result = auditmod.audit_query("bad", "SELECT * FROM", conn, catalog)
    assert result.error
    assert any(finding["rule"] == "stmt-parse-error" for finding in result.findings)
    assert result.verdict == "주의"


def test_audit_query_plan_error(shop):
    conn, catalog = shop
    result = auditmod.audit_query("bad", "SELECT * FROM nope", conn, catalog)
    assert any(finding["rule"] == "stmt-plan-error" for finding in result.findings)
    assert result.verdict == "보류"


def test_audit_database_file(tmp_path):
    path = tmp_path / "shop.db"
    conn = sqlite3.connect(path)
    conn.executescript((BEFORE / "schema.sql").read_text(encoding="utf-8"))
    conn.executemany("INSERT INTO customer(name,email,city,zip,created_at) VALUES(?,?,?,?,?)",
                     [(f"n{i}", f"u{i}@x.com", "Seoul", "00501", "2026-01-01") for i in range(50)])
    conn.commit()
    conn.close()
    audit = auditmod.audit_database(path, "SELECT * FROM customer WHERE city = 'Seoul'")
    assert audit.catalog.require("customer").rows == 50
    assert audit.verdict in ("보류", "주의", "통과")
    assert audit.catalog.path.endswith("shop.db")


def test_audit_script_inline(shop):
    conn, catalog = shop
    audit = auditmod.audit_script("SELECT 1 FROM orders WHERE id = 1; SELECT 2 FROM orders",
                                  conn, catalog)
    assert len(audit.queries) == 2
    assert audit.queries[0].name == "q01"


def test_idx_no_stats_only_first_query(before_audit):
    first = before_audit.queries[0]
    others = before_audit.queries[1:]
    assert any(finding["rule"] == "idx-no-stats" for finding in first.findings)
    assert not any(finding["rule"] == "idx-no-stats"
                   for query in others for finding in query.findings)


def test_worst_queries_ordering(before_audit):
    worst = before_audit.worst(3)
    assert len(worst) == 3
    assert worst[0].verdict == "보류"


def test_by_rule_groups(before_audit):
    grouped = before_audit.by_rule()
    assert "pred-leading-wildcard" in grouped
    assert grouped["pred-leading-wildcard"][0]["query"]


def test_missing_workspace(tmp_path):
    with pytest.raises(FileNotFoundError):
        auditmod.audit_workspace(tmp_path)


def test_read_text_roundtrip(tmp_path):
    path = tmp_path / "x.sql"
    path.write_text("SELECT 1", encoding="utf-8")
    assert auditmod.read_text(path) == "SELECT 1"


def test_counts_and_score_average(shop):
    conn, catalog = shop
    audit = auditmod.audit_script("SELECT 1 FROM orders WHERE id = 1", conn, catalog)
    assert audit.score == audit.queries[0].score
    assert audit.counts() == audit.queries[0].counts()


def test_query_result_as_dict(shop):
    conn, catalog = shop
    result = auditmod.audit_query("q", "SELECT * FROM orders WHERE total > 1", conn, catalog)
    payload = result.as_dict()
    assert payload["name"] == "q" and "findings" in payload
    assert isinstance(payload["candidates"], list)


def test_compare_queries_in_report(shop):
    conn, catalog = shop
    before = auditmod.audit_query("b", "SELECT * FROM orders WHERE ordered_at LIKE '2026-01%'",
                                 conn, catalog)
    after = auditmod.audit_query("a", "SELECT * FROM orders WHERE ordered_at GLOB '2026-01*'",
                                conn, catalog)
    text = report.render_compare(before, after)
    assert "해결" in text and "계획 전" in text
