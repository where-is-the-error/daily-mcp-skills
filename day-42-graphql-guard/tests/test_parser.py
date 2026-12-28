"""Parser — SDL, executable documents, extensions and syntax errors."""

from __future__ import annotations

import pytest

from graphql_guard import ast as A
from graphql_guard.errors import LexError, ParseError
from graphql_guard.parser import parse_document


def test_schema_kinds_and_descriptions():
    doc = parse_document('''
"""스키마 설명."""
schema { query: Query }
"스칼라."
scalar DateTime
"A 사용자."
type User implements Node & Entity @key(fields: "id") {
  "ID."
  id: ID!
  "글."
  posts(first: Int = 10, after: String @deprecated(reason: "x")): [Post!]!
}
interface Node { id: ID! }
union Result = User | Post
enum Role { "관리자." ADMIN @deprecated(reason: "x") MEMBER }
input Filter { "상태." status: Role = ADMIN tags: [String!] = ["a", "b"] }
directive @authz(role: Role! = ADMIN) repeatable on FIELD_DEFINITION | OBJECT
''')
    kinds = [type(d) for d in doc.definitions]
    assert kinds == [A.SchemaDefinition, A.ScalarTypeDefinition, A.ObjectTypeDefinition,
                     A.InterfaceTypeDefinition, A.UnionTypeDefinition, A.EnumTypeDefinition,
                     A.InputObjectTypeDefinition, A.DirectiveDefinition]
    schema_def = doc.definitions[0]
    assert schema_def.description == "스키마 설명."
    assert schema_def.operation_types == [("query", "Query")]
    user = doc.definitions[2]
    assert user.description == "A 사용자."
    assert user.interfaces == ["Node", "Entity"]
    assert user.directives[0].name == "key"
    assert user.directives[0].arguments[0].name == "fields"
    id_field, posts = user.fields
    assert id_field.description == "ID." and id_field.type.type.name == "ID"
    assert isinstance(id_field.type, A.NonNullType)
    assert posts.arguments[0].name == "first" and posts.arguments[0].default_value.value == 10
    assert posts.arguments[1].directives[0].name == "deprecated"
    assert isinstance(posts.type, A.NonNullType) and isinstance(posts.type.type, A.ListType)
    enum = doc.definitions[5]
    assert enum.values[0].description == "관리자." and enum.values[0].directives[0].name == "deprecated"
    inp = doc.definitions[6]
    assert inp.fields[0].default_value.value == "ADMIN"
    assert isinstance(inp.fields[1].default_value, A.ListValue)
    directive = doc.definitions[7]
    assert directive.repeatable is True
    assert directive.locations == ["FIELD_DEFINITION", "OBJECT"]
    assert directive.arguments[0].default_value.value == "ADMIN"


def test_union_leading_pipe_and_implements_leading_amp():
    doc = parse_document("type A implements & Node & Node2 { id: ID } union U = | A | B")
    assert doc.definitions[0].interfaces == ["Node", "Node2"]
    assert doc.definitions[1].types == ["A", "B"]


def test_block_string_description():
    doc = parse_document('"""\n  한 줄\n  둘째\n"""\ntype A { x: Int }')
    assert doc.definitions[0].description == "한 줄\n둘째"


def test_extensions():
    doc = parse_document('''
extend schema @link(url: "x")
extend scalar DateTime @specifiedBy(url: "https://example.test")
extend type User implements Node @extra { name: String }
extend interface Node { extra: Int }
extend union U = Extra
extend enum Role { GUEST }
extend input Filter { newly: Int }
''')
    kinds = [type(d) for d in doc.definitions]
    assert kinds == [A.SchemaExtension, A.ScalarTypeDefinition, A.ObjectTypeDefinition,
                     A.InterfaceTypeDefinition, A.UnionTypeDefinition, A.EnumTypeDefinition,
                     A.InputObjectTypeDefinition]
    assert all(getattr(d, "extend", False) for d in doc.definitions[1:])
    assert doc.definitions[0].directives[0].name == "link"
    assert doc.definitions[2].interfaces == ["Node"]
    assert doc.definitions[2].fields[0].name == "name"


