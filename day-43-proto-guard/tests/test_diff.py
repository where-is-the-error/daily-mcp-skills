"""기준선 호환성 — 타입 변화 행렬·번호 재사용·reserved·enum·서비스."""

from __future__ import annotations

import pytest

from helpers import audit_of, diff_hits, diff_of, bundle_of, p2, p3
from proto_guard.diff import classify, diff_bundle


def _field_type_case(old_type: str, new_type: str) -> set[str]:
    base = p3(f"// M.\nmessage M {{\n  // f.\n  {old_type} a = 1;\n}}")
    cur = p3(f"// M.\nmessage M {{\n  // f.\n  {new_type} a = 1;\n}}")
    return diff_hits(base, cur)


@pytest.mark.parametrize("old,new", [
    ("int32", "int64"), ("uint32", "uint64"), ("int64", "uint64"), ("int32", "bool"),
    ("int32", "uint32"), ("sint32", "sint64"), ("fixed32", "sfixed32"), ("fixed64", "sfixed64"),
    ("string", "bytes"), ("bytes", "string"),
])
def test_rollout_type_pairs(old, new):
    found = _field_type_case(old, new)
    assert "diff-field-type-rollout" in found
    assert "diff-field-type-breaking" not in found


@pytest.mark.parametrize("old,new", [
    ("string", "int32"), ("int32", "fixed32"), ("float", "double"), ("string", "bool"),
    ("int32", "double"), ("bytes", "int32"),
])
def test_breaking_type_pairs(old, new):
    found = _field_type_case(old, new)
    assert "diff-field-type-breaking" in found
    assert "diff-field-type-rollout" not in found


def test_message_bytes_is_rollout():
    base = p3("// T.\nmessage T { string x = 1; }\n// M.\nmessage M { // f.\n  T a = 1; }")
    cur = p3("// T.\nmessage T { string x = 1; }\n// M.\nmessage M { // f.\n  bytes a = 1; }")
    assert "diff-field-type-rollout" in diff_hits(base, cur)


def test_enum_int_is_rollout_and_enum_to_enum_breaking():
    base = p3("// E.\nenum E { E_UNSPECIFIED = 0; }\n// F.\nenum F { F_UNSPECIFIED = 0; }\n// M.\nmessage M { // f.\n  E a = 1; }")
    cur_int = p3("// E.\nenum E { E_UNSPECIFIED = 0; }\n// F.\nenum F { F_UNSPECIFIED = 0; }\n// M.\nmessage M { // f.\n  int32 a = 1; }")
    assert "diff-field-type-rollout" in diff_hits(base, cur_int)
    cur_f = p3("// E.\nenum E { E_UNSPECIFIED = 0; }\n// F.\nenum F { F_UNSPECIFIED = 0; }\n// M.\nmessage M { // f.\n  F a = 1; }")
    assert "diff-field-type-breaking" in diff_hits(base, cur_f)


def test_message_to_string_is_breaking():
    base = p3("// T.\nmessage T { string x = 1; }\n// M.\nmessage M { // f.\n  T a = 1; }")
    cur = p3("// T.\nmessage T { string x = 1; }\n// M.\nmessage M { // f.\n  string a = 1; }")
    assert "diff-field-type-breaking" in diff_hits(base, cur)


def test_same_type_no_findings():
    src = p3("// M.\nmessage M {\n  // f.\n  string a = 1;\n}")
    assert diff_hits(src, src) == set()


def test_map_value_change_and_key_change():
    base = p3("// M.\nmessage M { // f.\n  map<string, string> a = 1; }")
    cur = p3("// M.\nmessage M { // f.\n  map<string, int32> a = 1; }")
    assert "diff-field-type-breaking" in diff_hits(base, cur)
    cur_key = p3("// M.\nmessage M { // f.\n  map<int32, string> a = 1; }")
    assert "diff-field-type-breaking" in diff_hits(base, cur_key)


def test_field_removed_reserved_counts_as_compatible():
    base = p3("// M.\nmessage M {\n  // f.\n  string a = 1;\n}")
    cur = p3('// M.\nmessage M {\n  reserved 1;\n  reserved "a";\n}')
    res = diff_of(base, cur)
    assert {f.rule for f in res.findings} == {"diff-field-removed-reserved"}
    assert res.breaking == 0 and res.dangerous == 0 and res.compatible == 1


def test_field_removed_unreserved_is_breaking_and_fixable():
    base = p3("// M.\nmessage M {\n  // f.\n  string a = 1;\n}")
    cur = p3("// M.\nmessage M {\n  // g.\n  string b = 2;\n}")
    res = diff_of(base, cur)
    assert res.breaking == 1 and res.findings[0].rule == "diff-field-removed-unreserved"
    from proto_guard.rule_defs import RULES
    assert RULES["diff-field-removed-unreserved"].fixable


