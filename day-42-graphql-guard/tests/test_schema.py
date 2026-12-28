"""Schema model — building, builtins, extensions, type refs, structural issues."""

from __future__ import annotations

from graphql_guard import ast as A
from graphql_guard.parser import parse_document
from graphql_guard.schema import (INPUT_OBJECT, OBJECT, SCALAR, build_schema, is_list_type,
                                  is_non_null, named_type, type_str)


def model(sdl: str, name: str = "schema.graphql"):
    return build_schema([(name, parse_document(sdl, name))])


def rule_set(m) -> set[str]:
    return {i.rule for i in m.issues}


def test_type_ref_helpers():
    doc = parse_document("type A { a: [Int!]! b: String c: [[ID]] }")
    fields = {f.name: f.type for f in doc.definitions[0].fields}
    assert type_str(fields["a"]) == "[Int!]!"
    assert type_str(fields["b"]) == "String"
    assert type_str(fields["c"]) == "[[ID]]"
    assert named_type(fields["a"]) == "Int"
    assert is_non_null(fields["a"]) and is_list_type(fields["a"]) and is_list_type(fields["c"])
    assert not is_non_null(fields["b"])


def test_builtin_scalars_directives_and_introspection():
    m = model("type Query { me: String }")
    for name in ("Int", "Float", "String", "Boolean", "ID", "__Schema", "__Type"):
        assert name in m.types
    for d in ("include", "skip", "deprecated", "specifiedBy", "oneOf"):
        assert d in m.directives and m.directives[d].builtin
    assert m.roots == {"query": "Query", "mutation": None, "subscription": None}
    stats = m.stats()
    assert stats["types"] == 1 and stats["by_kind"][OBJECT] == 1 and stats["fields"] == 1


def test_explicit_schema_and_roots():
    m = model("schema { query: Root } type Root { x: Int }")
    assert m.roots["query"] == "Root" and m.explicit_roots
    m2 = model("type Query { x: Int } type Mutation { y: Int }")
    assert m2.roots["mutation"] == "Mutation"


def test_root_issues():
    assert "schema-root-missing" in rule_set(model("type Foo { x: Int }"))
    assert "schema-root-missing" in rule_set(model("schema { query: Ghost } type Foo { x: Int }"))
    assert "schema-root-not-object" in rule_set(
        model("schema { query: I } interface I { x: Int } type Q2 { x: Int }"))
    assert "schema-root-not-object" in rule_set(model("schema { query: E } enum E { A }"))
    assert "schema-duplicate-root" in rule_set(
        model("schema { query: Query query: Query } type Query { x: Int }"))
    assert "schema-duplicate-definition" in rule_set(
        model("schema { query: Q1 } schema { query: Q2 } type Q1 { x: Int } type Q2 { x: Int }"))


def test_duplicates_and_reserved():
    m = model('''
type Query { a: Int a: Int }
type Query { b: Int }
type Dup { x: Int }
type Dup { y: Int }
type __Bad { x: Int }
type Args { f(x: Int, x: Int): Int }
directive @d on FIELD
directive @d on FIELD
''')
    rules = rule_set(m)
    assert {"schema-duplicate-field", "schema-duplicate-type", "schema-reserved-name",
            "schema-duplicate-arg", "schema-duplicate-directive"} <= rules
    # reserved field and argument names
    m2 = model("type Query { __f(__a: Int): Int }")
    assert "schema-reserved-name" in rule_set(m2)


def test_unknown_types_and_kind_misuse():
    m = model('''
type Query { a: Missing b: In }
input In { x: Int }
type UsesInput { f: In g(x: In): Int h(x: UsesInput): Int }
input BadInput { o: UsesInput }
''')
    rules = rule_set(m)
    assert "schema-unknown-type" in rules
    assert "schema-output-field-input-type" in rules
    assert "schema-arg-not-input-type" in rules
    assert "schema-input-field-output-type" in rules


