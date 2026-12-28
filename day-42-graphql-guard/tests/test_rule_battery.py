"""Rule battery — every one of the 137 rules is triggered at least once."""

from __future__ import annotations

from collections import Counter

from graphql_guard.rule_defs import AREA_ORDER, RULES, RULE_ORDER, count_by_area, count_by_severity
from helpers import audit, rules_of

# --------------------------------------------------------------------------- schema


SCHEMA_STRUCT = '''
schema { query: Query query: Query }
schema { query: Query }
type Query {
  dup: Int
  dup: Int
  dupArg(x: Int, x: Int): Int
  unknown: Missing
  outInput: In
  argBad(x: Obj): Int
  dep(a: Int! @deprecated(reason: "x")): Int
  dupDir: Int @deprecated(reason: "a") @deprecated(reason: "b")
  badDirArg: Int @deprecated(foo: "x")
  missingDirArg: Int @authz
  unknownDir: Int @nope
  __reservedField: Int
  u: U
  e: E
  s: S
  lst: [Node!]!
}
type Query { b: Int }
type Obj implements Node { id: ID! tag(x: Int): String }
type MissingIface implements Node { id: ID! }
type BadIface implements Node { id: String tag(x: String): String }
type BadIface2 implements Obj { id: ID! }
interface Node { id: ID! tag(x: Int): String }
union U = Obj | Obj | E | Missing
enum E { A A }
enum EmptyEnum
input In { o: Obj }
input EmptyIn
scalar S @deprecated(reason: "x")
type __Reserved { x: Int }
extend type Ghost { x: Int }
extend enum Obj { X }
directive @authz(role: String!) on FIELD_DEFINITION
directive @authz on FIELD
'''


def schema_hits() -> set[str]:
    hits: set[str] = set()
    hits |= rules_of(schema=SCHEMA_STRUCT)
    hits |= rules_of(schema="type {")
    hits |= rules_of(schema=None)
    hits |= rules_of(schema="type Query { a: Int }\nquery Q { a }")
    hits |= rules_of(schema="type Foo { a: Int }")
    hits |= rules_of(schema="schema { query: R } enum R { A }")
    return hits


# --------------------------------------------------------------------------- design


DESIGN_SDL = '''
type Query { me: User bad_field: Int list: [String] noSlice: [User!]! conn: UserConnection }
type User { id: String! bio: String @deprecated conn: UserConnection }
type UserConnection { edges: [User!]! }
type GhostConnection { pageInfo: PageInfo! }
type PageInfo { hasNextPage: Boolean! }
type NoDesc { x: Int }
type bad_type { x: Int }
enum bad_enum { ok }
input bad_input { Bad_Field: Int }
type Mutation { ping: Boolean! add(Bad_Arg: Int): Int! }
type Orphan { id: ID! }
'''


def design_hits() -> set[str]:
    return rules_of(schema=DESIGN_SDL)


# --------------------------------------------------------------------------- op

from helpers import CLEAN_QUERY_SDL  # noqa: E402

OP_DOCS = {
    "parse.graphql": "query {",
    "defs.graphql": "type X { a: Int }",
    "conflict.graphql": "query Q { me { x: id x: name } }",
    "sub.graphql": "subscription S { me { id } }",
    "anon.graphql": "{ me { id } }",
    "dupname.graphql": "query Q { me { id } } query Q { me { name } }",
    "fields.graphql": '''
query Fields {
  me { nope id { x } }
  user(id: 1, id: 2, nope: 3) { id }
  search { __typename }
  users { id }
}''',
    "nocomposite.graphql": "query NoComp { me }",
    "union.graphql": 'query UnionDirect { search(query: "x") { id } }',
    "directives.graphql": '''
query D1 { me @nope { id } }
query D2 @include(if: true) { me { id } }
query D3 { me @include(if: true, x: 1) { id } }
query D4 { me @include { id } }
query D5 { me @include(if: true) @include(if: false) { id } }
''',
    "values.graphql": '''
query Values($a: Int!, $a: Int!, $u: Int, $bad: Nope, $obj: User, $d: Int = "s") {
  user(id: $a) { id }
  other: user(id: $missing) { id }
  user(id: 1.5) { id }
  createPost(input: { title: "a", title: "b", nope: 1 }) { id }
}
query MissingInput { createPost(input: { body: "x" }) { id } }
''',
    "fragments.graphql": '''
query Frags { me { ...F ...Nope ...P } }
fragment F on User { id }
fragment F on User { name }
fragment GhostFrag on Ghost { id }
fragment ScalarFrag on String { length }
fragment A on User { ...B }
fragment B on User { ...A }
fragment P on Post { id }
fragment NeverUsed on User { id }
''',
    "deprecated.graphql": '''
query DepFields { me { bio } }
query DepArg { user(id: 1, legacy: true) { id } }
query DepEnum { createPost(input: { title: "a", status: OLD }) { id } }
''',
    "style.graphql": 'query get_me { user(id: "abc") { id } }',
}


