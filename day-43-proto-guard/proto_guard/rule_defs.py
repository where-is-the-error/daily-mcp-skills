"""규칙 카탈로그 — proto-guard 가 재는 것 전부.

영역(area): file(파일·패키지·import) · message(메시지·필드) · enum · service(gRPC)
          · aip(설계) · json(ProtoJSON·MCP 표면) · diff(기준선 호환성).

심각도: block(막음 −25) · warn(주의 −8) · note(참고 0) · hold(확인 — 판정 보류).
`fixable=True` 는 뜻이 보존되는 자동 수정이 있는 규칙.
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK = "block"
WARN = "warn"
NOTE = "note"
HOLD = "hold"
SEVERITIES = (BLOCK, WARN, NOTE, HOLD)

AREA_ORDER = ("file", "message", "enum", "service", "aip", "json", "diff")
AREA_LABEL = {
    "file": "파일·패키지·import",
    "message": "메시지·필드",
    "enum": "enum",
    "service": "gRPC 서비스",
    "aip": "API 설계(AIP)",
    "json": "ProtoJSON·MCP 표면",
    "diff": "기준선 호환성",
}

# (id, area, severity, summary, fixable)
_DEFS: list[tuple[str, str, str, str, bool]] = [
    # ------------------------------------------------------------------ file (16)
    ("file-read-error", "file", HOLD, "파일을 UTF-8 텍스트로 읽지 못함", False),
    ("parse-error", "file", BLOCK, "구문 오류 — 이 파일의 나머지는 판정하지 않음", False),
    ("syntax-missing", "file", WARN, "syntax/edition 선언 없음 — proto2 로 해석", False),
    ("syntax-invalid", "file", BLOCK, "syntax 값이 proto2/proto3 가 아님", False),
    ("edition-partial", "file", HOLD, "edition 문법 파일 — 일부 규칙만 적용", False),
    ("package-missing", "file", WARN, "package 선언 없음 — 심볼이 전역에 놓임", False),
    ("package-style", "file", WARN, "package 이름이 소문자 점 표기 아님", False),
    ("import-not-found", "file", BLOCK, "import 한 .proto 가 묶음에 없음", False),
    ("import-duplicate", "file", WARN, "같은 import 중복", False),
    ("import-unused", "file", WARN, "이 파일에서 쓰지 않는 import", True),
    ("import-cycle", "file", BLOCK, "import 순환", False),
    ("import-weak", "file", NOTE, "weak import — 거의 쓰지 않는 문법", False),
    ("file-empty", "file", BLOCK, "선언이 없는 빈 .proto 파일", False),
    ("file-name-style", "file", WARN, "파일 이름이 lower_snake_case.proto 아님", False),
    ("duplicate-symbol", "file", BLOCK, "같은 전체 이름의 메시지·enum·서비스 중복", False),
    ("extend-target-unknown", "file", BLOCK, "extend 대상 타입을 찾을 수 없음", False),
    # ------------------------------------------------------------------ message (25)
    ("message-empty", "message", NOTE, "필드가 없는 메시지", False),
    ("message-name-style", "message", WARN, "메시지 이름이 UpperCamelCase 아님", False),
    ("message-no-comment", "message", NOTE, "메시지에 설명 주석 없음", False),
    ("field-name-style", "message", WARN, "필드 이름이 lower_snake_case 아님", False),
    ("field-number-invalid", "message", BLOCK, "필드 번호가 1~536,870,911 밖이거나 예약 구간 19000~19999", False),
    ("field-number-reserved", "message", BLOCK, "필드 번호가 이 메시지의 reserved 범위 안", False),
    ("field-name-reserved", "message", BLOCK, "필드 이름이 이 메시지의 reserved 이름", False),
    ("field-number-duplicate", "message", BLOCK, "같은 메시지에 필드 번호 중복", False),
    ("field-name-duplicate", "message", BLOCK, "같은 메시지에 필드 이름 중복", False),
    ("field-type-unknown", "message", BLOCK, "알 수 없는 필드 타입", False),
    ("field-type-not-visible", "message", BLOCK, "타입은 있지만 import 로 보이지 않음", False),
    ("field-map-key-type", "message", BLOCK, "map 키 타입이 허용 밖 (정수·bool·string 만)", False),
    ("field-map-in-oneof", "message", BLOCK, "oneof 안의 map 필드", False),
    ("field-repeated-in-oneof", "message", BLOCK, "oneof 안의 repeated 필드", False),
    ("field-required-in-proto3", "message", BLOCK, "proto3 에 required 필드", False),
    ("field-required-proto2", "message", WARN, "proto2 required 필드 — 새 작성자가 못 채움", False),
    ("field-default-in-proto3", "message", BLOCK, "proto3 에 default 옵션", False),
    ("field-default-on-repeated", "message", BLOCK, "repeated 필드에 default 옵션", False),
    ("field-default-invalid", "message", WARN, "default 값이 필드 타입과 맞지 않음", False),
    ("field-oneof-name-duplicate", "message", BLOCK, "oneof 이름이 중복이거나 필드 이름과 겹침", False),
    ("oneof-name-style", "message", WARN, "oneof 이름이 lower_snake_case 아님", False),
    ("oneof-empty", "message", BLOCK, "필드가 없는 oneof", True),
    ("reserved-range-invalid", "message", BLOCK, "reserved 범위 시작>끝 또는 0 이하", False),
    ("reserved-range-overlap", "message", WARN, "reserved 범위가 겹침", False),
    ("group-unsupported", "message", HOLD, "proto2 group 문법은 검사하지 않음", False),
    # ------------------------------------------------------------------ enum (13)
    ("enum-empty", "enum", BLOCK, "값이 없는 enum", False),
    ("enum-name-style", "enum", WARN, "enum 이름이 UpperCamelCase 아님", False),
    ("enum-no-comment", "enum", NOTE, "enum 에 설명 주석 없음", False),
    ("enum-value-name-style", "enum", WARN, "enum 값 이름이 UPPER_SNAKE_CASE 아님", False),
    ("enum-zero-missing", "enum", BLOCK, "proto3 enum 첫 값이 0 이 아님", True),
    ("enum-first-not-zero", "enum", WARN, "proto2 enum 첫 값이 0 이 아님", False),
    ("enum-zero-name", "enum", WARN, "0 값 이름이 *_UNSPECIFIED 아님", False),
    ("enum-value-prefix", "enum", WARN, "enum 값 이름이 ENUM 이름 접두사로 시작하지 않음", False),
    ("enum-value-number-duplicate", "enum", BLOCK, "allow_alias 없이 enum 값 번호 중복", True),
    ("enum-value-name-duplicate", "enum", BLOCK, "enum 값 이름 중복", False),
    ("enum-value-number-reserved", "enum", BLOCK, "enum 값 번호가 reserved 범위 안", False),
    ("enum-value-name-reserved", "enum", BLOCK, "enum 값 이름이 reserved 이름", False),
    ("enum-allow-alias-unused", "enum", NOTE, "allow_alias 가 켜졌는데 실제 alias 가 없음", False),
    # ------------------------------------------------------------------ service (17)
    ("service-name-style", "service", WARN, "서비스 이름이 UpperCamelCase 아님", False),
    ("service-name-suffix", "service", NOTE, "서비스 이름이 Service 로 끝나지 않음", False),
    ("service-empty", "service", WARN, "메서드가 없는 서비스", False),
    ("service-no-comment", "service", NOTE, "서비스에 설명 주석 없음", False),
    ("rpc-name-style", "service", WARN, "RPC 이름이 UpperCamelCase 아님", False),
    ("rpc-duplicate-name", "service", BLOCK, "같은 서비스에 RPC 이름 중복", False),
    ("rpc-input-unknown", "service", BLOCK, "RPC 입력 타입을 찾을 수 없음", False),
    ("rpc-output-unknown", "service", BLOCK, "RPC 출력 타입을 찾을 수 없음", False),
    ("rpc-input-not-message", "service", BLOCK, "RPC 입력 타입이 메시지가 아님", False),
    ("rpc-output-not-message", "service", BLOCK, "RPC 출력 타입이 메시지가 아님", False),
    ("rpc-request-convention", "service", WARN, "입력 타입 이름이 <Rpc>Request 가 아님", False),
    ("rpc-response-convention", "service", WARN, "출력 타입 이름이 <Rpc>Response·Empty·Operation·리소스가 아님", False),
    ("rpc-same-input-output", "service", WARN, "입력과 출력이 같은 메시지", False),
    ("rpc-comment-missing", "service", NOTE, "RPC 에 설명 주석 없음", False),
    ("rpc-no-request-id", "service", NOTE, "상태를 바꾸는 RPC 의 요청에 request_id 없음", False),
    ("rpc-http-variable-unknown", "service", BLOCK, "google.api.http 경로 변수가 요청 메시지에 없음", False),
    ("rpc-http-body-on-get", "service", BLOCK, "GET/DELETE 매핑에 body 가 있음", False),
    # ------------------------------------------------------------------ aip (30)
    ("aip-package-version-missing", "aip", WARN, "package 끝에 버전(v1·v1beta1) 없음", False),
    ("aip-package-version-minor", "aip", WARN, "package 버전에 minor/patch 가 붙음 (v1.2)", False),
    ("aip-resource-name-missing", "aip", WARN, "리소스 후보 메시지에 name 필드 없음", False),
    ("aip-name-field-type", "aip", BLOCK, "리소스 name 필드가 string 이 아님", False),
    ("aip-get-name-field", "aip", WARN, "Get 요청에 string name 필드 없음", False),
    ("aip-list-request-page-size", "aip", WARN, "List 요청에 page_size 없음", False),
    ("aip-list-request-page-token", "aip", WARN, "List 요청에 page_token 없음", False),
    ("aip-list-response-next-token", "aip", WARN, "List 응답에 next_page_token 없음", False),
    ("aip-list-response-items", "aip", WARN, "List 응답에 반복 리소스 필드 없음", False),
    ("aip-update-mask-missing", "aip", WARN, "Update 요청에 update_mask 없음", False),
    ("aip-update-mask-type", "aip", BLOCK, "update_mask 가 google.protobuf.FieldMask 가 아님", False),
    ("aip-request-id-type", "aip", BLOCK, "request_id 가 string 이 아님", False),
    ("aip-validate-only-type", "aip", BLOCK, "validate_only 가 bool 이 아님", False),
    ("aip-show-deleted-type", "aip", BLOCK, "show_deleted 가 bool 이 아님", False),
    ("aip-etag-type", "aip", BLOCK, "etag 가 string 이 아님", False),
    ("aip-filter-type", "aip", BLOCK, "filter 가 string 이 아님", False),
    ("aip-order-by-type", "aip", BLOCK, "order_by 가 string 이 아님", False),
    ("aip-page-size-type", "aip", BLOCK, "page_size 가 int32 가 아님", False),
    ("aip-page-token-type", "aip", BLOCK, "page_token·next_page_token 이 string 이 아님", False),
    ("aip-timestamp-type", "aip", BLOCK, "*_time 필드가 google.protobuf.Timestamp 가 아님", False),
    ("aip-timestamp-name", "aip", NOTE, "Timestamp 필드 이름이 *_time 이 아님", False),
    ("aip-duration-type", "aip", WARN, "*_duration 필드가 google.protobuf.Duration 이 아님", False),
    ("aip-unit-missing", "aip", WARN, "단위 없는 수량 필드 (size·length·weight 등)", False),
    ("aip-unit-suffix-type", "aip", WARN, "*_bytes·*_miles 등 단위 접미사 필드가 정수가 아님", False),
    ("aip-language-code-type", "aip", BLOCK, "language_code 가 string 이 아님", False),
    ("aip-region-code-type", "aip", BLOCK, "region_code 가 string 이 아님", False),
    ("aip-currency-code-type", "aip", BLOCK, "currency_code 가 string 이 아님", False),
    ("aip-secret-output", "aip", BLOCK, "응답·리소스 메시지에 비밀 같은 필드(password·api_key…)가 있음", False),
    ("aip-secret-not-input-only", "aip", WARN, "요청의 비밀 필드에 INPUT_ONLY 표시가 없음", False),
    ("aip-state-output-only", "aip", WARN, "리소스 state 필드에 OUTPUT_ONLY 표시가 없음", False),
    ("aip-resource-annotation-missing", "aip", NOTE, "리소스 후보에 google.api.resource 옵션 없음", False),
    ("aip-delete-response", "aip", WARN, "Delete 응답이 Empty·리소스·Operation 이 아님", False),
    ("aip-standard-response-type", "aip", WARN, "Get/Create/Update 응답 타입이 메서드의 리소스와 다름", False),
    # ------------------------------------------------------------------ json (7)
    ("json-name-collision", "json", BLOCK, "두 필드의 JSON 이름이 같음", False),
    ("json-name-empty", "json", BLOCK, "json_name 옵션이 빈 문자열", False),
    ("json-name-style", "json", WARN, "명시한 json_name 이 lowerCamelCase 가 아님", False),
    ("json-name-redundant", "json", NOTE, "명시한 json_name 이 기본값과 같음", False),
    ("json-explicit-name-contract", "json", WARN, "명시 json_name 이 기본과 달라 이름 기반 계약이 됨", False),
    ("json-int64-string", "json", NOTE, "64비트 정수 필드는 ProtoJSON·MCP 에서 문자열", False),
    ("json-mcp-tool-name-collision", "json", BLOCK, "MCP 툴 이름(snake_case)이 서로 충돌", False),
    # ------------------------------------------------------------------ diff (44)
    ("diff-baseline-missing", "diff", HOLD, "기준선 없음 — 호환성 비교를 하지 않고 보류", False),
    ("diff-baseline-parse-error", "diff", HOLD, "기준선에 구문 오류 — 호환성 비교 보류", False),
    ("diff-current-parse-error", "diff", HOLD, "현재 파일에 구문 오류 — 이 파일의 비교 보류", False),
    ("diff-package-changed", "diff", BLOCK, "같은 파일의 package 가 바뀜 (gRPC 경로·심볼 전체 이동)", False),
    ("diff-syntax-changed", "diff", WARN, "syntax 가 proto2↔proto3 로 바뀜", False),
    ("diff-file-removed", "diff", BLOCK, "기준선의 .proto 파일이 사라짐", False),
    ("diff-message-removed", "diff", BLOCK, "메시지가 사라짐", False),
    ("diff-symbol-added", "diff", NOTE, "새 메시지·enum·서비스 (호환 추가)", False),
    ("diff-field-removed-unreserved", "diff", BLOCK, "필드를 지우고 번호를 reserved 하지 않음", True),
    ("diff-field-removed-reserved", "diff", NOTE, "필드 삭제 + 번호·이름 reserved (호환)", False),
    ("diff-field-removed-name-not-reserved", "diff", WARN, "필드 번호는 reserved 했지만 이름은 안 함", True),
    ("diff-field-renamed", "diff", WARN, "같은 번호·타입인데 필드 이름이 바뀜 (JSON·소스 이름 변경)", False),
    ("diff-field-number-changed", "diff", BLOCK, "필드 번호가 바뀜", False),
    ("diff-field-number-reused", "diff", BLOCK, "지운 필드 번호를 다른 타입의 새 필드가 재사용", False),
    ("diff-field-type-breaking", "diff", BLOCK, "필드 타입이 와이어 표현이 다른 타입으로 바뀜", False),
    ("diff-field-type-rollout", "diff", WARN, "필드 타입이 같은 와이어 계열이지만 값 범위·의미가 바뀜 (rollout 필요)", False),
    ("diff-field-cardinality-changed", "diff", WARN, "singular↔repeated·map 등 cardinality 가 바뀜", False),
    ("diff-field-required-added", "diff", BLOCK, "기존 필드가 required 가 됨", False),
    ("diff-field-required-removed", "diff", NOTE, "required 가 optional 로 완화됨 (호환)", False),
    ("diff-field-oneof-moved", "diff", BLOCK, "oneof 로/밖으로 필드 이동", False),
    ("diff-field-oneof-new", "diff", WARN, "명시적 presence 필드를 새 oneof 로 이동", False),
    ("diff-oneof-member-added", "diff", WARN, "기존 oneof 에 멤버 추가 (옛 클라이언트가 지울 수 있음)", False),
    ("diff-oneof-member-removed", "diff", BLOCK, "oneof 멤버 삭제", False),
    ("diff-presence-changed", "diff", WARN, "implicit ↔ explicit optional presence 변경", False),
    ("diff-field-json-name-changed", "diff", WARN, "필드의 JSON 이름이 바뀜", False),
    ("diff-field-default-changed", "diff", BLOCK, "proto2 명시적 default 값이 바뀜", False),
    ("diff-field-deprecated", "diff", NOTE, "필드 deprecated 표시 추가 (호환)", False),
    ("diff-field-added", "diff", NOTE, "새 필드 추가 (호환)", False),
    ("diff-field-added-required", "diff", BLOCK, "새 필드가 required", False),
    ("diff-reserved-number-reused", "diff", BLOCK, "기준선의 reserved 번호를 새 필드가 사용", False),
    ("diff-enum-removed", "diff", BLOCK, "enum 이 사라짐", False),
    ("diff-enum-value-removed-unreserved", "diff", BLOCK, "enum 값을 지우고 번호를 reserved 하지 않음", True),
    ("diff-enum-value-removed-reserved", "diff", NOTE, "enum 값 삭제 + 번호 reserved (호환)", False),
    ("diff-enum-number-changed", "diff", BLOCK, "enum 값 번호가 바뀜", False),
    ("diff-enum-value-number-reused", "diff", BLOCK, "기준선 enum 의 reserved 번호를 새 값이 사용", False),
    ("diff-enum-value-added", "diff", WARN, "enum 값 추가 (exhaustive switch 가 깨질 수 있음)", False),
    ("diff-enum-value-renamed", "diff", WARN, "enum 값 이름이 바뀜 (JSON·소스 이름 계약)", False),
    ("diff-enum-zero-changed", "diff", BLOCK, "enum 의 0 값이 바뀜/사라짐", False),
    ("diff-service-removed", "diff", BLOCK, "서비스가 사라짐", False),
    ("diff-service-moved-package", "diff", BLOCK, "서비스가 다른 package 로 이동 (gRPC 경로 변경)", False),
    ("diff-method-removed", "diff", BLOCK, "RPC 메서드가 사라짐", False),
    ("diff-method-added", "diff", NOTE, "새 RPC 메서드 (호환 추가)", False),
    ("diff-method-input-changed", "diff", BLOCK, "RPC 입력 타입이 바뀜", False),
    ("diff-method-output-changed", "diff", BLOCK, "RPC 출력 타입이 바뀜", False),
    ("diff-method-streaming-changed", "diff", BLOCK, "RPC 스트리밍 모드가 바뀜", False),
    ("diff-method-deprecated", "diff", NOTE, "RPC deprecated 표시 추가 (호환)", False),
]


@dataclass(frozen=True)
class RuleDef:
    id: str
    area: str
    severity: str
    summary: str
    fixable: bool = False


RULES: dict[str, RuleDef] = {}
for _id, _area, _sev, _summary, _fixable in _DEFS:
    if _id in RULES:
        raise ValueError(f"중복 규칙 id: {_id}")
    RULES[_id] = RuleDef(_id, _area, _sev, _summary, _fixable)

RULE_ORDER = tuple(r.id for r in RULES.values())
RULE_COUNT = len(RULES)


def area_rules(area: str) -> list[RuleDef]:
    return [r for r in RULES.values() if r.area == area]


def count_by_severity() -> dict[str, int]:
    out = {sev: 0 for sev in SEVERITIES}
    for rule in RULES.values():
        out[rule.severity] += 1
    return out
