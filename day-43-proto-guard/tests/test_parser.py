"""파서 — .proto 구문 트리."""

from __future__ import annotations

import pytest

from proto_guard import ast
from proto_guard.errors import ParseError
from proto_guard.parser import parse


def test_syntax_package_imports():
    node = parse('syntax = "proto3";\npackage acme.v1;\nimport "a.proto";\nimport public "b.proto";\nimport weak "c.proto";')
    assert node.syntax == "proto3" and node.package == "acme.v1"
    assert [(i.path, i.modifier) for i in node.imports] == [
        ("a.proto", None), ("b.proto", "public"), ("c.proto", "weak")]


def test_edition():
    node = parse('edition = "2023";\npackage acme.v1;')
    assert node.edition == "2023" and node.syntax is None and node.is_editions


def test_no_syntax_is_proto2():
    node = parse("package acme.v1;")
    assert node.syntax is None and node.is_proto2


def test_options_dotted_parenthesized_aggregate():
    src = '''
syntax = "proto3";
option java_package = "com.acme";
option (google.api.http) = { get: "/v1/{name=books/*}" body: "*" };
option (my.opt).sub = true;
option rep = [1, 2, 3];
'''
    node = parse(src)
    assert [o.name for o in node.options] == [
        "java_package", "(google.api.http)", "(my.opt).sub", "rep"]
    assert node.options[0].value == "com.acme"
    assert isinstance(node.options[1].value, ast.Aggregate)
    assert 'get: "/v1/{name=books/*}"' in node.options[1].value.text
    assert node.options[2].value is True
    assert node.options[3].value == [1, 2, 3]


def test_message_fields_labels_and_options():
    src = '''
syntax = "proto3";
message Book {
  string title = 1 [(google.api.field_behavior) = REQUIRED];
  optional int32 pages = 2 [deprecated = true];
  repeated string tags = 3;
  int32 n = 4 [default = -1, json_name = "num"];
}
'''
    msg = parse(src).messages[0]
    assert [f.name for f in msg.fields] == ["title", "pages", "tags", "n"]
    assert [f.label for f in msg.fields] == [None, "optional", "repeated", None]
    assert msg.fields[0].options[0].name == "(google.api.field_behavior)"
    assert msg.fields[0].options[0].value.name == "REQUIRED"
    assert msg.fields[1].options[0].value is True
    assert msg.fields[3].options[0].value == -1
    assert msg.fields[3].options[1].value == "num"
    assert msg.end_line > msg.line


def test_map_fields():
    msg = parse('syntax = "proto3";\nmessage M { map<string, int32> counts = 1; }').messages[0]
    fld = msg.fields[0]
    assert fld.is_map and fld.map_key == "string" and fld.map_value == "int32"
    assert fld.name == "counts" and fld.number == 1


def test_oneof_and_nested_types():
    src = '''
syntax = "proto3";
message Outer {
  message Inner { string x = 1; }
  enum Kind { KIND_UNSPECIFIED = 0; }
  oneof choice {
    string a = 1;
    int32 b = 2;
  }
  Inner inner = 3;
}
'''
    msg = parse(src).messages[0]
    assert [m.name for m in msg.messages] == ["Inner"]
    assert [e.name for e in msg.enums] == ["Kind"]
    oneof = msg.oneofs[0]
    assert oneof.name == "choice" and [f.name for f in oneof.fields] == ["a", "b"]
    assert oneof.fields[0].in_oneof == "choice"


def test_reserved_ranges_names_and_extensions():
    src = '''
syntax = "proto2";
message M {
  reserved 2, 15, 9 to 11, 40 to max;
  reserved "foo", "bar";
  extensions 100 to 199;
  optional string x = 1;
}
'''
    msg = parse(src).messages[0]
    assert msg.reserved[0].ranges == [(2, 2), (15, 15), (9, 11), (40, None)]
    assert msg.reserved[1].names == ["foo", "bar"]
    assert msg.extensions[0].ranges == [(100, 199)]


def test_enum_values_negative_and_options():
    en = parse('syntax = "proto2";\nenum E { option allow_alias = true; E_UNSPECIFIED = 0; E_NEG = -1 [deprecated = true]; reserved 5, 7 to 9; reserved "OLD"; }').enums[0]
    assert [v.name for v in en.values] == ["E_UNSPECIFIED", "E_NEG"]
    assert [v.number for v in en.values] == [0, -1]
    assert en.values[1].options[0].value is True
    assert en.reserved[0].ranges == [(5, 5), (7, 9)] and en.reserved[1].names == ["OLD"]
    assert en.options[0].name == "allow_alias"


def test_service_rpc_streaming_and_options():
    src = '''
syntax = "proto3";
service S {
  rpc Unary(Req) returns (Resp);
  rpc Client(stream Req) returns (Resp);
  rpc Server(Req) returns (stream Resp);
  rpc Bidi(stream Req) returns (stream Resp) {
    option (google.api.http) = { post: "/v1/b" body: "*" };
    option deprecated = true;
  }
}
'''
    svc = parse(src).services[0]
    modes = [(m.name, m.client_streaming, m.server_streaming) for m in svc.methods]
    assert modes == [("Unary", False, False), ("Client", True, False),
                     ("Server", False, True), ("Bidi", True, True)]
    bidi = svc.methods[3]
    assert bidi.options[0].name == "(google.api.http)"
    assert bidi.options[1].name == "deprecated"


def test_extend_and_group():
    src = '''
syntax = "proto2";
extend google.protobuf.MethodOptions { optional string tag = 5000; }
message M {
  optional group Foo = 1 { optional string x = 2; }
}
'''
    node = parse(src)
    assert node.extends[0].target == "google.protobuf.MethodOptions"
    assert node.extends[0].fields[0].name == "tag"
    assert node.messages[0].groups[0].name == "Foo" and node.messages[0].groups[0].group


def test_comments_attach_to_declarations():
    src = '''
syntax = "proto3";
// Book doc.
message Book {
  // title doc.
  string title = 1;
}
// Service doc.
service LibraryService {
  // RPC doc.
  rpc GetBook(Req) returns (Book);
}
'''
    node = parse(src)
    assert node.messages[0].comment == "Book doc."
    assert node.messages[0].fields[0].comment == "title doc."
    assert node.services[0].comment == "Service doc."
    assert node.services[0].methods[0].comment == "RPC doc."


def test_string_concatenation_and_qualified_type_refs():
    src = '''
syntax = "proto3";
message M {
  .google.protobuf.Timestamp t = 1;
  acme.common.v1.Money m = 2;
  option java_package = "a" "b";
}
'''
    msg = parse(src).messages[0]
    assert msg.fields[0].type_str == ".google.protobuf.Timestamp"
    assert msg.fields[1].type_str == "acme.common.v1.Money"
    assert msg.options[0].value == "ab"


def test_empty_statements_are_allowed():
    node = parse('syntax = "proto3";\n;\nmessage M { ; string a = 1; ; }\n;')
    assert len(node.messages[0].fields) == 1


@pytest.mark.parametrize("src", [
    "message M { string a = ; }",
    "message M { string a = 1 }",
    'syntax = "proto3"',
    "message { }",
    "enum E { A }",
    "service S { rpc GetA(Req) returns; }",
    "message M { oneof { string a = 1; } }",
])
def test_parse_errors_raise(src):
    with pytest.raises(ParseError):
        parse(src)


def test_parse_error_line_position():
    with pytest.raises(ParseError) as exc:
        parse('syntax = "proto3";\nmessage M {\n  string a = ;\n}')
    assert exc.value.line == 3
