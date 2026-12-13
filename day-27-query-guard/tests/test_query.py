"""SQL 해석 — AST 가 무엇을 담는지."""

from __future__ import annotations

import pytest

from query_guard import query as Q


def test_simple_select():
    statement = Q.parse("SELECT id, name FROM customer")
    assert statement.kind == "select" and statement.verb == "SELECT"
    select = statement.select
    assert len(select.columns) == 2
    assert select.from_items[0].table == "customer"
    assert select.where is None


def test_select_alias_and_star():
    select = Q.parse("SELECT c.*, o.total AS amount FROM customer c").select
    assert isinstance(select.columns[0][0], Q.Star)
    assert select.columns[0][0].table == "c"
    assert select.columns[1][1] == "amount"
    assert select.from_items[0].alias == "c"


def test_where_and_or_precedence():
    select = Q.parse("SELECT 1 FROM t WHERE a = 1 OR b = 2 AND c = 3").select
    where = select.where
    assert isinstance(where, Q.Binary) and where.op == "OR"
    right = where.right
    assert isinstance(right, Q.Binary) and right.op == "AND"


def test_comparison_operators():
    for op in ("=", "==", "!=", "<>", "<", "<=", ">", ">="):
        select = Q.parse(f"SELECT 1 FROM t WHERE a {op} 5").select
        assert isinstance(select.where, Q.Binary) and select.where.op == op


def test_like_glob_escape():
    select = Q.parse("SELECT 1 FROM t WHERE name LIKE 'a%' ESCAPE '\\'").select
    assert isinstance(select.where, Q.Like) and select.where.op == "LIKE"
    assert select.where.escape is not None
    select = Q.parse("SELECT 1 FROM t WHERE name GLOB 'a*'").select
    assert select.where.op == "GLOB"


def test_in_list_and_subquery():
    select = Q.parse("SELECT 1 FROM t WHERE a IN (1, 2, 3)").select
    assert isinstance(select.where, Q.InList) and len(select.where.items) == 3
    select = Q.parse("SELECT 1 FROM t WHERE a NOT IN (SELECT b FROM u)").select
    assert isinstance(select.where, Q.InSelect) and select.where.negated


def test_between_and_is_null():
    select = Q.parse("SELECT 1 FROM t WHERE a BETWEEN 1 AND 9").select
    assert isinstance(select.where, Q.Between)
    select = Q.parse("SELECT 1 FROM t WHERE a IS NOT NULL").select
    assert isinstance(select.where, Q.IsNull) and select.where.negated


def test_join_and_using():
    select = Q.parse("SELECT 1 FROM a LEFT JOIN b ON b.id = a.id").select
    join = select.from_items[0].joins[0]
    assert join.join_type == "left" and join.table == "b"
    select = Q.parse("SELECT 1 FROM a JOIN b USING (id)").select
    assert select.from_items[0].joins[0].using == ["id"]


def test_multiple_joins():
    select = Q.parse("SELECT 1 FROM a JOIN b ON b.a=a.id JOIN c ON c.b=b.id").select
    item = select.from_items[0]
    assert [join.table for join in item.joins] == ["b", "c"]


def test_order_group_limit_offset():
    select = Q.parse("SELECT a FROM t GROUP BY a HAVING COUNT(*)>1 ORDER BY a DESC, b ASC LIMIT 10 OFFSET 20").select
    assert len(select.group_by) == 1 and select.having is not None
    assert [term.desc for term in select.order_by or []] == [True, False]
    assert isinstance(select.limit, Q.Literal) and select.limit.value == 10
    assert isinstance(select.offset, Q.Literal) and select.offset.value == 20


def test_limit_comma_form():
    select = Q.parse("SELECT a FROM t LIMIT 20, 10").select
    assert select.limit.value == 10 and select.offset.value == 20


def test_distinct_and_union():
    select = Q.parse("SELECT DISTINCT a FROM t UNION ALL SELECT a FROM u").select
    assert select.distinct
    assert select.compounds[0][0] == "UNION ALL"


def test_union_distinct():
    select = Q.parse("SELECT a FROM t UNION SELECT a FROM u").select
    assert select.compounds[0][0] == "UNION"


def test_cte():
    select = Q.parse("WITH recent AS (SELECT * FROM t WHERE id > 5) SELECT * FROM recent").select
    assert "recent" in select.ctes


def test_insert_values():
    statement = Q.parse("INSERT INTO t (a, b) VALUES (1, 'x'), (2, 'y')")
    assert statement.kind == "insert" and statement.tables == ["t"]
    assert len(statement.select.values) == 2


def test_insert_select():
    statement = Q.parse("INSERT INTO t SELECT * FROM u")
    assert statement.kind == "insert" and statement.select is not None


def test_update():
    statement = Q.parse("UPDATE t SET a = 1, b = a + 1 WHERE id = 3")
    assert statement.kind == "update" and len(statement.assignments) == 2
    assert statement.select.where is not None


def test_delete_without_where():
    statement = Q.parse("DELETE FROM t")
    assert statement.kind == "delete" and statement.select.where is None


