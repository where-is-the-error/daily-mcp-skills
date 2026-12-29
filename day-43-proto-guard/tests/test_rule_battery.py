"""규칙 배터리 — 규칙 157종이 각각 최소 한 번은 실제로 걸리는지 1:1 로 확인한다."""

from __future__ import annotations

import pytest

from helpers import bundle_of, hits, lint_of, p2, p3
from proto_guard.bundle import load_bundle_dir
from proto_guard.diff import diff_bundle
from proto_guard.rule_defs import RULE_ORDER, RULES


def msg(fields: str, name: str = "A", comment: str = "// M.\n", pkg: str = "acme.v1") -> str:
    return p3(f"{comment}message {name} {{\n{fields}\n}}", pkg=pkg)


# ---------------------------------------------------------------------- lint 규칙 (112종)


def _getbook_setup(book_fields: str, req_fields: str, *, book_extra: str = "",
                   req_extra: str = "", method: str = "GetBook",
                   service_extra: str = "") -> str:
    return p3(
        f"// Book.\nmessage Book {{\n{book_fields}\n{book_extra}}}\n\n"
        f"// Request.\nmessage {method}Request {{\n{req_fields}\n{req_extra}}}\n\n"
        f"// Service.\nservice LibraryService {{\n"
        f"  // RPC.\n  rpc {method}({method}Request) returns (Book);\n{service_extra}}}\n"
    )