def op_hits() -> set[str]:
    return rules_of(schema=CLEAN_QUERY_SDL, ops=OP_DOCS)


# --------------------------------------------------------------------------- cost

COST_POLICY = '''{
  "max_depth": 2, "max_complexity": 10, "max_aliases": 2, "max_root_fields": 2,
  "max_list_limit": 5, "default_list_size": 3, "allow_introspection": false,
  "allow_anonymous_operations": false, "require_slicing": true
}'''

COST_DOCS = {
    "deep.graphql": "query Deep { me { posts(first: 1) { edges { node { id } } } } }",
    "big.graphql": "query Big { users(first: 5) { posts(first: 5) { edges { node { id } } } } }",
    "aliases.graphql": "query Alias { a: me { id } b: me { id } c: me { id } }",
    "limit.graphql": "query Limit { users(first: 50) { id } }",
    "zero.graphql": "query Zero { users(first: 0) { id } }",
    "introspect.graphql": "query Intro { __schema { queryType { name } } }",
    "noslice.graphql": "query NoSlice { me { posts { edges { node { id } } } } }",
    "var.graphql": "query Var($n: Int) { users(first: $n) { id } }",
}


def cost_hits() -> set[str]:
    return rules_of(schema=CLEAN_QUERY_SDL, ops=COST_DOCS, policy=COST_POLICY)


# --------------------------------------------------------------------------- diff

DIFF_BASE = '''
schema { query: Query mutation: Mut }
type Query {
  a: Int
  b: Int!
  f: Int
  d(x: Int, y: Int = 1, z: Int!, r: Int, t: Int, dv: Int = 1, added_later: Int): Int
  e: OldType
  enumField: E
  unionField: U
  inField: In
  thing: Kind
  aField: A
  dep: DepOne
  goneField: Int
  keep: Int
}
type Mut { m: Int }
type OldType { x: Int }
type GoneType { x: Int }
type Kind { x: Int }
type A implements I { x: Int }
interface I { x: Int }
type B { x: Int }
type C { x: Int }
union U = A | B
type E { x: Int }
enum En { A B }
type DepOne { x: Int }
type DepTwo { x: Int }
input In { a: Int!, b: Int, c: Int!, d: Int = 1, r: Int, t: Int }
directive @d(x: Int) on FIELD | OBJECT
directive @gone on FIELD
'''

DIFF_NEW = '''
schema { query: Query }
type Query {
  a: Int!
  b: Int
  f: String
  d(x: Int!, y: Int!, z: Int, t: String, dv: Int, w: Int!): Int
  e: OldType
  enumField: En
  unionField: U
  inField: In
  thing: Kind
  aField: A
  dep: DepTwo
  added: Int
  removed_deprecated: Int @deprecated(reason: "old")
  keep: Int @deprecated(reason: "use other")
}
type OldType { x: Int }
type Kind { x: Int }
type A { x: Int }
interface I { x: Int }
type B { x: Int }
type C { x: Int }
union U = A | C
type E { x: Int }
enum En { B C }
type DepOne { x: Int }
type DepTwo { x: Int }
input Kind2 { x: Int }
input In { a: Int, b: Int!, c: String, d: Int, t: String, req: Int! }
directive @d on FIELD
'''

DIFF_BASE_2 = DIFF_BASE.replace("type Kind { x: Int }", "type Kind { x: Int }\ninput KindInput { x: Int }")
DIFF_NEW_2 = DIFF_NEW.replace("type Kind { x: Int }", "input Kind { x: Int }")