def test_create_is_other():
    statement = Q.parse("CREATE INDEX ix ON t(a)")
    assert statement.kind == "other" and statement.verb == "CREATE"


def test_explain_prefix():
    statement = Q.parse("EXPLAIN QUERY PLAN SELECT * FROM t")
    assert statement.kind == "select" and statement.verb == "EXPLAIN SELECT"


def test_quoted_identifiers():
    select = Q.parse('SELECT "Weird Name" FROM "Order"').select
    column = select.columns[0][0]
    assert isinstance(column, Q.Column)
    assert select.from_items[0].table == "Order"


def test_bracket_identifier():
    select = Q.parse("SELECT [name] FROM [order]").select
    assert select.columns[0][0].name == "name"


def test_comments_are_skipped():
    select = Q.parse("-- 앞\nSELECT a /* 사이 */ FROM t -- 뒤\nWHERE a = 1").select
    assert select.from_items[0].table == "t"


def test_string_with_quotes():
    select = Q.parse("SELECT 1 FROM t WHERE a = 'it''s'").select
    assert select.where.right.value == "it's"


def test_parameters():
    select = Q.parse("SELECT 1 FROM t WHERE a = ? AND b = :name").select
    assert isinstance(select.where.left.right, Q.Param)


def test_numeric_literals():
    select = Q.parse("SELECT 1 FROM t WHERE a = 0x10 AND b = 1.5e3").select
    assert select.where.left.right.value == 16
    assert select.where.right.right.value == 1500.0


def test_unary_minus_literal():
    literal, value = Q.literal_value(Q.parse("SELECT 1 FROM t WHERE a = -5").select.where.right)
    assert literal and value == -5


def test_cast_and_collate():
    select = Q.parse("SELECT CAST(a AS TEXT) FROM t WHERE name = 'x' COLLATE NOCASE").select
    assert isinstance(select.columns[0][0], Q.Cast)
    assert isinstance(select.where.right, Q.Collate)


def test_case_expression():
    select = Q.parse("SELECT CASE WHEN a = 1 THEN 'one' ELSE 'other' END FROM t").select
    assert isinstance(select.columns[0][0], Q.Case)


def test_subquery_in_from():
    select = Q.parse("SELECT * FROM (SELECT id FROM t) x").select
    item = select.from_items[0]
    assert item.subquery is not None and item.alias == "x"


def test_exists():
    select = Q.parse("SELECT 1 FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.id = t.id)").select
    assert isinstance(select.where, Q.ExistsExpr)


def test_window_function_parses():
    select = Q.parse("SELECT ROW_NUMBER() OVER (PARTITION BY a ORDER BY b) FROM t").select
    assert isinstance(select.columns[0][0], Q.Func)
    assert select.columns[0][0].over


@pytest.mark.parametrize("sql", [
    "SELECT * FROM",
    "SELECT * FROM t WHERE",
    "SELECT * FROM t WHERE a = 'unclosed",
    "SELECT FROM t",
])
def test_parse_errors(sql):
    with pytest.raises(Q.ParseError):
        Q.parse(sql)


def test_parse_error_position():
    with pytest.raises(Q.ParseError) as info:
        Q.parse("SELECT * FROM t WHERE a = ")
    assert info.value.pos > 0


def test_walk_collects_columns():
    statement = Q.parse("SELECT a, f(b) FROM t WHERE c IN (1, 2) AND d LIKE 'x%'")
    names = [node.name for node in Q.walk(statement.select.where) if isinstance(node, Q.Column)]
    assert names == ["c", "d"]


def test_walk_select_includes_order_and_group():
    statement = Q.parse("SELECT a FROM t GROUP BY g ORDER BY o")
    names = {node.name for node in Q.walk_select(statement.select) if isinstance(node, Q.Column)}
    assert {"a", "g", "o"} <= names


def test_conjoin_flattens_and():
    statement = Q.parse("SELECT 1 FROM t WHERE a=1 AND b=2 AND c=3")
    assert len(Q.conjoin(statement.select.where)) == 3


def test_disjoin_flattens_or():
    statement = Q.parse("SELECT 1 FROM t WHERE a=1 OR b=2 OR c=3")
    assert len(Q.disjoin(statement.select.where)) == 3


def test_expr_text():
    statement = Q.parse("SELECT 1 FROM t WHERE a = 'x' AND b IN (1, 2)")
    parts = Q.conjoin(statement.select.where)
    assert Q.expr_text(parts[0]) == "a = 'x'"
    assert "IN (1, 2)" in Q.expr_text(parts[1])


def test_bare_column_with_collate():
    statement = Q.parse("SELECT 1 FROM t WHERE a COLLATE NOCASE = 'x'")
    column = Q.bare_column(statement.select.where.left)
    assert column is not None and column.name == "a"
    assert isinstance(statement.select.where.left, Q.Collate)


def test_parse_script():
    statements = Q.parse_script("SELECT 1 FROM t; SELECT 2 FROM u;")
    assert len(statements) == 2
    assert statements[0].select.from_items[0].table == "t"


def test_token_positions_are_monotonic():
    tokens = Q.tokenize("SELECT a FROM t")
    positions = [token.pos for token in tokens]
    assert positions == sorted(positions)
