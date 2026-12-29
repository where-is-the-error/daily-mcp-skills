"""ProtoJSON JSON Schema · MCP 툴 투영."""

from __future__ import annotations

from helpers import bundle_of, p3
from proto_guard.surface import mcp_tools, message_schema, schema_by_name, surface_summary


SRC = p3('''
// A book.
message Book {
  // The resource name.
  string name = 1;
  // How many pages.
  int32 page_count = 2;
  // Size in bytes.
  int64 size_bytes = 3;
  // Cover image.
  bytes cover_image = 4;
  // Published flag.
  bool published = 5;
  // Score.
  double score = 6;
  // Tags.
  repeated string tags = 7;
  // Labels.
  map<string, int32> labels = 8;
  // State.
  State state = 9;
  // Created time.
  google.protobuf.Timestamp create_time = 10;
  // Reading level.
  oneof level {
    // grade.
    string grade = 11;
    // lexile.
    int32 lexile = 12;
  }
  // Author.
  Author author = 13;
  // Required title.
  string title = 14 [(google.api.field_behavior) = REQUIRED];
}

// E.
enum State {
  // u.
  STATE_UNSPECIFIED = 0;
  // a.
  STATE_ACTIVE = 1;
}

// An author.
message Author {
  // name.
  string name = 1;
  // Books.
  repeated Book books = 2;
}

// Request.
message GetBookRequest {
  // name.
  string name = 1 [(google.api.field_behavior) = REQUIRED];
  // size.
  int32 page_size = 2;
}

// S.
service LibraryService {
  // Gets a book.
  rpc GetBook(GetBookRequest) returns (Book) {
    option (google.api.http) = { get: "/v1/{name=books/*}" };
  }
  // Creates a book.
  rpc CreateBook(GetBookRequest) returns (Book) {
    option (google.api.http) = { post: "/v1/books" body: "book" };
  }
  // Deletes a book.
  rpc DeleteBook(GetBookRequest) returns (google.protobuf.Empty);
  // Streams books.
  rpc StreamBooks(GetBookRequest) returns (stream Book);
}
''')


def model():
    return bundle_of(SRC).model


def test_schema_scalars_and_formats():
    schema = schema_by_name(model(), "Book")
    props = schema["properties"]
    assert props["name"] == {"type": "string", "description": "The resource name."}
    assert props["pageCount"]["type"] == "integer" and props["pageCount"]["format"] == "int32"
    assert props["sizeBytes"] == {"type": "string", "format": "int64", "description": "Size in bytes."}
    assert props["coverImage"] == {"type": "string", "contentEncoding": "base64", "description": "Cover image."}
    assert props["published"]["type"] == "boolean"
    assert props["score"]["type"] == "number"


def test_schema_enum_timestamp_repeated_map_oneof():
    schema = schema_by_name(model(), "Book")
    props = schema["properties"]
    assert props["state"]["enum"] == ["STATE_UNSPECIFIED", "STATE_ACTIVE"]
    assert props["createTime"]["format"] == "date-time"
    assert props["tags"]["type"] == "array" and props["tags"]["items"]["type"] == "string"
    assert props["labels"]["type"] == "object" and props["labels"]["additionalProperties"]["type"] == "integer"
    assert schema["x-proto-oneof"] == {"level": ["grade", "lexile"]}
    assert "grade" in props and "lexile" in props


def test_schema_required_and_additional_properties_false():
    schema = schema_by_name(model(), "Book")
    assert schema["required"] == ["title"]
    assert schema["additionalProperties"] is False


def test_schema_nested_definition_and_cycle():
    schema = schema_by_name(model(), "Book")
    assert schema["properties"]["author"]["$ref"] == "#/$defs/acme.v1.Author"
    author = schema["$defs"]["acme.v1.Author"]
    assert author["properties"]["books"]["items"] == {"$ref": "#/$defs/acme.v1.Book"}
    assert "acme.v1.Book" in schema["$defs"]


def test_schema_by_name_lookup_short_and_fq():
    m = model()
    assert schema_by_name(m, "GetBookRequest")["required"] == ["name"]
    assert schema_by_name(m, "acme.v1.GetBookRequest")["title"] == "acme.v1.GetBookRequest"


def test_mcp_tools_projection_and_annotations():
    tools = {t["name"]: t for t in mcp_tools(model())}
    assert set(tools) == {"get_book", "create_book", "delete_book"}
    assert tools["get_book"]["annotations"]["readOnlyHint"] is True
    assert "destructiveHint" not in tools["get_book"]["annotations"]
    assert tools["delete_book"]["annotations"]["destructiveHint"] is True
    assert "readOnlyHint" not in tools["delete_book"]["annotations"]
    assert tools["create_book"]["annotations"].get("readOnlyHint") is None
    assert tools["get_book"]["description"] == "Gets a book."
    assert tools["get_book"]["inputSchema"]["properties"]["name"]["type"] == "string"
    assert tools["get_book"]["service"] == "acme.v1.LibraryService"


def test_mcp_tools_skip_streaming_and_report_summary():
    summary = surface_summary(model())
    assert summary["tools"] == 3 and summary["streaming_skipped"] == 1
    assert summary["collisions"] == []


def test_message_schema_is_deterministic_json_serializable():
    import json
    a = json.dumps(message_schema(model(), model().messages["acme.v1.Book"]), sort_keys=True)
    b = json.dumps(message_schema(model(), model().messages["acme.v1.Book"]), sort_keys=True)
    assert a == b
    assert '"$defs"' in a


def test_unknown_message_raises():
    import pytest
    with pytest.raises(KeyError):
        schema_by_name(model(), "NoSuch")
