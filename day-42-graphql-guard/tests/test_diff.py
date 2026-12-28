"""Breaking-change diff — output covariance, input contravariance, every change rule."""

from __future__ import annotations

from graphql_guard.diff import COMPATIBLE, compare_input, compare_output, compare_schemas
from graphql_guard.parser import parse_document
from graphql_guard.schema import build_schema


def model(sdl: str):
    return build_schema([("schema.graphql", parse_document(sdl))])


def diff(base: str, new: str):
    return compare_schemas(model(base), model(new))


def rules(changes) -> set[str]:
    return {c.rule for c in changes}


def test_identical_schema_has_no_changes():
    sdl = "type Query { a: String b: Int }"
    assert diff(sdl, sdl) == []


def test_compatible_additions():
    base = '''
type Query { a: String, b: String!, c(items: String): Int, d(input: In): Int }
input In { x: String! }
type T { f: String }
'''
    new = '''
type Query { a: String, b: String!, c(items: String, n: Int): Int, d(input: In): Int, e: New, g: String }
input In { x: String, y: Int }
type T { f: String!, g: Int }
type New { z: Int }
'''
    changes = diff(base, new)
    assert all(c.kind == COMPATIBLE for c in changes), [c for c in changes if c.kind != COMPATIBLE]
    assert rules(changes) == {"diff-compatible-change"}
    targets = {c.target for c in changes}
    assert {"Query.c(n)", "Query.e", "Query.g", "New", "In.x", "In.y", "T.f", "T.g"} <= targets


def test_removed_type_kind_and_root():
    base = """
schema { query: Query mutation: M }
type Query { a: Int }
type M { b: Int }
type Gone { x: Int }
type Kind { x: Int }
"""
    new = """
schema { query: Query }
type Query { a: Int }
input Kind { x: Int }
"""
    r = rules(diff(base, new))
    assert "diff-root-changed" in r
    assert "diff-type-removed" in r      # Gone and M
    assert "diff-type-kind-changed" in r  # Kind


def test_field_removed_type_changed_and_nullability():
    base = "type Query { a: String! b: String! c: [String!]! d: String }"
    new = "type Query { b: String c: String! d: String! }"
    changes = diff(base, new)
    r = rules(changes)
    assert "diff-field-removed" in r
    assert "diff-output-made-nullable" in r
    assert "diff-field-type-changed" in r
    assert "diff-compatible-change" in r  # d nullable -> NonNull
    # a removed; b nullable; c list shape; d compatible
    kinds = {c.target: c.kind for c in changes}
    assert kinds["Query.a"] == "breaking" and kinds["Query.b"] == "breaking"
    assert kinds["Query.c"] == "breaking" and kinds["Query.d"] == "compatible"


def test_argument_changes():
    base = '''
type Query {
  f(a: Int, b: Int = 1, c: Int, d: Int = 5, e: Int!, g: String): Int
}
'''
    new = '''
type Query {
  f(a: Int!, c: String, d: Int = 9, e: Int): Int
}
'''
    r = rules(diff(base, new))
    assert "diff-arg-made-required" in r  # a
    assert "diff-arg-type-changed" in r   # c Int -> String (also type change)
    assert "diff-arg-removed" in r        # b, g
    assert "diff-required-arg-added" not in r
    assert "diff-default-removed" in r    # d default changed 5 -> 9
    assert "diff-compatible-change" in r  # e NonNull -> nullable
    # arg removed vs type changed for c
    assert "diff-arg-type-changed" in r


def test_required_arg_added_and_optional_added():
    base = "type Query { f(a: Int): Int }"
    new = "type Query { f(a: Int, b: Int!, c: Int, d: Int = 1): Int }"
    changes = diff(base, new)
    req = [c for c in changes if c.rule == "diff-required-arg-added"]
    comp = [c for c in changes if c.rule == "diff-compatible-change"]
    assert [c.target for c in req] == ["Query.f(b)"]
    assert {c.target for c in comp} == {"Query.f(c)", "Query.f(d)"}


def test_tightened_arg_with_default_is_compatible():
    base = "type Query { f(a: Int): Int }"
    new = "type Query { f(a: Int! = 1): Int }"
    changes = diff(base, new)
    assert rules(changes) == {"diff-compatible-change"}
    assert changes[0].kind == COMPATIBLE


