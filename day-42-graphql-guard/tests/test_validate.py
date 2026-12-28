"""Document validation against the schema (spec-aligned rules)."""

from __future__ import annotations

from graphql_guard.parser import parse_document
from graphql_guard.policy import Policy
from graphql_guard.schema import build_schema
from graphql_guard.validate import SPEC_RULES, validate_document

from helpers import CLEAN_QUERY_SDL

SCHEMA = build_schema([("schema.graphql", parse_document(CLEAN_QUERY_SDL))])


def check(query: str, sdl: str | None = None, policy: Policy | None = None, **kwargs):
    schema = SCHEMA if sdl is None else build_schema([("s.graphql", parse_document(sdl))])
    doc = parse_document(query, "op.graphql")
    return validate_document(doc, schema, "op.graphql", policy=policy or Policy(), **kwargs)


def rules(query: str, **kwargs) -> set[str]:
    return {f.rule for f in check(query, **kwargs)}


def hard(query: str, **kwargs):
    """Blocking or warning findings only (notes do not count)."""
    return [f for f in check(query, **kwargs) if f.severity in ("block", "warn")]


def test_valid_document_has_no_findings():
    q = '''
query GetMe($first: Int = 5) {
  me {
    id
    name
    posts(first: $first) {
      edges { node { id title status } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
'''
    assert check(q) == []


def test_unknown_field_and_argument():
    assert "op-unknown-field" in rules("query Q { me { nope } }")
    assert "op-unknown-arg" in rules("query Q { user(id: 1, nope: 2) { id } }")


def test_missing_required_and_duplicate_args():
    assert "op-missing-required-arg" in rules("query Q { user { id } }")
    assert "op-duplicate-arg" in rules("query Q { user(id: 1, id: 2) { id } }")
    assert "op-missing-required-arg" in rules("query Q { search { __typename } }")


def test_leaf_and_composite_selection():
    assert "op-leaf-with-selection" in rules("query Q { me { id { x } } }")
    assert "op-composite-without-selection" in rules("query Q { me }")
    assert "op-union-direct-field" in rules('query Q { search(query: "x") { id } }')
    assert hard('query Q { search(query: "x") { __typename } }') == []


def test_directives():
    assert "op-unknown-directive" in rules("query Q { me @nope { id } }")
    assert "op-directive-location" in rules("query Q @include(if: true) { me { id } }")
    assert "op-directive-arg-missing" in rules("query Q { me @include { id } }")
    assert "op-directive-arg-unknown" in rules("query Q { me @include(if: true, x: 1) { id } }")
    assert "op-directive-not-repeatable" in rules(
        "query Q { me @include(if: true) @include(if: false) { id } }")
    assert check("query Q($f: Boolean = true) { me { id @include(if: $f) } }") == []


def test_values_and_input_objects():
    assert "op-value-type-mismatch" in rules('query Q { user(id: 1.5) { id } }')
    assert "op-value-type-mismatch" in rules('query Q { user(id: true) { id } }')
    assert "op-value-type-mismatch" in rules('query Q { users(first: "x") { id } }')
    assert "op-value-type-mismatch" in rules('query Q { user(id: null) { id } }')
    assert "op-value-type-mismatch" in rules('query Q { createPost(input: { title: null }) { id } }')
    assert "op-input-field-unknown" in rules('query Q { users(filter: { nope: 1 }) { id } }')
    assert "op-input-field-required" in rules('query Q { createPost(input: { body: "x" }) { id } }')
    assert "op-input-field-duplicate" in rules(
        'query Q { createPost(input: { title: "a", title: "b" }) { id } }')
    # enum must be a name literal, not a string; unknown enum value
    assert "op-value-type-mismatch" in rules(
        'query Q { createPost(input: { title: "a", status: "DRAFT" }) { id } }')
    assert "op-value-type-mismatch" in rules(
        'query Q { createPost(input: { title: "a", status: NOPE }) { id } }')
    # single value coerced to list; ID accepts Int
    assert hard('query Q { createPost(input: { title: "a", status: DRAFT }) { id } }') == []


def test_variables():
    assert "op-duplicate-variable" in rules("query Q($id: ID!, $id: ID!) { user(id: $id) { id } }")
    assert "op-variable-unknown-type" in rules("query Q($x: Nope) { me { id } }")
    assert "op-variable-non-input" in rules("query Q($x: User) { me { id } }")
    assert "op-variable-default-mismatch" in rules('query Q($x: Int = "s") { users(first: $x) { id } }')
    assert "op-variable-undefined" in rules("query Q { user(id: $id) { id } }")
    assert "op-variable-type-mismatch" in rules("query Q($id: Int!) { user(id: $id) { id } }")
    assert "op-variable-type-mismatch" in rules("query Q($id: ID) { user(id: $id) { id } }")
    assert "op-variable-unused" in rules("query Q($id: ID!) { me { id } }")
    # nullable variable with a default is allowed in a NonNull position
    assert check('query Q($id: ID = "1") { user(id: $id) { id } }') == []
    assert check("query Q($first: Int) { users(first: $first) { id } }") == []
    assert check("query Q($id: ID!) { user(id: $id) { id } }") == []


