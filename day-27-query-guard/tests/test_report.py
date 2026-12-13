"""출력 — 읽는 사람이 필요한 것이 다 있는가."""

from __future__ import annotations

import pytest

from query_guard import advise, audit as auditmod, report, rules
from conftest import BEFORE


def test_summary_has_score_and_counts(before_audit):
    text = report.render_summary(before_audit, limit=40)
    assert "점수" in text and "판정 보류" in text
    assert "쿼리 15개" in text
    assert "■" in text


def test_summary_clean_after(after_audit):
    text = report.render_summary(after_audit)
    assert "판정 통과" in text
    assert "막음·주의에 걸린 것이 없습니다" in text


def test_queries_lines(before_audit):
    text = report.render_queries(before_audit)
    lines = text.splitlines()
    assert len(lines) == 15
    assert any(line.startswith("■ latest-orders") for line in lines)


def test_query_detail_sections(before_audit):
    text = report.render_query(before_audit.queries[0])
    for section in ("걸린 것", "계획(실측)", "예측 대 실측", "인덱스 후보"):
        assert section in text


def test_plan_rendering(before_audit):
    query = before_audit.queries[0]
    text = report.render_plan(query.plan, query.prediction, query.diffs)
    assert "SCAN orders" in text
    assert "예측 대 실측" in text


def test_plan_error_rendering(shop):
    from query_guard import plan as P
    conn, _catalog = shop
    plan = P.read_plan(conn, "SELECT * FROM nope")
    assert "오류" in report.render_plan(plan)


def test_candidates_rendering(before_audit):
    query = next(q for q in before_audit.queries if q.candidates)
    text = report.render_candidates(query.candidates)
    assert "CREATE INDEX" in text and "이유" in text


def test_measurement_rendering():
    measurement = advise.Measurement(ddl="CREATE INDEX ix ON t(a);", before_ms=120.0,
                                     after_ms=0.8, rows_before=10, rows_after=10, repeats=3,
                                     plan_before="SCAN t", plan_after="SEARCH t USING INDEX ix")
    text = report.render_measurement(measurement)
    assert "120ms" in text and "0.80ms" in text
    assert "같음" in text


def test_measurement_error_rendering():
    assert "측정 실패" in report.render_measurement(advise.Measurement(ddl="x", error="boom"))


def test_table_rendering(before_audit):
    table = before_audit.catalog.require("orders")
    text = report.render_table(table)
    assert "orders" in text and "[PK]" in text
    assert "ix_orders_customer" in text


def test_tables_rendering(before_audit):
    text = report.render_tables(before_audit.catalog)
    assert "테이블 4" in text and "통계 없음" in text


def test_rule_rendering():
    text = report.render_rule("pred-like-case-insensitive")
    assert "왜:" in text and "고치기" in text and "괜찮을 때" in text


def test_unknown_rule_rendering():
    assert "찾지 못했습니다" in report.render_rule("no-such-rule")


def test_rules_rendering():
    text = report.render_rules()
    assert f"규칙 합계 {len(rules.RULES)}종" in text
    assert "[접근]" in text and "[문장]" in text


def test_rules_by_area():
    text = report.render_rules("조건")
    assert "[조건]" in text and "[접근]" not in text


def test_overview_lists_limits(before_audit):
    text = report.render_overview(before_audit)
    assert "모르는 것" in text and "다른 DB" in text


def test_workload_rendering(before_audit):
    text = report.render_workload(before_audit)
    assert "워크로드 15쿼리" in text
    assert "access-full-scan" in text


def test_workload_clean_shows_infos(after_audit):
    text = report.render_workload(after_audit)
    assert "판정 통과" in text and "stmt-unbounded" in text


def test_clean_sql_strips_comments():
    assert report.clean_sql("-- 이름\nSELECT 1") == "SELECT 1"


@pytest.mark.parametrize("value,expected", [
    (None, "?"), (1200.0, "1,200ms"), (12.34, "12.3ms"), (0.4321, "0.43ms"),
])
def test_ms_format(value, expected):
    assert report._ms(value) == expected