LINT_CASES: dict[str, object] = {
    # ---- file (15 — file-read-error 는 아래 별도 테스트)
    "parse-error": p3("message A { string a = ; }"),
    "syntax-missing": "package acme.v1;\n// M.\nmessage A { string a = 1; }",
    "syntax-invalid": 'syntax = "proto4";\npackage acme.v1;\n// M.\nmessage A { string a = 1; }',
    "edition-partial": 'edition = "2023";\npackage acme.v1;\n// M.\nmessage A { string a = 1; }',
    "package-missing": 'syntax = "proto3";\n// M.\nmessage A { string a = 1; }',
    "package-style": p3("// M.\nmessage A { string a = 1; }", pkg="Acme.V1"),
    "import-not-found": p3('import "nope/missing.proto";\n// M.\nmessage A { string a = 1; }'),
    "import-duplicate": p3('import "google/protobuf/empty.proto";\nimport "google/protobuf/empty.proto";\n// M.\nmessage A { string a = 1; }'),
    "import-unused": p3('import "google/protobuf/empty.proto";\n// M.\nmessage A { string a = 1; }'),
    "import-cycle": {
        "a.proto": p3('import "b.proto";\n// M.\nmessage A { string a = 1; }'),
        "b.proto": p3('import "a.proto";\n// M.\nmessage B { string b = 1; }'),
    },
    "import-weak": p3('import weak "google/protobuf/empty.proto";\n// M.\nmessage A { google.protobuf.Empty e = 1; }'),
    "file-empty": p3("// nothing"),
    "file-name-style": {"Bad-Name.proto": p3("// M.\nmessage A { string a = 1; }")},
    "duplicate-symbol": p3("// M1.\nmessage A { string a = 1; }\n// M2.\nmessage A { string b = 1; }"),
    "extend-target-unknown": p2("// E.\nextend Missing { optional string x = 100; }"),
    # ---- message (25)
    "message-empty": msg("", name="A"),
    "message-name-style": msg("  string a = 1;", name="bad_name"),
    "message-no-comment": p3("message A { string a = 1; }"),
    "field-name-style": msg("  string badName = 1;"),
    "field-number-invalid": msg("  string a = 19000;"),
    "field-number-reserved": msg("  reserved 5;\n  string a = 5;"),
    "field-name-reserved": msg('  reserved "old";\n  string old = 1;'),
    "field-number-duplicate": msg("  string a = 1;\n  string b = 1;"),
    "field-name-duplicate": msg("  string a = 1;\n  string a = 2;"),
    "field-type-unknown": msg("  Missing a = 1;"),
    "field-type-not-visible": {
        "base.proto": p3("// Base.\nmessage Base { string x = 1; }"),
        "mid.proto": p3('import "base.proto";\n// Mid.\nmessage Mid { string y = 1; }'),
        "top.proto": p3('import "mid.proto";\n// Top.\nmessage Top { acme.v1.Base b = 1; }'),
    },
    "field-map-key-type": msg("  map<double, string> m = 1;"),
    "field-map-in-oneof": msg("  oneof pick {\n    map<string, string> m = 1;\n  }"),
    "field-repeated-in-oneof": msg("  oneof pick {\n    repeated string a = 1;\n  }"),
    "field-required-in-proto3": msg("  required string a = 1;"),
    "field-required-proto2": p2("// M.\nmessage A { required string a = 1; }"),
    "field-default-in-proto3": msg("  int32 a = 1 [default = 1];"),
    "field-default-on-repeated": p2("// M.\nmessage A { repeated int32 a = 1 [default = 1]; }"),
    "field-default-invalid": p2('// M.\nmessage A { optional int32 a = 1 [default = "x"]; }'),
    "field-oneof-name-duplicate": msg("  string a = 1;\n  oneof a {\n    string b = 2;\n  }"),
    "oneof-name-style": msg("  oneof BadName {\n    string a = 1;\n  }"),
    "oneof-empty": msg("  oneof pick {\n  }"),
    "reserved-range-invalid": msg("  reserved 10 to 5;\n  string a = 1;"),
    "reserved-range-overlap": msg("  reserved 1 to 5;\n  reserved 4 to 8;\n  string a = 10;"),
    "group-unsupported": p2("// M.\nmessage A {\n  optional group Foo = 1 {\n    optional string x = 2;\n  }\n}"),
    # ---- enum (13)
    "enum-empty": p3("// E.\nenum E {\n}"),
    "enum-name-style": p3("// E.\nenum bad_enum {\n  BAD_UNSPECIFIED = 0;\n}"),
    "enum-no-comment": p3("enum E {\n  E_UNSPECIFIED = 0;\n}"),
    "enum-value-name-style": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  e_lower = 1;\n}"),
    "enum-zero-missing": p3("// E.\nenum E {\n  E_ONE = 1;\n}"),
    "enum-first-not-zero": p2("// E.\nenum E {\n  E_ONE = 1;\n}"),
    "enum-zero-name": p3("// E.\nenum E {\n  E_UNKNOWN = 0;\n}"),
    "enum-value-prefix": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  ACTIVE = 1;\n}"),
    "enum-value-number-duplicate": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n  E_B = 1;\n}"),
    "enum-value-name-duplicate": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n  E_A = 2;\n}"),
    "enum-value-number-reserved": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  reserved 5;\n  E_A = 5;\n}"),
    "enum-value-name-reserved": p3('// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  reserved "E_OLD";\n  E_OLD = 1;\n}'),
    "enum-allow-alias-unused": p3("// E.\nenum E {\n  option allow_alias = true;\n  E_UNSPECIFIED = 0;\n}"),
    # ---- service (17)
    "service-name-style": p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                             "// S.\nservice bad_service {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
    "service-name-suffix": p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                              "// S.\nservice BadSvc {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
    "service-empty": p3("// S.\nservice EmptyService {\n}"),
    "service-no-comment": p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                             "service TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
    "rpc-name-style": p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                         "// S.\nservice TestService {\n  // R.\n  rpc get_bad(Req) returns (Resp);\n}"),
    "rpc-duplicate-name": p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                             "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n"
                             "  // R2.\n  rpc GetA(Req) returns (Resp);\n}"),
    "rpc-input-unknown": p3("// Resp.\nmessage Resp { string name = 1; }\n// S.\nservice TestService {\n"
                            "  // R.\n  rpc GetA(MissingReq) returns (Resp);\n}"),
    "rpc-output-unknown": p3("// Req.\nmessage Req { string name = 1; }\n// S.\nservice TestService {\n"
                             "  // R.\n  rpc GetA(Req) returns (MissingResp);\n}"),
    "rpc-input-not-message": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n}\n// Resp.\nmessage Resp { string name = 1; }\n"
                                "// S.\nservice TestService {\n  // R.\n  rpc GetA(E) returns (Resp);\n}"),
    "rpc-output-not-message": p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n}\n// Req.\nmessage Req { string name = 1; }\n"
                                 "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (E);\n}"),
    "rpc-request-convention": p3("// Req.\nmessage WrongReq { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                                 "// S.\nservice TestService {\n  // R.\n  rpc GetA(WrongReq) returns (Resp);\n}"),
    "rpc-response-convention": p3("// Req.\nmessage SyncRequest { string name = 1; }\n// Resp.\nmessage WrongResp { string name = 1; }\n"
                                  "// S.\nservice TestService {\n  // R.\n  rpc Sync(SyncRequest) returns (WrongResp);\n}"),
    "rpc-same-input-output": p3("// Req.\nmessage PingRequest { string message = 1; }\n// S.\nservice PingService {\n"
                                "  // R.\n  rpc Ping(PingRequest) returns (PingRequest);\n}"),
    "rpc-comment-missing": p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                              "// S.\nservice TestService {\n  rpc GetA(Req) returns (Resp);\n}"),
    "rpc-no-request-id": p3("// Req.\nmessage CreateARequest { string parent = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                            "// S.\nservice TestService {\n  // R.\n  rpc CreateA(CreateARequest) returns (Resp);\n}"),
    "rpc-http-variable-unknown": p3("// Req.\nmessage GetARequest { string other = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                                    "// S.\nservice TestService {\n  // R.\n  rpc GetA(GetARequest) returns (Resp) {\n"
                                    '    option (google.api.http) = {\n      get: "/v1/{name=x/*}"\n    };\n  }\n}'),
    "rpc-http-body-on-get": p3("// Req.\nmessage GetARequest { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
                               "// S.\nservice TestService {\n  // R.\n  rpc GetA(GetARequest) returns (Resp) {\n"
                               '    option (google.api.http) = {\n      get: "/v1/{name=x/*}"\n      body: "*"\n    };\n  }\n}'),
    # ---- aip (33)
    "aip-package-version-missing": p3("// M.\nmessage A { string a = 1; }", pkg="acme.library"),
    "aip-package-version-minor": p3("// M.\nmessage A { string a = 1; }", pkg="acme.library.v1_2"),
    "aip-resource-name-missing": p3("// Book.\nmessage Book { string title = 1; }\n// Req.\nmessage GetBookRequest { string name = 1; }\n"
                                    "// S.\nservice LibraryService {\n  // R.\n  rpc GetBook(GetBookRequest) returns (Book);\n}"),
    "aip-name-field-type": _getbook_setup("  int32 name = 1;", "  string name = 1;"),
    "aip-get-name-field": _getbook_setup("  string name = 1;", "  string book_name = 1;"),
    "aip-list-request-page-size": p3("// Book.\nmessage Book { string name = 1; }\n// Req.\nmessage ListBooksRequest { string page_token = 1; }\n"
                                     "// Resp.\nmessage ListBooksResponse { repeated Book books = 1; string next_page_token = 2; }\n"
                                     "// S.\nservice LibraryService {\n  // R.\n  rpc ListBooks(ListBooksRequest) returns (ListBooksResponse);\n}"),
    "aip-list-request-page-token": p3("// Book.\nmessage Book { string name = 1; }\n// Req.\nmessage ListBooksRequest { int32 page_size = 1; }\n"
                                      "// Resp.\nmessage ListBooksResponse { repeated Book books = 1; string next_page_token = 2; }\n"
                                      "// S.\nservice LibraryService {\n  // R.\n  rpc ListBooks(ListBooksRequest) returns (ListBooksResponse);\n}"),
    "aip-list-response-next-token": p3("// Book.\nmessage Book { string name = 1; }\n// Req.\nmessage ListBooksRequest { int32 page_size = 1; string page_token = 2; }\n"
                                       "// Resp.\nmessage ListBooksResponse { repeated Book books = 1; }\n"
                                       "// S.\nservice LibraryService {\n  // R.\n  rpc ListBooks(ListBooksRequest) returns (ListBooksResponse);\n}"),
    "aip-list-response-items": p3("// Book.\nmessage Book { string name = 1; }\n// Req.\nmessage ListBooksRequest { int32 page_size = 1; string page_token = 2; }\n"
                                  "// Resp.\nmessage ListBooksResponse { repeated string names = 1; string next_page_token = 2; }\n"
                                  "// S.\nservice LibraryService {\n  // R.\n  rpc ListBooks(ListBooksRequest) returns (ListBooksResponse);\n}"),
    "aip-update-mask-missing": p3("// Book.\nmessage Book { string name = 1; }\n// Req.\nmessage UpdateBookRequest { Book book = 1; }\n"
                                  "// S.\nservice LibraryService {\n  // R.\n  rpc UpdateBook(UpdateBookRequest) returns (Book);\n}"),
    "aip-update-mask-type": p3("// Book.\nmessage Book { string name = 1; }\n// Req.\nmessage UpdateBookRequest { Book book = 1; string update_mask = 2; }\n"
                               "// S.\nservice LibraryService {\n  // R.\n  rpc UpdateBook(UpdateBookRequest) returns (Book);\n}"),
    "aip-request-id-type": msg("  int32 request_id = 1;"),
    "aip-validate-only-type": msg("  string validate_only = 1;"),
    "aip-show-deleted-type": msg("  string show_deleted = 1;"),
    "aip-etag-type": msg("  int32 etag = 1;"),
    "aip-filter-type": msg("  int32 filter = 1;"),
    "aip-order-by-type": msg("  int32 order_by = 1;"),
    "aip-page-size-type": msg("  int64 page_size = 1;"),
    "aip-page-token-type": msg("  int32 page_token = 1;"),
    "aip-timestamp-type": msg("  int64 create_time = 1;"),
    "aip-timestamp-name": msg("  google.protobuf.Timestamp created = 1;"),
    "aip-duration-type": msg("  int32 retain_duration = 1;"),
    "aip-unit-missing": msg("  int64 size = 1;"),
    "aip-unit-suffix-type": msg("  string size_bytes = 1;"),
    "aip-language-code-type": msg("  int32 language_code = 1;"),
    "aip-region-code-type": msg("  int32 region_code = 1;"),
    "aip-currency-code-type": msg("  int32 currency_code = 1;"),
    "aip-secret-output": _getbook_setup("  string name = 1;\n  string password = 2;", "  string name = 1;"),
    "aip-secret-not-input-only": _getbook_setup("  string name = 1;", "  string name = 1;\n  string password = 2;"),
    "aip-state-output-only": p3("// State.\nenum State {\n  STATE_UNSPECIFIED = 0;\n}\n// Book.\nmessage Book { string name = 1; State state = 2; }\n"
                                "// Req.\nmessage GetBookRequest { string name = 1; }\n"
                                "// S.\nservice LibraryService {\n  // R.\n  rpc GetBook(GetBookRequest) returns (Book);\n}"),
    "aip-resource-annotation-missing": _getbook_setup("  string name = 1;", "  string name = 1;"),
    "aip-delete-response": p3("// Book.\nmessage Book { string name = 1; }\n// Resp.\nmessage WrongResponse { string name = 1; }\n"
                              "// Req.\nmessage DeleteBookRequest { string name = 1; }\n"
                              "// S.\nservice LibraryService {\n  // R.\n  rpc DeleteBook(DeleteBookRequest) returns (WrongResponse);\n}"),
    "aip-standard-response-type": p3("// Book.\nmessage Book { string name = 1; }\n// Author.\nmessage Author { string name = 1; }\n// Req.\nmessage GetBookRequest { string name = 1; }\n"
                                     "// S.\nservice LibraryService {\n  // R.\n  rpc GetBook(GetBookRequest) returns (Author);\n}"),
    # ---- json (7)
    "json-name-collision": msg("  string foo_bar = 1;\n  string fooBar = 2;"),
    "json-name-empty": msg('  string a = 1 [json_name = ""];'),
    "json-name-style": msg('  string a = 1 [json_name = "Bad_Name"];'),
    "json-name-redundant": msg('  string hello_world = 1 [json_name = "helloWorld"];'),
    "json-explicit-name-contract": msg('  string a = 1 [json_name = "alpha"];'),
    "json-int64-string": msg("  int64 a = 1;"),
    "json-mcp-tool-name-collision": p3(
        "// Req.\nmessage ThingReq { string name = 1; }\n// Resp.\nmessage ThingResp { string name = 1; }\n"
        "// S1.\nservice ServiceA {\n  // R.\n  rpc GetThing(ThingReq) returns (ThingResp);\n}\n"
        "// S2.\nservice ServiceB {\n  // R.\n  rpc GetThing(ThingReq) returns (ThingResp);\n}"
    ),
}


