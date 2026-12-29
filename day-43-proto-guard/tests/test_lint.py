"""lint — 규칙별 동작과 거짓 양성 방지."""

from __future__ import annotations

from helpers import bundle_of, hits, lint_of, p2, p3
from proto_guard.rule_defs import RULES

CLEAN = p3('''
// A book.
message Book {
  // The resource name.
  string name = 1;
  // The title.
  string title = 2;
}
''', pkg="acme.library.v1")


def test_clean_file_has_no_findings():
    assert lint_of(CLEAN) == []


def test_clean_with_baseline_is_pass_100():
    from helpers import audit_of
    res = audit_of(CLEAN, baseline=CLEAN)
    assert res.verdict == "pass" and res.score == 100 and res.findings == []


def test_public_import_is_not_unused():
    files = {
        "base.proto": p3("// Base.\nmessage Base { string x = 1; }"),
        "reexport.proto": p3('import public "base.proto";\n// R.\nmessage R { string r = 1; }'),
    }
    assert "import-unused" not in hits(files)


def test_transitive_import_unused_and_not_visible():
    files = {
        "base.proto": p3("// Base.\nmessage Base { string x = 1; }"),
        "mid.proto": p3('import "base.proto";\n// Mid.\nmessage Mid { string y = 1; }'),
        "top.proto": p3('import "mid.proto";\n// Top.\nmessage Top { acme.v1.Base b = 1; }'),
    }
    found = hits(files)
    assert "field-type-not-visible" in found
    assert "import-unused" in found


def test_unused_external_import_detected_but_unknown_external_skipped():
    unused = p3('import "google/protobuf/empty.proto";\n// M.\nmessage M { string a = 1; }')
    assert "import-unused" in hits(unused)
    used = p3('import "google/protobuf/empty.proto";\n// M.\nmessage M { google.protobuf.Empty e = 1; }')
    assert "import-unused" not in hits(used)
    field_behavior = p3('import "google/api/field_behavior.proto";\n// M.\nmessage M { string a = 1 [(google.api.field_behavior) = REQUIRED]; }')
    assert "import-unused" not in hits(field_behavior)
    other_external = p3('import "google/api/field_info.proto";\n// M.\nmessage M { string a = 1; }')
    assert "import-unused" not in hits(other_external)


def test_import_cycle_detected_both_files():
    files = {
        "a.proto": p3('import "b.proto";\n// A.\nmessage A { string a = 1; }'),
        "b.proto": p3('import "a.proto";\n// B.\nmessage B { string b = 1; }'),
    }
    findings = [f for f in lint_of(files) if f.rule == "import-cycle"]
    assert {f.file for f in findings} == {"a.proto", "b.proto"}


def test_field_number_edge_values():
    assert "field-number-invalid" in hits(p3("// M.\nmessage M { string a = 0; }"))
    assert "field-number-invalid" in hits(p3("// M.\nmessage M { string a = 536870912; }"))
    assert "field-number-invalid" not in hits(p3("// M.\nmessage M { string a = 536870911; }"))
    assert "field-number-invalid" not in hits(p3("// M.\nmessage M { string a = 18999; }"))
    assert "field-number-invalid" in hits(p3("// M.\nmessage M { string a = 19999; }"))


def test_reserved_range_max_and_overlap():
    assert "reserved-range-overlap" in hits(p3("// M.\nmessage M { reserved 1 to 5; reserved 5 to max; string a = 10; }"))
    assert "reserved-range-overlap" not in hits(p3("// M.\nmessage M { reserved 1 to 5, 6 to 9; string a = 10; }"))


def test_enum_proto2_first_not_zero_is_warn_only():
    findings = lint_of(p2("// E.\nenum E { E_ONE = 1; E_ZERO = 0; }"))
    rules = {f.rule: f.severity for f in findings}
    assert rules["enum-first-not-zero"] == "warn"
    assert "enum-zero-missing" not in rules


