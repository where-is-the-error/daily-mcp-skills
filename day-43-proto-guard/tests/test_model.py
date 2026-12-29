"""모델 — 심볼 해석·import 가시성·JSON 이름·와이어 분류."""

from __future__ import annotations

from helpers import bundle_of, p2, p3
from proto_guard.model import FIELD_MASK, TIMESTAMP, to_json_name


def test_fully_qualified_names_nested():
    src = p3("// A.\nmessage A { message B { string x = 1; } enum E { E_UNSPECIFIED = 0; } }")
    m = bundle_of(src).model
    assert "acme.v1.A" in m.messages
    assert "acme.v1.A.B" in m.messages
    assert m.messages["acme.v1.A.B"].fields[0].name == "x"
    assert "acme.v1.A.E" in m.enums
    assert m.messages["acme.v1.A.B"].parent.fq_name == "acme.v1.A"


def test_relative_resolution_prefers_innermost_scope():
    src = p3("""
// Outer.
message Outer {
  // Inner.
  message Target { string x = 1; }
  // Field using local Target.
  Target local = 1;
}
// Top-level Target.
message Target { string y = 1; }
// User.
message User { Target top = 1; }
""")
    model = bundle_of(src).model
    local = model.messages["acme.v1.Outer"].field_by_name("local")
    assert local.resolved_type == "acme.v1.Outer.Target"
    top = model.messages["acme.v1.User"].field_by_name("top")
    assert top.resolved_type == "acme.v1.Target"


def test_leading_dot_is_absolute():
    src = p3("""
// Outer.
message Outer {
  message Target { string x = 1; }
  .acme.v1.Target abs = 1;
}
// Target.
message Target { string y = 1; }
""")
    model = bundle_of(src).model
    fld = model.messages["acme.v1.Outer"].field_by_name("abs")
    assert fld.resolved_type == "acme.v1.Target"


def test_visibility_direct_import_only():
    files = {
        "base.proto": p3("// Base.\nmessage Base { string x = 1; }"),
        "top.proto": p3('import "base.proto";\n// Top.\nmessage Top { Base b = 1; }'),
    }
    model = bundle_of(files).model
    fld = model.messages["acme.v1.Top"].field_by_name("b")
    assert fld.resolved_kind == "message" and fld.visible


def test_visibility_transitive_without_public_is_not_visible():
    files = {
        "base.proto": p3("// Base.\nmessage Base { string x = 1; }"),
        "mid.proto": p3('import "base.proto";\n// Mid.\nmessage Mid { string y = 1; }'),
        "top.proto": p3('import "mid.proto";\n// Top.\nmessage Top { acme.v1.Base b = 1; }'),
    }
    model = bundle_of(files).model
    fld = model.messages["acme.v1.Top"].field_by_name("b")
    assert fld.resolved_kind == "message" and not fld.visible


def test_public_import_chain_is_visible():
    files = {
        "base.proto": p3("// Base.\nmessage Base { string x = 1; }"),
        "mid.proto": p3('import public "base.proto";\n// Mid.\nmessage Mid { string y = 1; }'),
        "top.proto": p3('import "mid.proto";\n// Top.\nmessage Top { Base b = 1; }'),
    }
    model = bundle_of(files).model
    fld = model.messages["acme.v1.Top"].field_by_name("b")
    assert fld.visible


def test_well_known_types_resolve_virtually():
    src = p3("""
// M.
message M {
  google.protobuf.Timestamp t = 1;
  google.protobuf.Duration d = 2;
  google.protobuf.FieldMask mask = 3;
  google.rpc.Status status = 4;
  google.longrunning.Operation op = 5;
  google.protobuf.NullValue null = 6;
}
""")
    model = bundle_of(src).model
    m = model.messages["acme.v1.M"]
    assert m.field_by_name("t").resolved_type == TIMESTAMP and m.field_by_name("t").visible
    assert m.field_by_name("mask").resolved_type == FIELD_MASK
    assert m.field_by_name("null").resolved_kind == "enum"
    assert m.field_by_name("op").resolved_kind == "message"


def test_enum_field_resolution():
    src = p3("// E.\nenum State { STATE_UNSPECIFIED = 0; }\n// M.\nmessage M { State state = 1; }")
    model = bundle_of(src).model
    fld = model.messages["acme.v1.M"].field_by_name("state")
    assert fld.resolved_kind == "enum" and fld.resolved_type == "acme.v1.State"
    assert fld.wire() == "varint"


def test_labels_proto3_proto2_oneof_map():
    src = p3("""
// M.
message M {
  string a = 1;
  optional string b = 2;
  repeated int32 c = 3;
  map<string, int32> d = 4;
  oneof pick {
    string e = 5;
  }
  // deps.
  google.protobuf.Timestamp f = 6;
}
""")
    m = bundle_of(src).model.messages["acme.v1.M"]
    assert m.field_by_name("a").label == "singular"
    b = m.field_by_name("b")
    assert b.label == "optional" and b.explicit_optional
    assert m.field_by_name("c").label == "repeated"
    assert m.field_by_name("d").label == "map" and m.field_by_name("d").is_map
    assert m.field_by_name("e").label == "singular" and m.field_by_name("e").oneof == "pick"
    assert m.field_by_name("d").wire() == "bytes"
    assert m.field_by_name("f").wire() == "bytes"

    p2m = bundle_of(p2("// M.\nmessage M { optional string a = 1; required int32 b = 2; }")).model.messages["acme.v1.M"]
    assert p2m.field_by_name("a").label == "optional" and not p2m.field_by_name("a").explicit_optional
    assert p2m.field_by_name("b").label == "required"