# ---------------------------------------------------------------------- diff 규칙 (45종)

_M = "// M.\nmessage M {{\n{body}\n}}"


def m3(body: str, pkg: str = "acme.v1") -> str:
    return p3(_M.format(body=body), pkg=pkg)


def m2(body: str, pkg: str = "acme.v1") -> str:
    return p2(_M.format(body=body), pkg=pkg)


_BASE_FIELDS = "  // f.\n  string a = 1;\n  // g.\n  int32 b = 2;"

DIFF_CASES: dict[str, tuple[object, object]] = {
    "diff-baseline-missing": (None, m3(_BASE_FIELDS)),
    "diff-baseline-parse-error": (p3("message M { string a = ; }"), m3(_BASE_FIELDS)),
    "diff-current-parse-error": (m3(_BASE_FIELDS), p3("message M { string a = ; }")),
    "diff-package-changed": (m3(_BASE_FIELDS, pkg="acme.v1"), m3(_BASE_FIELDS, pkg="acme.v2")),
    "diff-syntax-changed": (m2("  optional string a = 1;"), m3("  string a = 1;")),
    "diff-file-removed": ({"test.proto": m3(_BASE_FIELDS), "other.proto": p3("// O.\nmessage O { string o = 1; }")},
                          {"test.proto": m3(_BASE_FIELDS)}),
    "diff-message-removed": (m3(_BASE_FIELDS), p3("// N.\nmessage N { string n = 1; }")),
    "diff-symbol-added": (m3(_BASE_FIELDS), m3(_BASE_FIELDS) + "\n// N.\nmessage N { string n = 1; }\n"),
    "diff-field-removed-unreserved": (m3(_BASE_FIELDS), m3("  // g.\n  int32 b = 2;")),
    "diff-field-removed-reserved": (m3(_BASE_FIELDS), m3('  // g.\n  int32 b = 2;\n  reserved 1;\n  reserved "a";')),
    "diff-field-removed-name-not-reserved": (m3(_BASE_FIELDS), m3("  // g.\n  int32 b = 2;\n  reserved 1;")),
    "diff-field-renamed": (m3(_BASE_FIELDS), m3("  // f.\n  string a2 = 1;\n  // g.\n  int32 b = 2;")),
    "diff-field-number-changed": (m3(_BASE_FIELDS), m3("  // f.\n  string a = 10;\n  // g.\n  int32 b = 2;")),
    "diff-field-number-reused": (m3(_BASE_FIELDS), m3("  // g.\n  int32 b = 2;\n  // h.\n  int32 x = 1;")),
    "diff-field-type-breaking": (m3(_BASE_FIELDS), m3("  // f.\n  int32 a = 1;\n  // g.\n  int32 b = 2;")),
    "diff-field-type-rollout": (m3(_BASE_FIELDS), m3("  // f.\n  string a = 1;\n  // g.\n  int64 b = 2;")),
    "diff-field-cardinality-changed": (m3("  // f.\n  repeated string a = 1;"), m3("  // f.\n  string a = 1;")),
    "diff-field-required-added": (m2("  optional string a = 1;"), m2("  required string a = 1;")),
    "diff-field-required-removed": (m2("  required string a = 1;"), m2("  optional string a = 1;")),
    "diff-field-oneof-moved": (m3("  // f.\n  string a = 1;\n  // g.\n  string x = 2;\n  oneof pick {\n    // h.\n    string y = 3;\n  }"),
                               m3("  // g.\n  string x = 2;\n  oneof pick {\n    // f.\n    string a = 1;\n    // h.\n    string y = 3;\n  }")),
    "diff-field-oneof-new": (m3("  // f.\n  string a = 1;"), m3("  oneof pick {\n    // f.\n    string a = 1;\n  }")),
    "diff-oneof-member-added": (m3("  oneof pick {\n    // h.\n    string y = 3;\n  }"),
                                m3("  oneof pick {\n    // h.\n    string y = 3;\n    // i.\n    string z = 4;\n  }")),
    "diff-oneof-member-removed": (m3("  oneof pick {\n    // h.\n    string y = 3;\n    // i.\n    string z = 4;\n  }"),
                                  m3("  oneof pick {\n    // h.\n    string y = 3;\n  }")),
    "diff-presence-changed": (m3("  // f.\n  string a = 1;"), m3("  // f.\n  optional string a = 1;")),
    "diff-field-json-name-changed": (m3("  // f.\n  string a = 1;"), m3('  // f.\n  string a = 1 [json_name = "alpha"];')),
    "diff-field-default-changed": (m2("  // f.\n  optional int32 a = 1 [default = 1];"), m2("  // f.\n  optional int32 a = 1 [default = 2];")),
    "diff-field-deprecated": (m3("  // f.\n  string a = 1;"), m3("  // f.\n  string a = 1 [deprecated = true];")),
    "diff-field-added": (m3(_BASE_FIELDS), m3(_BASE_FIELDS + "\n  // d.\n  string d = 4;")),
    "diff-field-added-required": (m2("  optional string a = 1;"), m2("  optional string a = 1;\n  required string d = 4;")),
    "diff-reserved-number-reused": (m3("  // f.\n  string a = 1;\n  reserved 20 to 30;"),
                                    m3("  // f.\n  string a = 1;\n  // d.\n  string d = 25;\n  reserved 20 to 30;")),
    "diff-enum-removed": (m3("  // E.\n  enum E {\n    E_UNSPECIFIED = 0;\n  }"), m3("  // f.\n  string a = 1;")),
    "diff-enum-value-removed-unreserved": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n}"),
                                           p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n}")),
    "diff-enum-value-removed-reserved": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n}"),
                                         p3('// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  reserved 1;\n  reserved "E_A";\n}')),
    "diff-enum-number-changed": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n}"),
                                 p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 2;\n}")),
    "diff-enum-value-number-reused": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  reserved 5;\n}"),
                                      p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_X = 5;\n}")),
    "diff-enum-value-added": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n}"),
                              p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n  E_B = 2;\n}")),
    "diff-enum-value-renamed": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_A = 1;\n}"),
                                p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n  E_B = 1;\n}")),
    "diff-enum-zero-changed": (p3("// E.\nenum E {\n  E_UNSPECIFIED = 0;\n}"),
                               p3("// E.\nenum E {\n  E_UNKNOWN = 0;\n}")),
    "diff-service-removed": (
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"),
    ),
    "diff-service-moved-package": (
        p3("// Req.\nmessage Req { string name = 1; }\n// S.\nservice LibraryService {\n  // R.\n  rpc GetA(Req) returns (Req);\n}\n", pkg="acme.v1"),
        p3("// Req.\nmessage Req { string name = 1; }\n// S.\nservice LibraryService {\n  // R.\n  rpc GetA(Req) returns (Req);\n}\n", pkg="acme.v2"),
    ),
    "diff-method-removed": (
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n}"),
    ),
    "diff-method-added": (
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n}"),
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
    ),
    "diff-method-input-changed": (
        p3("// ReqA.\nmessage ReqA { string name = 1; }\n// ReqB.\nmessage ReqB { string name = 1; }\n"
           "// Resp.\nmessage Resp { string name = 1; }\n// S.\nservice TestService {\n  // R.\n  rpc GetA(ReqA) returns (Resp);\n}"),
        p3("// ReqA.\nmessage ReqA { string name = 1; }\n// ReqB.\nmessage ReqB { string name = 1; }\n"
           "// Resp.\nmessage Resp { string name = 1; }\n// S.\nservice TestService {\n  // R.\n  rpc GetA(ReqB) returns (Resp);\n}"),
    ),
    "diff-method-output-changed": (
        p3("// Req.\nmessage Req { string name = 1; }\n// RespA.\nmessage RespA { string name = 1; }\n"
           "// RespB.\nmessage RespB { string name = 1; }\n// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (RespA);\n}"),
        p3("// Req.\nmessage Req { string name = 1; }\n// RespA.\nmessage RespA { string name = 1; }\n"
           "// RespB.\nmessage RespB { string name = 1; }\n// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (RespB);\n}"),
    ),
    "diff-method-streaming-changed": (
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (stream Resp);\n}"),
    ),
    "diff-method-deprecated": (
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp);\n}"),
        p3("// Req.\nmessage Req { string name = 1; }\n// Resp.\nmessage Resp { string name = 1; }\n"
           "// S.\nservice TestService {\n  // R.\n  rpc GetA(Req) returns (Resp) {\n    option deprecated = true;\n  }\n}"),
    ),
}