def test_fragments():
    assert "op-fragment-duplicate" in rules(
        "query Q { me { ...F } } fragment F on User { id } fragment F on User { name }")
    assert "op-fragment-unknown" in rules("query Q { me { ...Nope } }")
    assert "op-fragment-type-unknown" in rules("fragment F on Ghost { id } query Q { me { id } }")
    assert "op-fragment-not-composite" in rules("fragment F on String { length } query Q { me { id } }")
    assert "op-fragment-cycle" in rules(
        "query Q { me { ...A } } fragment A on User { ...B } fragment B on User { ...A }")
    assert "op-fragment-unused" in rules("query Q { me { id } } fragment F on User { id }")
    assert "op-fragment-impossible-spread" in rules(
        "query Q { me { ...P } } fragment P on Post { id }")
    assert "op-fragment-impossible-spread" in rules(
        'query Q { search(query: "x") { ... on User { id } } }' .replace(
            'search(query: "x") { ... on User { id } }', 'users { ... on Post { id } }'))
    # fragment used by an operation that doesn't declare its variable → undefined
    assert "op-variable-undefined" in rules(
        "query Q { me { ...F } } fragment F on User { posts(first: $n) { edges { node { id } } } }")


def test_deprecated_usage_is_warning():
    findings = check("query Q { me { bio } }")
    assert [(f.rule, f.severity) for f in findings] == [("op-deprecated-field", "warn")]
    findings = check('query Q { user(id: "1", legacy: true) { id } }')
    assert ("op-deprecated-arg", "warn") in [(f.rule, f.severity) for f in findings]
    findings = check('query Q { createPost(input: { title: "a", status: OLD }) { id } }')
    assert "op-deprecated-enum" in {f.rule for f in findings}


def test_operation_names_and_anonymous():
    assert "op-operation-name-style" in rules("query get_me { me { id } }")
    assert "op-anonymous" in rules("{ me { id } }")
    assert "op-anonymous" not in rules("{ me { id } }", policy=Policy(allow_anonymous_operations=True))
    assert "op-duplicate-name" in rules("query Q { me { id } } query Q { me { name } }")
    assert "op-unknown-root" in rules("subscription S { me { id } }")


def test_literal_argument_is_note():
    findings = check('query Q { user(id: "abc") { id } }')
    assert [f.severity for f in findings] == ["note"]
    assert findings[0].rule == "op-literal-arg"
    # numeric slicing literals are not flagged as literals
    assert check("query Q { users(first: 10) { id } }") == []


def test_field_conflicts():
    assert "op-field-conflict" in rules("query Q { me { x: id x: name } }")
    # identical fields merge without conflict
    assert "op-field-conflict" not in rules("query Q { me { id: name id: name } }")
    assert "op-field-conflict" in rules(
        "query Q { me { posts(first: 1) { edges { node { id } } } posts(first: 2) { edges { node { id } } } } }")
    # mutually exclusive object parents with the same leaf type are fine
    sdl = '''
type Query { s: S }
union S = A | B
type A { id: ID! }
type B { id: ID! }
'''
    assert check("query Q { s { ... on A { id } ... on B { id } } }", sdl=sdl) == []
    # ... but differing return types conflict even across object types (graphql-core 3.3)
    sdl2 = sdl.replace("type B { id: ID! }", "type B { id: String! }")
    assert "op-field-conflict" in rules("query Q { s { ... on A { id } ... on B { id } } }", sdl=sdl2)


def test_not_executable_definition_in_operation_document():
    assert "op-not-executable-definition" in rules("type X { a: Int } query Q { me { id } }")


def test_introspection_fields_validate_on_query_root_only():
    assert hard("query Q { __schema { queryType { name } } }") == []
    assert hard('query Q { __type(name: "User") { name } }') == []
    assert "op-unknown-field" in rules("query Q { me { __schema { queryType { name } } } }")
    assert "op-missing-required-arg" in rules("query Q { __type { name } }")


def test_typename_allowed_everywhere_composite():
    assert hard("query Q { __typename me { __typename posts(first: 1) { edges { node { __typename } } } } }") == []


def test_cross_file_fragment_pool():
    pool_doc = parse_document("fragment F on User { id } fragment G on User { name }")
    pool = {f.name: f for f in pool_doc.fragments()}
    owners = {f.name: "fragments.graphql" for f in pool_doc.fragments()}
    doc = parse_document("query Q { me { ...F } }", "q.graphql")
    findings = validate_document(doc, SCHEMA, "q.graphql", policy=Policy(), fragment_pool=pool,
                                 global_used_fragments={"F"}, fragment_owners=owners)
    assert findings == []
    findings = validate_document(doc, SCHEMA, "q.graphql", policy=Policy(), fragment_pool={"G": pool["G"]},
                                 global_used_fragments={"G"}, fragment_owners={"G": "fragments.graphql"})
    assert {f.rule for f in findings} == {"op-fragment-unknown"}


def test_spec_rules_set_is_subset_of_catalog():
    from graphql_guard.rule_defs import RULES
    assert SPEC_RULES <= set(RULES)


def test_locations_are_reported():
    findings = check("query Q {\n  me {\n    nope\n  }\n}")
    assert findings[0].line == 3 and findings[0].col == 5
    assert findings[0].op == "Q"
