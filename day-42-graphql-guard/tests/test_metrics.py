"""Metrics — depth, static cost, aliases, list limits and nesting."""

from __future__ import annotations

from graphql_guard.metrics import analyze_operation
from graphql_guard.parser import parse_document
from graphql_guard.policy import Policy
from graphql_guard.schema import build_schema

from helpers import CLEAN_QUERY_SDL

SCHEMA = build_schema([("schema.graphql", parse_document(CLEAN_QUERY_SDL))])


def measure(query: str, policy: Policy | None = None):
    doc = parse_document(query, "op.graphql")
    frags = {f.name: f for f in doc.fragments()}
    return analyze_operation(doc.operations()[0], frags, SCHEMA, policy or Policy(), "op.graphql")


def rules(m) -> list[str]:
    return [f.rule for f in m.findings]


def test_simple_query_depth_and_cost():
    m = measure("query Q { me { id name } }")
    assert (m.depth, m.complexity, m.aliases, m.root_fields, m.fields) == (2, 3, 0, 1, 3)
    assert m.findings == []


def test_connection_pagination_multiplier_and_edges_not_doubled():
    m = measure("query Q { me { posts(first: 10) { edges { node { id } } } } }")
    # id=1, node=1+1=2, edges=1+2=3 (connection child list multiplies by 1), posts=10*(1+3)=40, me=1+40=41
    assert m.complexity == 41
    assert m.depth == 5 and m.max_list_value == 10 and m.list_nesting == 1
    assert m.findings == []


def test_missing_slicing_uses_default_and_warns():
    m = measure("query Q { me { posts { edges { node { id } } } } }")
    assert m.complexity == 41  # default_list_size 10
    assert rules(m) == ["cost-list-no-slicing-in-query"]


def test_slicing_variable_with_and_without_default():
    with_default = measure("query Q($n: Int = 7) { users(first: $n) { id } }")
    assert with_default.complexity == 14 and with_default.max_list_value == 7
    assert with_default.findings == []
    without = measure("query Q($n: Int) { users(first: $n) { id } }")
    assert without.complexity == 20  # default_list_size 10 * (1 + id 1)
    assert rules(without) == ["cost-slicing-variable"]


def test_list_limit_exceeded_and_invalid():
    policy = Policy(max_list_limit=5)
    over = measure("query Q { users(first: 50) { id } }", policy)
    assert rules(over) == ["cost-list-limit-exceeded"]
    assert over.max_list_value == 50
    zero = measure("query Q { users(first: 0) { id } }", policy)
    assert rules(zero) == ["cost-list-limit-invalid"]
    negative = measure("query Q($n: Int = -1) { users(first: $n) { id } }", policy)
    assert "cost-list-limit-invalid" in rules(negative)


def test_variable_default_clamped_by_policy_check():
    policy = Policy(max_list_limit=5)
    m = measure("query Q($n: Int = 50) { users(first: $n) { id } }", policy)
    assert "cost-list-limit-exceeded" in rules(m)
    assert m.max_list_value == 50


def test_deep_list_nesting():
    m = measure("query Q { users(first: 5) { posts(first: 5) { edges { node { id } } } } }")
    # id 1, node 2, edges 3, posts 5*(1+3)=20, users 5*(1+20)=105
    assert m.complexity == 105 and m.list_nesting == 2 and m.depth == 5
    assert rules(m) == ["cost-deep-list-nesting"]


def test_aliases_and_alias_overload():
    policy = Policy(max_aliases=2, max_root_fields=2, max_complexity=1000)
    m = measure("query Q { a: me { id } b: me { id } c: me { id } }", policy)
    assert m.aliases == 3 and m.root_fields == 3
    assert set(rules(m)) == {"cost-aliases-exceeded", "cost-root-fields-exceeded", "cost-alias-overload"}


def test_two_aliases_do_not_overload():
    m = measure("query Q { a: me { id } b: me { id } }")
    assert m.aliases == 2 and "cost-alias-overload" not in rules(m)


def test_depth_and_complexity_limits():
    policy = Policy(max_depth=1, max_complexity=2)
    m = measure("query Q { me { id name } }", policy)
    assert set(rules(m)) == {"cost-depth-exceeded", "cost-complexity-exceeded"}


def test_introspection_blocked_and_allowed():
    query = "query Q { __schema { queryType { name } } }"
    blocked = measure(query)
    assert blocked.introspection is True and rules(blocked) == ["cost-introspection"]
    assert blocked.depth == 3
    allowed = measure(query, Policy(allow_introspection=True))
    assert allowed.introspection is True and "cost-introspection" not in rules(allowed)


def test_fragments_expanded_and_counted_per_spread():
    query = '''
query Q {
  first: me { ...F }
  second: me { ...F }
}
fragment F on User { id name }
'''
    m = measure(query, Policy(max_aliases=10, max_root_fields=10))
    # each spread: me = 1 + (id 1 + name 1) = 3, twice = 6
    assert m.complexity == 6 and m.depth == 2 and m.aliases == 2
    assert m.fields == 6  # me x2 + fragment fields x2


def test_depth_counts_root_field_as_one_and_fragment_adds_no_depth():
    query = "query Q { me { ...F } } fragment F on User { id }"
    # me is level 1, id under the spread is level 2 — a spread adds no depth itself
    assert measure(query).depth == 2


def test_unknown_field_is_counted_without_crashing():
    m = measure("query Q { me { nope } }")
    assert m.depth == 2 and m.complexity == 2 and m.fields == 2


def test_cycle_does_not_loop_forever():
    query = '''
query Q { me { ...A } }
fragment A on User { id ...B }
fragment B on User { name ...A }
'''
    m = measure(query)
    assert m.depth >= 2 and m.complexity < 100


def test_operation_without_root():
    m = measure("subscription S { me { id } }")
    assert m.complexity == 0 and m.depth == 0