def test_number_reuse_vs_rename():
    base = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    renamed = p3("// M.\nmessage M { // f.\n  string b = 1; }")
    assert {f.rule for f in diff_of(base, renamed).findings} == {"diff-field-renamed"}
    reused = p3("// M.\nmessage M { // f.\n  int32 b = 1; }")
    assert {f.rule for f in diff_of(base, reused).findings} == {"diff-field-number-reused"}


def test_number_changed_skips_other_type_findings():
    base = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    cur = p3("// M.\nmessage M { // f.\n  int32 a = 2; }")
    rules = {f.rule for f in diff_of(base, cur).findings}
    assert "diff-field-number-changed" in rules and "diff-field-type-breaking" not in rules


def test_required_added_and_removed_proto2():
    base = p2("// M.\nmessage M { // f.\n  optional string a = 1; }")
    cur = p2("// M.\nmessage M { // f.\n  required string a = 1; }")
    found = diff_hits(base, cur)
    assert "diff-field-required-added" in found
    found_back = diff_hits(cur, base)
    assert "diff-field-required-removed" in found_back


def test_cardinality_and_presence_are_separate():
    base = p3("// M.\nmessage M { // f.\n  repeated string a = 1; }")
    cur = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    assert "diff-field-cardinality-changed" in diff_hits(base, cur)
    base2 = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    cur2 = p3("// M.\nmessage M { // f.\n  optional string a = 1; }")
    found = diff_hits(base2, cur2)
    assert "diff-presence-changed" in found and "diff-field-cardinality-changed" not in found


def test_oneof_new_vs_existing():
    base = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    cur_new = p3("// M.\nmessage M { oneof pick { // f.\n    string a = 1;\n  }\n}")
    found = diff_hits(base, cur_new)
    assert "diff-field-oneof-new" in found and "diff-field-oneof-moved" not in found
    base2 = p3("// M.\nmessage M {\n  // f.\n  string a = 1;\n  oneof pick {\n    // y.\n    string y = 2;\n  }\n}")
    cur2 = p3("// M.\nmessage M {\n  oneof pick {\n    // f.\n    string a = 1;\n    // y.\n    string y = 2;\n  }\n}")
    assert "diff-field-oneof-moved" in diff_hits(base2, cur2)


def test_oneof_member_added_and_removed():
    base = p3("// M.\nmessage M { oneof pick {\n    // y.\n    string y = 2;\n  }\n}")
    added = p3("// M.\nmessage M { oneof pick {\n    // y.\n    string y = 2;\n    // z.\n    string z = 3;\n  }\n}")
    assert {f.rule for f in diff_of(base, added).findings} == {"diff-oneof-member-added"}
    removed = p3("// M.\nmessage M { oneof pick {\n  }\n}")
    assert "diff-oneof-member-removed" in diff_hits(base, removed)


def test_json_name_changed_and_explicit_contract():
    base = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    cur = p3('// M.\nmessage M { // f.\n  string a = 1 [json_name = "alpha"]; }')
    assert "diff-field-json-name-changed" in diff_hits(base, cur)


def test_default_changed_proto2():
    base = p2("// M.\nmessage M { // f.\n  optional int32 a = 1 [default = 1]; }")
    cur = p2("// M.\nmessage M { // f.\n  optional int32 a = 1 [default = 2]; }")
    assert "diff-field-default-changed" in diff_hits(base, cur)
    asserted_default = p2("// M.\nmessage M { // f.\n  optional int32 a = 1 [default = 1]; }")
    no_default = p2("// M.\nmessage M { // f.\n  optional int32 a = 1; }")
    assert "diff-field-default-changed" in diff_hits(asserted_default, no_default)


def test_deprecated_added_is_compatible():
    base = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    cur = p3("// M.\nmessage M { // f.\n  string a = 1 [deprecated = true]; }")
    res = diff_of(base, cur)
    assert {f.rule for f in res.findings} == {"diff-field-deprecated"}
    assert res.compatible == 1 and res.breaking == 0


def test_reserved_number_reused_and_added_field():
    base = p3("// M.\nmessage M {\n  reserved 20 to 30;\n}")
    cur = p3("// M.\nmessage M {\n  // d.\n  string d = 25;\n  reserved 20 to 30;\n}")
    assert "diff-reserved-number-reused" in diff_hits(base, cur)
    added = p3("// M.\nmessage M {\n  // d.\n  string d = 40;\n  reserved 20 to 30;\n}")
    assert {f.rule for f in diff_of(base, added).findings} == {"diff-field-added"}