def test_json_name_conversion():
    assert to_json_name("foo_bar") == "fooBar"
    assert to_json_name("foo_bar_baz") == "fooBarBaz"
    assert to_json_name("foo_1_bar") == "foo1Bar"
    assert to_json_name("_foo") == "Foo"
    assert to_json_name("isbn") == "isbn"
    src = p3('// M.\nmessage M { string isbn_13 = 1; string code = 2 [json_name = "alphaCode"]; }')
    m = bundle_of(src).model.messages["acme.v1.M"]
    assert m.field_by_name("isbn_13").json_name == "isbn13"
    assert m.field_by_name("code").json_name == "alphaCode"
    assert m.field_by_name("code").explicit_json_name == "alphaCode"


def test_wire_categories():
    src = p3("""
// M.
message M {
  int32 a = 1; sint32 b = 2; fixed32 c = 3; fixed64 d = 4;
  string e = 5; double f = 6; bool g = 7; bytes h = 8;
}
""")
    m = bundle_of(src).model.messages["acme.v1.M"]
    wires = {name: m.field_by_name(name).wire() for name in "abcdefgh"}
    assert wires == {"a": "varint", "b": "zigzag", "c": "i32", "d": "i64",
                     "e": "bytes", "f": "i64", "g": "varint", "h": "bytes"}


def test_duplicate_symbols_recorded():
    src = p3("// A1.\nmessage A { string x = 1; }\n// A2.\nmessage A { string y = 1; }")
    model = bundle_of(src).model
    assert any(d["fq"] == "acme.v1.A" and d["kind"] == "message" for d in model.duplicates)
    assert len(model.messages["acme.v1.A"].fields) == 1  # 첫 정의 유지


def test_map_key_validation():
    src = p3("// M.\nmessage M { map<int64, string> ok = 1; map<bytes, string> bad = 2; }")
    m = bundle_of(src).model.messages["acme.v1.M"]
    assert m.field_by_name("ok").map_key_valid
    assert not m.field_by_name("bad").map_key_valid


def test_method_resolution_and_kinds():
    src = p3("""
// Req.
message GetARequest { string name = 1; }
// Resp.
message GetAResponse { string name = 1; }
// E.
enum E { E_UNSPECIFIED = 0; }
// S.
service S {
  // R.
  rpc GetA(GetARequest) returns (GetAResponse);
  // R.
  rpc Bad(E) returns (GetAResponse);
  // R.
  rpc Missing(Nope) returns (GetAResponse);
}
""")
    svc = bundle_of(src).model.services["acme.v1.S"]
    m = {x.name: x for x in svc.methods}
    assert m["GetA"].input_fq == "acme.v1.GetARequest" and m["GetA"].output_kind == "message"
    assert m["Bad"].input_kind == "enum"
    assert m["Missing"].input_kind is None


def test_extend_target_recorded():
    src = p2("""
// E.
extend google.protobuf.MethodOptions { optional string tag = 5000; }
// E2.
extend Missing { optional string x = 100; }
""")
    model = bundle_of(src).model
    targets = model.__dict__["extend_targets"]
    assert targets[0]["fq"] == "google.protobuf.MethodOptions" and targets[0]["kind"] == "message"
    assert targets[1]["kind"] is None


def test_method_http_rule_extraction():
    src = p3("""
// Req.
message GetBookRequest { string name = 1; }
// Book.
message Book { string name = 1; }
// S.
service LibraryService {
  // R.
  rpc GetBook(GetBookRequest) returns (Book) {
    option (google.api.http) = {
      get: "/v1/{name=publishers/*/books/*}"
    };
  }
  // R.
  rpc CreateBook(GetBookRequest) returns (Book) {
    option (google.api.http) = { post: "/v1/{parent=x/*}/books" body: "book" };
  }
}
""")
    svc = bundle_of(src).model.services["acme.v1.LibraryService"]
    assert svc.methods[0].http_rule() == ("get", "/v1/{name=publishers/*/books/*}", "")
    assert svc.methods[1].http_rule() == ("post", "/v1/{parent=x/*}/books", "book")


def test_field_behaviors_and_defaults():
    src = p3('// M.\nmessage M { string a = 1 [(google.api.field_behavior) = REQUIRED, (google.api.field_behavior) = INPUT_ONLY]; }')
    fld = bundle_of(src).model.messages["acme.v1.M"].fields[0]
    assert fld.field_behaviors() == ["REQUIRED", "INPUT_ONLY"]