def _covered() -> set[str]:
    return set(LINT_CASES) | set(DIFF_CASES) | {"file-read-error"}


def test_battery_covers_every_rule_exactly():
    all_rules = set(RULE_ORDER)
    covered = _covered()
    assert covered - all_rules == set(), f"카탈로그에 없는 규칙: {sorted(covered - all_rules)}"
    assert all_rules - covered == set(), f"트리거가 없는 규칙: {sorted(all_rules - covered)}"


@pytest.mark.parametrize("rule", sorted(LINT_CASES))
def test_lint_rule_triggers(rule):
    files = LINT_CASES[rule]
    found = {f.rule for f in lint_of(files)}
    assert rule in found, f"{rule} 가 안 걸림 — 걸린 것: {sorted(found)}"


@pytest.mark.parametrize("rule", sorted(DIFF_CASES))
def test_diff_rule_triggers(rule):
    base, cur = DIFF_CASES[rule]
    bundle = bundle_of(cur, baseline=base) if base is not None else bundle_of(cur)
    found = {f.rule for f in diff_bundle(bundle).findings}
    assert rule in found, f"{rule} 가 안 걸림 — 걸린 것: {sorted(found)}"


def test_file_read_error_triggers(tmp_path):
    root = tmp_path / "bundle"
    (root / "protos").mkdir(parents=True)
    (root / "protos" / "broken.proto").write_bytes(b"\xff\xfe\x00invalid")
    bundle = load_bundle_dir(root)
    found = {f.rule for f in lint_of_from(bundle)}
    assert "file-read-error" in found


def lint_of_from(bundle):
    from proto_guard.lint import lint_bundle
    return lint_bundle(bundle)


def test_rule_catalog_counts_match_defs():
    from proto_guard.rule_defs import RULE_COUNT, count_by_severity
    counts = count_by_severity()
    assert RULE_COUNT == sum(counts.values()) == len(RULE_ORDER)
    assert RULE_COUNT == 157