def test_interfaces():
    m = model('''
type Query { nodes: [Node!]! }
interface Node { id: ID! tag(x: Int): String }
type Good implements Node { id: ID! tag(x: Int): String }
type Missing implements Node { id: ID! }
type WrongType implements Node { id: String tag(x: Int): String }
type WrongArg implements Node { id: ID! tag(x: String): String }
type ExtraRequired implements Node { id: ID! tag(x: Int, y: Int!): String }
type NotIface implements Good { id: ID! }
''')
    rules = rule_set(m)
    assert "schema-interface-field-missing" in rules
    assert "schema-interface-field-type-mismatch" in rules
    assert "schema-interface-arg-mismatch" in rules
    assert "schema-unknown-interface" in rules


def test_interface_covariant_output_allowed():
    m = model('''
type Query { n: Node }
interface Node { id: ID! }
type User implements Node { id: ID! }
interface HasOwner { owner: Node }
type Post implements HasOwner { owner: User }
''')
    assert m.issues == []


def test_union_and_enum_and_input():
    m = model('''
type Query { u: U }
union U = A | A | E | Missing
type A { x: Int }
enum E { X X }
enum Empty
input EmptyIn
''')
    rules = rule_set(m)
    assert "schema-union-duplicate-member" in rules
    assert "schema-union-non-object" in rules
    assert "schema-unknown-type" in rules
    assert "schema-enum-duplicate" in rules
    assert "schema-enum-empty" in rules
    assert "schema-empty-input" in rules


def test_extensions_merge_and_errors():
    m = model('''
type Query { a: Int }
extend type Query { b: Int b: Int }
extend type Ghost { x: Int }
extend enum Query { X }
extend input NoInput { z: Int }
''')
    assert list(m.types["Query"].fields) == ["a", "b"]
    assert "schema-duplicate-field" in rule_set(m)
    assert "schema-extend-unknown-type" in rule_set(m)
    assert "schema-extend-kind-mismatch" in rule_set(m)


def test_directive_usage_checks():
    m = model('''
type Query { a: Int @deprecated @deprecated(reason: "x") b: Int @deprecated(foo: "x") c: Int @authz d: Int @nope }
scalar S @deprecated(reason: "x")
directive @authz(role: String!) on FIELD_DEFINITION
''')
    rules = rule_set(m)
    assert "schema-directive-unique" in rules
    assert "schema-directive-arg-unknown" in rules
    assert "schema-directive-arg-missing" in rules
    assert "schema-directive-unknown" in rules
    assert "schema-directive-location-invalid" in rules


def test_deprecated_required_arg_and_input_field():
    m = model('''
type Query { f(a: Int! @deprecated(reason: "x")): Int }
input In { a: Int! @deprecated(reason: "x") }
''')
    assert rule_set(m) == {"schema-deprecated-required"}


def test_directive_definition_checks():
    m = model('''
type Query { a: Int }
directive @d(x: Query, y: Missing) on FIELD | NOT_A_LOCATION
''')
    rules = rule_set(m)
    assert "schema-arg-not-input-type" in rules
    assert "schema-unknown-type" in rules
    assert "schema-directive-location-invalid" in rules


def test_deprecated_reason_and_flags():
    m = model('''
type Query {
  old: Int @deprecated
  older: Int @deprecated(reason: "Use old.")
}
enum E { A @deprecated(reason: "x") B }
input I { f: Int @deprecated(reason: "x") }
''')
    assert m.find_field("Query", "old").deprecated is True
    assert m.find_field("Query", "old").deprecated_reason is None
    assert m.find_field("Query", "older").deprecated_reason == "Use old."
    assert m.types["E"].enum_values["A"].deprecated is True
    assert m.types["I"].fields["f"].deprecated is True


def test_types_overlap_and_possible_types():
    m = model('''
type Query { s: S }
type A implements I { x: Int }
type B implements I { x: Int }
interface I { x: Int }
union S = A | B
''')
    assert set(m.possible_types("I")) == {"A", "B"}
    assert set(m.possible_types("S")) == {"A", "B"}
    assert m.types_overlap("I", "S") and m.types_overlap("A", "I")
    assert not m.types_overlap("A", "B")
    assert m.is_composite("S") and m.is_abstract("I") and m.is_input_type("I") is False