def test_operations_variables_fragments_and_values():
    doc = parse_document('''
query GetUser($id: ID!, $n: Int = 3, $flag: Boolean = true) @cached {
  u: user(id: $id, n: $n, opts: { a: 1, b: [1, 2.5, null, ENUM, "s"], c: { d: false } }) {
    id
    ...UserFields
    ... on Admin @include(if: $flag) { level }
    ... @skip(if: false) { name }
  }
}
mutation Update($in: Filter!) { update(input: $in) { ok } }
subscription OnEvent { event { id } }
fragment UserFields on User { id name }
''')
    ops = doc.operations()
    assert [o.operation for o in ops] == ["query", "mutation", "subscription"]
    q = ops[0]
    assert q.name == "GetUser"
    assert [v.name for v in q.variables] == ["id", "n", "flag"]
    assert q.variables[1].default_value.value == 3
    assert q.variables[2].default_value.value is True
    assert q.directives[0].name == "cached"
    field = q.selection_set.selections[0]
    assert field.alias == "u" and field.name == "user"
    args = {a.name: a.value for a in field.arguments}
    assert isinstance(args["id"], A.Variable)
    opts = args["opts"]
    assert isinstance(opts, A.ObjectValue)
    vals = {f.name: f.value for f in opts.fields}
    assert isinstance(vals["a"], A.IntValue)
    b = vals["b"]
    assert [type(x).__name__ for x in b.values] == ["IntValue", "FloatValue", "NullValue", "EnumValue", "StringValue"]
    assert isinstance(vals["c"].fields[0].value, A.BooleanValue)
    sel = field.selection_set.selections
    assert isinstance(sel[1], A.FragmentSpread) and sel[1].name == "UserFields"
    assert isinstance(sel[2], A.InlineFragment) and sel[2].type_condition == "Admin"
    assert isinstance(sel[3], A.InlineFragment) and sel[3].type_condition is None
    frag = doc.fragments()[0]
    assert frag.name == "UserFields" and frag.type_condition == "User"


def test_shorthand_anonymous_operation():
    doc = parse_document("{ me { id } }")
    op = doc.operations()[0]
    assert op.shorthand is True and op.name is None and op.operation == "query"
    assert op.name_insert == 0


def test_positions_and_spans():
    text = "query A {\n  me {\n    id\n  }\n}"
    doc = parse_document(text)
    op = doc.operations()[0]
    assert op.pos.line == 1 and op.pos.start == 0
    field = op.selection_set.selections[0]
    assert field.pos.line == 2
    assert text[field.pos.start:field.pos.end] == "me {\n    id\n  }"


@pytest.mark.parametrize("src,code", [
    ("", "empty_document"),
    ("type A { x: Int", "unexpected_eof"),
    ("type A { x: }", "expected_type"),
    ("type A { x Int }", "unexpected_token"),
    ("query { }", "empty_selection"),
    ("query Q() { me { id } }", "empty_variable_definitions"),
    ("query Q { me() { id } }", "empty_arguments"),
    ("query Q($x: Int = $y) { me { id } }", "unexpected_variable"),
    ("input A { x: Int = $y }", "unexpected_variable"),
    ("query Q { ... on }", "expected_name"),
    ("fragment on on User { id }", "unexpected_token"),
    ("type A { x: Int } @dir", "unexpected_token"),
    ('"desc" extend type A { x: Int }', "unexpected_description"),
    ("extend type A", "empty_extension"),
    ("enum E { true }", "unexpected_token"),
    ("schema { foo: Query }", "unexpected_token"),
    ("schema { }", "empty_schema"),
    ("type A { x: Int } 123", "unexpected_token"),
    ("union U =", "expected_name"),
    ("argument", "unexpected_token"),
])
def test_parse_errors(src, code):
    with pytest.raises(ParseError) as exc:
        parse_document(src)
    assert exc.value.code == code
    assert exc.value.line >= 1 and exc.value.col >= 1


def test_lex_error_propagates():
    with pytest.raises(LexError):
        parse_document('type A { x: "unterminated }')


def test_field_named_on_is_allowed():
    doc = parse_document("query Q { on { id } }")
    assert doc.operations()[0].selection_set.selections[0].name == "on"


def test_empty_object_value_is_allowed():
    doc = parse_document("type A { x: Int } type Query { f(a: In = {}): Int } input In { a: Int }")
    default = doc.definitions[1].fields[0].arguments[0].default_value
    assert isinstance(default, A.ObjectValue) and default.fields == []


def test_path_is_recorded():
    doc = parse_document("type A { x: Int }", path="schema.graphql")
    assert doc.path == "schema.graphql"
