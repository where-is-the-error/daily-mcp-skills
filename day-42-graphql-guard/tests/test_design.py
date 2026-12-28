"""Design rules and reachability."""

from __future__ import annotations

from graphql_guard.design import design_findings, unused_types
from graphql_guard.parser import parse_document
from graphql_guard.schema import build_schema

from helpers import CLEAN_QUERY_SDL


def model(sdl: str):
    return build_schema([("schema.graphql", parse_document(sdl))])


def design_rules(sdl: str) -> set[str]:
    return {f.rule for f in design_findings(model(sdl))}


def test_clean_helper_schema_has_no_design_warnings():
    findings = design_findings(model(CLEAN_QUERY_SDL))
    # notes like arg descriptions are allowed, but nothing warn/block
    assert not [f for f in findings if f.severity in ("block", "warn")]


def test_descriptions():
    rules = design_rules('''
type Query { a: Int b: MissingDesc }
type NoDesc { x: Int }
input In { field: String }
enum E { A }
type Has { x: Int @deprecated(reason: "x") z: Int @deprecated y(first: Int): Int }
''')
    assert "design-type-no-description" in rules
    assert "design-field-no-description" in rules
    assert "design-input-field-no-description" in rules
    assert "design-enum-value-no-description" in rules
    assert "design-arg-no-description" in rules
    assert "design-deprecated-no-reason" in rules


def test_empty_description_counts_as_missing():
    rules = design_rules('''"""  """
type Query { a: Int }''')
    assert "design-type-no-description" in rules


def test_naming_rules():
    rules = design_rules('''
type Query { bad_field(na_me: Int): Int }
type user_profile { x: Int }
enum bad_enum { ok lowerCase }
input bad_input { bad_field: Int }
'''.replace("type Query", "type Query"))
    assert "design-field-name-style" in rules
    assert "design-arg-name-style" in rules
    assert "design-type-name-style" in rules
    assert "design-enum-name-style" in rules
    assert "design-enum-value-style" in rules
    assert "design-input-field-name-style" in rules


def test_list_nullability_and_pagination():
    rules = design_rules('''
type Query {
  a: [String]
  b: [String!]!
  c: [String!]!
}
type User { posts: [Query!]! }
type Post { comments(first: Int = 10): [String!]! }
''')
    assert rules.count if False else True
    assert "design-list-nullability" in rules
    assert "design-list-no-pagination" in rules


def test_connection_and_pageinfo_rules():
    rules = design_rules('''
type Query { a: String }
type UserConnection { nodes: [String!]! }
type PostConnection { edges: [String!]! }
type PageInfo { hasNextPage: Boolean! }
''')
    assert "design-connection-no-edges" in rules
    assert "design-connection-no-pageinfo" in rules
    assert "design-pageinfo-missing-fields" in rules


def test_connection_edges_are_not_flagged_as_unpaginated():
    findings = design_findings(model('''
type Query { x(first: Int = 1): XConnection! }
type XConnection { edges: [XEdge!]! pageInfo: PageInfo! }
type XEdge { node: X! cursor: String! }
type X { id: ID! }
type PageInfo { hasNextPage: Boolean! hasPreviousPage: Boolean! startCursor: String endCursor: String }
'''))
    assert "design-list-no-pagination" not in {f.rule for f in findings}


def test_id_field_type():
    rules = design_rules('''
type Query { x: X }
type X { id: String! name: String }
type Y { id: ID }
''')
    assert "design-id-field-type" in rules


def test_mutation_rules():
    rules = design_rules('''
type Query { a: Int }
type Mutation {
  ping: Boolean!
  add(a: Int, b: Int): Int!
  good(input: GoodInput!): Good!
}
input GoodInput { x: Int }
type Good { id: ID! }
''')
    assert "design-mutation-single-input" in rules
    assert "design-mutation-return-scalar" in rules


def test_unused_type_reachability():
    m = model('''
type Query { u: User }
type User { id: ID! p: Post }
type Post { id: ID! }
type Orphan { id: ID! }
input OrphanInput { x: Int }
enum OrphanEnum { A }
interface UnusedIface { id: ID! }
''')
    names = unused_types(m)
    assert set(names) == {"Orphan", "OrphanInput", "OrphanEnum", "UnusedIface"}
    rules = {f.rule for f in design_findings(m)}
    assert "design-unused-type" in rules


def test_reachability_through_interfaces_unions_args():
    m = model('''
type Query { n: Node s: Search f(x: ArgIn): Int }
interface Node { id: ID! }
type A implements Node { id: ID! }
type B implements Node { id: ID! }
union Search = C
type C { id: ID! }
input ArgIn { v: ArgEnum }
enum ArgEnum { X }
''')
    assert unused_types(m) == []


def test_fixable_flag_is_only_deprecated_reason():
    from graphql_guard.rule_defs import RULES
    design_fixable = sorted(r for r, i in RULES.items() if i.area == "design" and i.fixable)
    assert design_fixable == ["design-deprecated-no-reason"]