def test_input_field_changes():
    base = "input In { a: Int! b: Int c: Int d: String! e: Int! } type Query { f(i: In): Int }"
    new = "input In { a: Int b: Int! c: String d: Int f: Int! g: Int } type Query { f(i: In): Int }"
    r = rules(diff(base, new))
    assert "diff-input-field-removed" in r       # e
    assert "diff-input-field-made-required" in r # b
    assert "diff-input-field-type-changed" in r  # c
    assert "diff-compatible-change" in r         # a loosened, d loosened, g optional
    assert "diff-required-input-field-added" in r  # f
    # e removed, not type-changed
    assert "diff-required-arg-added" not in r


def test_enum_and_union_changes():
    base = "enum E { A B } union U = A | B type A { x: Int } type B { x: Int } type C { x: Int } type Query { e: E u: U }"
    new = "enum E { B C } union U = B | C type A { x: Int } type B { x: Int } type C { x: Int } type Query { e: E u: U }"
    changes = diff(base, new)
    r = rules(changes)
    assert "diff-enum-value-removed" in r and "diff-enum-value-added" in r
    assert "diff-union-member-removed" in r and "diff-union-member-added" in r
    kinds = {c.rule: c.kind for c in changes}
    assert kinds["diff-enum-value-removed"] == "breaking"
    assert kinds["diff-enum-value-added"] == "dangerous"
    assert kinds["diff-union-member-removed"] == "breaking"
    assert kinds["diff-union-member-added"] == "dangerous"


def test_interface_removed_and_added():
    base = "interface I { id: ID } type A implements I { id: ID } interface J { x: Int } type Query { a: A }"
    new = "interface I { id: ID } type A { id: ID } interface J { x: Int } type B implements J { x: Int } type Query { a: A }"
    changes = diff(base, new)
    r = rules(changes)
    assert "diff-interface-removed" in r
    assert any(c.target == "A implements I" for c in changes if c.rule == "diff-interface-removed")
    assert "diff-compatible-change" in r  # B added + implements J


def test_deprecation_is_note():
    base = "type Query { a: Int b: Int }"
    new = "type Query { a: Int @deprecated(reason: \"old\") b: Int }"
    changes = diff(base, new)
    assert rules(changes) == {"diff-field-deprecated"}
    assert changes[0].kind == "compatible"
    # removing deprecation is compatible
    back = diff(new, base)
    assert rules(back) == {"diff-compatible-change"}


def test_directive_changes():
    base = "directive @d(x: Int) on FIELD | OBJECT directive @gone on FIELD type Query { a: Int }"
    new = "directive @d on FIELD directive @new(y: Int!) on OBJECT type Query { a: Int }"
    r = rules(diff(base, new))
    assert "diff-directive-removed" in r
    assert "diff-directive-location-removed" in r
    assert "diff-arg-removed" in r
    assert "diff-compatible-change" in r  # @new + @d arg removed already counted? @new added compatible


def test_compatible_covariant_output_and_contravariant_input():
    base = '''
interface Node { id: ID! }
type User implements Node { id: ID! }
type Query { n: Node u: User }'''
    new = '''
interface Node { id: ID! }
type User implements Node { id: ID! }
type Query { n: Node u: User }'''
    # output: interface -> implementing object is compatible
    new_cov = base.replace("n: Node", "n: User")
    changes = diff(base, new_cov)
    assert all(c.kind == "compatible" for c in changes)
    assert any("좁힘" in c.message for c in changes)
    # output: object -> interface is breaking
    changes = diff(new_cov, base)
    assert any(c.rule == "diff-field-type-changed" and c.kind == "breaking" for c in changes)


def test_compare_output_and_input_units():
    from graphql_guard import ast as A
    nn = lambda t: A.NonNullType(type=t)
    lst = lambda t: A.ListType(type=t)
    sid = A.NamedType("String")
    iid = A.NamedType("Int")
    assert compare_output(sid, nn(sid))[0] == "compatible"
    assert compare_output(nn(sid), sid)[0] == "breaking"
    assert compare_output(lst(nn(sid)), lst(sid))[0] == "breaking"
    assert compare_output(lst(sid), lst(nn(sid)))[0] == "compatible"
    assert compare_output(sid, iid)[0] == "breaking"
    assert compare_input(sid, nn(sid))[0] == "tightened"
    assert compare_input(nn(sid), sid)[0] == "compatible"
    assert compare_input(lst(sid), lst(nn(sid)))[0] == "tightened"
    assert compare_input(lst(sid), sid)[0] == "changed"


def test_changes_carry_line_numbers_and_todict():
    changes = diff("type Query { a: Int }", "type Query { a: String! }")
    assert changes and changes[0].line >= 1
    d = changes[0].to_dict()
    assert set(d) == {"rule", "kind", "target", "message", "line", "col"}