def diff_hits() -> set[str]:
    hits: set[str] = set()
    hits |= rules_of(schema=DIFF_NEW_2, baseline=DIFF_BASE_2)
    hits |= rules_of(schema="type Query { a: Int }")
    hits |= rules_of(schema="type Query { a: Int }", baseline="type {")
    return hits


# --------------------------------------------------------------------------- policy


def policy_hits() -> set[str]:
    hits: set[str] = set()
    hits |= rules_of(schema="type Query { a: Int }", policy="{bad")
    hits |= rules_of(schema="type Query { a: Int }", policy='{"max_depth": 0}')
    hits |= rules_of(schema="type Query { a: Int }", policy='{"max_depth": 4, "nope": 1}')
    hits |= rules_of(schema="type Query { a: Int }")
    hits |= rules_of(schema="type Query { a: Int }", policy='{"max_depth": 4}')
    return hits


# --------------------------------------------------------------------------- tests


def test_catalog_integrity():
    assert len(RULES) == len(RULE_ORDER) == 137
    assert count_by_area() == {"schema": 33, "design": 21, "op": 41, "cost": 11, "diff": 26, "policy": 5}
    sev = count_by_severity()
    assert sev == {"block": 96, "warn": 28, "note": 12, "hold": 1}
    for rule in RULE_ORDER:
        info = RULES[rule]
        assert info.area in AREA_ORDER
        assert info.severity in ("block", "warn", "note", "hold")
        assert info.title and info.hint
        # ids use the area prefix (op- for both op and fragments)
        prefix = rule.split("-", 1)[0]
        assert prefix == info.area or (info.area == "op" and prefix == "op")
    fixable = sorted(r for r, i in RULES.items() if i.fixable)
    assert fixable == ["cost-list-limit-exceeded", "design-deprecated-no-reason", "op-anonymous",
                       "op-fragment-unused", "op-variable-unused"]


def test_schema_rules_all_triggered():
    hits = schema_hits()
    expected = {r for r in RULES if RULES[r].area == "schema"}
    assert expected - hits == set()


def test_design_rules_all_triggered():
    hits = design_hits()
    expected = {r for r in RULES if RULES[r].area == "design"}
    assert expected - hits == set()


def test_op_rules_all_triggered():
    hits = op_hits()
    expected = {r for r in RULES if RULES[r].area == "op"}
    assert expected - hits == set()


def test_cost_rules_all_triggered():
    hits = cost_hits()
    expected = {r for r in RULES if RULES[r].area == "cost"}
    assert expected - hits == set()


def test_diff_rules_all_triggered():
    hits = diff_hits()
    expected = {r for r in RULES if RULES[r].area == "diff"}
    assert expected - hits == set()


def test_policy_rules_all_triggered():
    hits = policy_hits()
    expected = {r for r in RULES if RULES[r].area == "policy"}
    assert expected - hits == set()


def test_every_rule_is_covered_by_the_battery():
    all_hits = set()
    for fn in (schema_hits, design_hits, op_hits, cost_hits, diff_hits, policy_hits):
        all_hits |= fn()
    assert set(RULES) - all_hits == set()
    assert len(all_hits) == 137


def test_severities_match_expected_kinds():
    # diff compatible rules are notes, breaking are blocks, dangerous are warnings
    for rule, info in RULES.items():
        if rule.startswith("diff-"):
            if rule in ("diff-enum-value-added", "diff-union-member-added", "diff-default-removed"):
                assert info.severity == "warn", rule
            elif rule in ("diff-field-deprecated", "diff-compatible-change"):
                assert info.severity == "note", rule
            elif rule == "diff-baseline-missing":
                assert info.severity == "hold", rule
            else:
                assert info.severity == "block", rule


def test_clean_bundle_has_no_blocks_or_warnings():
    # a clean bundle is covered by examples/after; cheap sanity here
    from helpers import EXAMPLES
    from graphql_guard.audit import audit_dir
    _, result = audit_dir(EXAMPLES / "after")
    assert result.counts["block"] == 0 and result.counts["warn"] == 0
    assert Counter(f.severity for f in result.findings) == {"note": 9}