def test_enum_diff_cases():
    base = p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n  E_B = 2;\n}")
    removed = p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_B = 2;\n}")
    assert {f.rule for f in diff_of(base, removed).findings} == {"diff-enum-value-removed-unreserved"}
    removed_res = p3('// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  reserved 1;\n  reserved "E_A";\n  E_B = 2;\n}')
    assert {f.rule for f in diff_of(base, removed_res).findings} == {"diff-enum-value-removed-reserved"}
    added = p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n  E_B = 2;\n  E_C = 3;\n}")
    assert {f.rule for f in diff_of(base, added).findings} == {"diff-enum-value-added"}
    renamed = p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n  E_Z = 2;\n}")
    assert {f.rule for f in diff_of(base, renamed).findings} == {"diff-enum-value-renamed"}


def test_enum_removed_and_zero_changed():
    base = p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n}\n// M.\nmessage M { // f.\n  string a = 1; }")
    cur = p3("// M.\nmessage M { // f.\n  string a = 1; }")
    assert "diff-enum-removed" in diff_hits(base, cur)
    base_z = p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n}")
    cur_z = p3("// E.\nenum E {\n  E_UNKNOWN = 0;\n}")
    assert "diff-enum-zero-changed" in diff_hits(base_z, cur_z)


def test_service_method_changes():
    def svc(rpc_line: str, extra: str = "") -> str:
        return p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                  f"// S.\nservice TestService {{\n{extra}{rpc_line}\n}}")

    base = svc("  // R.\n  rpc GetA(Req) returns (Resp);")
    assert "diff-service-removed" in diff_hits(base, p3("// Req.\nmessage Req { string name = 1; }"))
    assert "diff-method-removed" in diff_hits(base, svc(""))
    assert "diff-method-streaming-changed" in diff_hits(base, svc("  // R.\n  rpc GetA(Req) returns (stream Resp);"))
    assert "diff-method-deprecated" in diff_hits(base, svc("  // R.\n  rpc GetA(Req) returns (Resp) {\n    option deprecated = true;\n  }"))
    assert "diff-method-added" in diff_hits(svc(""), base)


def test_service_moved_package_and_file_package_change():
    def svc(pkg: str) -> str:
        return p3("// Req.\nmessage Req { string name = 1; }\n// S.\nservice LibraryService {\n  // R.\n  rpc GetA(Req) returns (Req);\n}", pkg=pkg)

    found = diff_hits(svc("acme.v1"), svc("acme.v2"))
    assert "diff-service-moved-package" in found
    assert "diff-package-changed" in found


def test_file_removed_and_symbol_added():
    base = {
        "test.proto": p3("// M.\nmessage M { string a = 1; }"),
        "other.proto": p3("// O.\nmessage O { string o = 1; }"),
    }
    cur = {"test.proto": p3("// M.\nmessage M { string a = 1; }\n// N.\nmessage N { string n = 1; }")}
    res = diff_of(base, cur)
    rules = {f.rule for f in res.findings}
    assert "diff-file-removed" in rules and "diff-symbol-added" in rules
    assert "diff-message-removed" in rules
    assert res.breaking == 2 and res.compatible == 1


def test_syntax_changed_warn():
    base = p2("// M.\nmessage M { optional string a = 1; }")
    cur = p3("// M.\nmessage M { string a = 1; }")
    res = diff_of(base, cur)
    assert "diff-syntax-changed" in {f.rule for f in res.findings}
    assert res.dangerous >= 1


def test_baseline_missing_is_hold():
    bundle = bundle_of(p3("// M.\nmessage M { string a = 1; }"))
    res = diff_bundle(bundle)
    assert not res.has_baseline and res.hold == 1
    assert res.findings[0].rule == "diff-baseline-missing"
    assert res.summary_line().startswith("기준선 없음")


def test_baseline_and_current_parse_errors_are_holds():
    bad = p3("message M { string a = ; }")
    base_err = diff_of(bad, p3("// M.\nmessage M { string a = 1; }"))
    assert base_err.hold == 1 and base_err.findings[0].rule == "diff-baseline-parse-error"
    cur_err = diff_of(p3("// M.\nmessage M { string a = 1; }"), bad)
    assert cur_err.hold == 1 and cur_err.findings[0].rule == "diff-current-parse-error"


def test_classification_and_counts():
    base = p3("// M.\nmessage M {\n  // f.\n  string a = 1;\n  // g.\n  int32 b = 2;\n}")
    cur = p3("// M.\nmessage M {\n  // f.\n  int32 a = 1;\n  // g.\n  int64 b = 2;\n  // h.\n  string c = 3;\n}")
    res = diff_of(base, cur)
    classes = {f.rule: classify(f) for f in res.findings}
    assert classes == {"diff-field-type-breaking": "breaking",
                       "diff-field-type-rollout": "dangerous",
                       "diff-field-added": "compatible"}
    assert (res.breaking, res.dangerous, res.compatible) == (1, 1, 1)


def test_no_baseline_audit_is_hold_even_if_clean():
    res = audit_of(p3("// M.\nmessage M { string a = 1; }"))
    assert res.verdict == "hold" and res.counts["hold"] == 1 and res.score == 100