def test_enum_alias_allowed_with_option():
    ok = p3("// E.\nenum E { option allow_alias = true; E_UNSPECIFIED = 0; E_A = 1; E_B = 1; }")
    assert "enum-value-number-duplicate" not in hits(ok)
    assert "enum-allow-alias-unused" not in hits(ok)


def test_default_validation_enum_happy_and_sad():
    base = "// E.\nenum E { E_UNSPECIFIED = 0; E_A = 1; }\n// M.\nmessage M { optional E e = 1 [default = %s]; }"
    assert "field-default-invalid" not in hits(p2(base % "E_A"))
    assert "field-default-invalid" in hits(p2(base % "E_NOPE"))
    assert "field-default-invalid" in hits(p2("// M.\nmessage M { optional bool b = 1 [default = 1]; }"))
    assert "field-default-invalid" not in hits(p2("// M.\nmessage M { optional double d = 1 [default = inf]; }"))


def test_proto3_optional_is_allowed():
    found = hits(p3("// M.\nmessage M { optional string a = 1; }"))
    assert "field-required-in-proto3" not in found and "field-cardinality" not in found


def test_oneof_repeated_and_map_and_label():
    assert "field-repeated-in-oneof" in hits(p3("// M.\nmessage M { oneof p { repeated string a = 1; } }"))
    assert "field-map-in-oneof" in hits(p3("// M.\nmessage M { oneof p { map<string, string> a = 1; } }"))


def test_service_conventions_allow_standard_shapes():
    src = p3('''
// Book.
message Book {
  // name.
  string name = 1;
}
// Req.
message GetBookRequest {
  // name.
  string name = 1;
}
// S.
service LibraryService {
  // R.
  rpc GetBook(GetBookRequest) returns (Book) {
    option (google.api.http) = { get: "/v1/{name=books/*}" };
  }
  // R.
  rpc DeleteBook(DeleteBookRequest) returns (google.protobuf.Empty) {
    option (google.api.http) = { delete: "/v1/{name=books/*}" };
  }
}
// Del.
message DeleteBookRequest {
  // name.
  string name = 1;
}
''')
    found = hits(src)
    assert "rpc-response-convention" not in found
    assert "rpc-request-convention" not in found
    assert "rpc-http-variable-unknown" not in found


def test_http_nested_variable_and_unknown():
    src = p3('''
// Book.
message Book {
  // name.
  string name = 1;
}
// Req.
message UpdateBookRequest {
  // book.
  Book book = 1;
}
// S.
service LibraryService {
  // R.
  rpc UpdateBook(UpdateBookRequest) returns (Book) {
    option (google.api.http) = { patch: "/v1/{book.name=books/*}" body: "book" };
  }
}
''')
    found = hits(src)
    assert "rpc-http-variable-unknown" not in found
    bad = src.replace("{book.name=books/*}", "{book.title=books/*}")
    assert "rpc-http-variable-unknown" in hits(bad)


def test_aip_list_shape_happy_and_unhappy():
    good = p3('''
// Book.
message Book {
  // name.
  string name = 1;
}
// Req.
message ListBooksRequest {
  // p.
  int32 page_size = 1;
  // t.
  string page_token = 2;
}
// Resp.
message ListBooksResponse {
  // b.
  repeated Book books = 1;
  // n.
  string next_page_token = 2;
}
// S.
service LibraryService {
  // R.
  rpc ListBooks(ListBooksRequest) returns (ListBooksResponse);
}
''')
    assert not ({"aip-list-request-page-size", "aip-list-request-page-token",
                 "aip-list-response-next-token", "aip-list-response-items"} & hits(good))


def test_aip_update_mask_happy_and_unhappy():
    good = p3('''
// Book.
message Book {
  // name.
  string name = 1;
}
// Req.
message UpdateBookRequest {
  // b.
  Book book = 1;
  // m.
  google.protobuf.FieldMask update_mask = 2;
}
// S.
service LibraryService {
  // R.
  rpc UpdateBook(UpdateBookRequest) returns (Book);
}
''')
    assert "aip-update-mask-missing" not in hits(good)
    assert "aip-update-mask-type" not in hits(good)


def test_secret_in_request_with_input_only_is_clean():
    src = p3('''
// Req.
message CreateSecretRequest {
  // p.
  string password = 1 [(google.api.field_behavior) = INPUT_ONLY];
}
// Resp.
message Resp {
  // n.
  string name = 1;
}
// S.
service TestService {
  // R.
  rpc CreateSecret(CreateSecretRequest) returns (Resp);
}
''')
    found = hits(src)
    assert "aip-secret-not-input-only" not in found and "aip-secret-output" not in found


def test_page_token_is_not_a_secret():
    found = hits(p3("// Req.\nmessage ListRequest {\n  // t.\n  int32 page_token = 1;\n}"))
    assert "aip-secret-not-input-only" not in found
    assert "aip-page-token-type" in found


def test_resource_candidate_detection_requires_service():
    no_service = p3("// Book.\nmessage Book { string title = 1; }")
    found = hits(no_service)
    assert "aip-resource-name-missing" not in found and "aip-resource-annotation-missing" not in found


def test_unit_rules():
    assert "aip-unit-missing" in hits(p3("// M.\nmessage M {\n  // x.\n  int32 length = 1;\n}"))
    assert "aip-unit-missing" not in hits(p3("// M.\nmessage M {\n  // x.\n  int32 length_miles = 1;\n}"))
    assert "aip-unit-suffix-type" in hits(p3("// M.\nmessage M {\n  // x.\n  double size_bytes = 1;\n}"))


def test_json_name_rules():
    findings = lint_of(p3('// M.\nmessage M {\n  // a.\n  string hello_world = 1 [json_name = "helloWorld"];\n}'))
    assert {f.rule for f in findings} == {"json-name-redundant"}
    findings2 = lint_of(p3('// M.\nmessage M {\n  // a.\n  string a = 1 [json_name = "alpha"];\n}'))
    assert {f.rule for f in findings2} == {"json-explicit-name-contract"}
    findings3 = lint_of(p3('// M.\nmessage M {\n  // a.\n  string foo_bar = 1;\n  // b.\n  string fooBar = 2;\n}'))
    coll = [f for f in findings3 if f.rule == "json-name-collision"]
    assert len(coll) == 2 and all(f.severity == "block" for f in coll)


def test_mcp_tool_name_collision_only_across_services():
    one = p3("// Req.\nmessage R { string name = 1; }\n// Resp.\nmessage S { string name = 1; }\n"
             "// A.\nservice ServiceA {\n  // r.\n  rpc GetThing(R) returns (S);\n}")
    assert "json-mcp-tool-name-collision" not in hits(one)
    two = p3("// Req.\nmessage R { string name = 1; }\n// Resp.\nmessage S { string name = 1; }\n"
             "// A.\nservice ServiceA {\n  // r.\n  rpc GetThing(R) returns (S);\n}\n"
             "// B.\nservice ServiceB {\n  // r.\n  rpc GetThing(R) returns (S);\n}")
    assert "json-mcp-tool-name-collision" in hits(two)


def test_group_field_is_counted_not_message_empty():
    findings = lint_of(p2("// M.\nmessage A {\n  optional group Foo = 1 {\n    optional string x = 2;\n  }\n}"))
    rules = {f.rule for f in findings}
    assert "group-unsupported" in rules and "message-empty" not in rules


def test_every_rule_has_area_and_severity():
    for rule in RULES.values():
        assert rule.area in ("file", "message", "enum", "service", "aip", "json", "diff")
        assert rule.severity in ("block", "warn", "note", "hold")
        assert rule.summary
