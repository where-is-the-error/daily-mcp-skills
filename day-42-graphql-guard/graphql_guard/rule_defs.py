"""The rule catalog — every finding id maps to one entry here.

아이디어 출처(코드 복사 없음):
  · apollographql/skills 의 graphql-schema · graphql-operations · apollo-router demand-control
    — 설명/널러빌리티/페이지네이션/이름 규칙, 작업 이름·변수·조각 규칙, 깊이·비용·별칭 한도
  · amanhammadK/graphql-schema-mcp — 오프라인 SDL 파싱, 호환성 분류(breaking/dangerous/non-breaking),
    리치어빌리티, 목록 배수 기반 깊이·복잡도 추정
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
SEVERITY_KO = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}

AREA_ORDER = ["schema", "design", "op", "cost", "diff", "policy"]
AREA_KO = {
    "schema": "스키마 구조",
    "design": "스키마 설계",
    "op": "작업 문서",
    "cost": "비용·한도",
    "diff": "호환성 변화",
    "policy": "정책",
}


@dataclass(frozen=True)
class RuleDef:
    id: str
    area: str
    severity: str
    title: str
    hint: str
    fixable: bool = False


_RULES: list[RuleDef] = []


def R(rule_id: str, area: str, severity: str, title: str, hint: str, fixable: bool = False) -> None:
    _RULES.append(RuleDef(id=rule_id, area=area, severity=severity, title=title, hint=hint, fixable=fixable))


# --------------------------------------------------------------------------- schema — 구문·타입계
R("schema-parse-error", "schema", BLOCK, "SDL 구문 오류",
  "SDL 을 파싱하지 못했습니다. 괄호·콜론·타입 표기를 고치세요. 하나라도 있으면 스키마 전체를 읽지 않고 멈춥니다.")
R("schema-empty", "schema", BLOCK, "SDL 정의 없음",
  "스키마 파일에 타입 정의가 하나도 없습니다. schema.graphql 에 type Query 를 포함한 SDL 을 넣으세요.")
R("schema-executable-definition", "schema", BLOCK, "스키마 파일에 실행 정의가 섞임",
  "스키마 파일에는 SDL(type·interface·union·enum·input·scalar·directive·schema)만 둡니다. query·fragment 는 operations/ 로 옮기세요.")
R("schema-duplicate-type", "schema", BLOCK, "같은 이름의 타입을 두 번 정의",
  "GraphQL 은 타입 이름이 유일해야 합니다. 두 번째 정의를 지우거나 extend 로 바꾸세요.")
R("schema-duplicate-field", "schema", BLOCK, "같은 타입에 같은 필드를 두 번 정의",
  "필드 이름은 타입 안에서 유일해야 합니다. 하나만 남기세요.")
R("schema-duplicate-arg", "schema", BLOCK, "같은 인자 이름을 두 번 정의",
  "인자 이름은 필드/디렉티브 안에서 유일해야 합니다.")
R("schema-duplicate-directive", "schema", BLOCK, "디렉티브를 두 번 정의",
  "같은 이름의 directive 정의는 하나만 둘 수 있습니다(내장 디렉티브 이름 재정의도 불가).")
R("schema-duplicate-definition", "schema", BLOCK, "schema 정의가 두 번 나옴",
  "schema { ... } 는 파일당 하나만 두고, 나머지는 extend schema 로 쓰세요.")
R("schema-duplicate-root", "schema", BLOCK, "같은 루트 작업을 두 번 지정",
  "query·mutation·subscription 루트는 각각 한 번만 지정할 수 있습니다.")
R("schema-root-missing", "schema", BLOCK, "Query 루트 타입이 없음",
  "스키마에 Query 객체 타입(또는 schema 블록의 query)이 있어야 클라이언트가 쿼리를 보낼 수 있습니다.")
R("schema-root-not-object", "schema", BLOCK, "루트 타입이 객체가 아님",
  "query·mutation·subscription 루트는 OBJECT 타입이어야 합니다(interface·union 불가).")
R("schema-reserved-name", "schema", BLOCK, "예약된 __ 이름 사용",
  "'__' 로 시작하는 타입·필드·인자 이름은 introspection 용으로 예약되어 있습니다. 이름을 바꾸세요.")
R("schema-unknown-type", "schema", BLOCK, "정의에 없는 타입을 가리킴",
  "필드·인자·인터페이스·유니온이 가리키는 타입이 타입 목록에 없습니다. 오타이거나 import 가 빠졌습니다.")
R("schema-unknown-interface", "schema", BLOCK, "implements 대상이 인터페이스가 아님",
  "implements 뒤에는 INTERFACE 로 정의된 타입만 올 수 있습니다.")
R("schema-interface-field-missing", "schema", BLOCK, "인터페이스 필드를 구현하지 않음",
  "implements 한 객체/인터페이스는 인터페이스의 모든 필드를 같은 이름으로 가져야 합니다.")
R("schema-interface-field-type-mismatch", "schema", BLOCK, "인터페이스 필드 타입 불일치",
  "반환 타입은 인터페이스와 같거나 더 좁은(공변) 타입이어야 합니다. null 을 허용하는 쪽으로 바꾸면 안 됩니다.")
R("schema-interface-arg-mismatch", "schema", BLOCK, "인터페이스 인자 불일치",
  "인터페이스 필드의 인자는 이름과 타입이 그대로 있어야 하고, 구현 쪽에 필수 인자를 더할 수 없습니다.")
R("schema-union-non-object", "schema", BLOCK, "유니온 멤버가 객체가 아님",
  "union 멤버는 OBJECT 타입만 될 수 있습니다(interface·union·scalar 불가).")
R("schema-union-duplicate-member", "schema", WARN, "유니온에 같은 멤버를 두 번", "같은 멤버를 한 번만 두세요.")
R("schema-enum-empty", "schema", BLOCK, "enum 값이 없음",
  "enum 은 값이 하나 이상 있어야 합니다.")
R("schema-enum-duplicate", "schema", BLOCK, "enum 값 이름 중복",
  "enum 값 이름은 enum 안에서 유일해야 합니다.")
R("schema-empty-input", "schema", BLOCK, "input 타입에 필드가 없음",
  "input 타입은 필드가 하나 이상 있어야 합니다.")
R("schema-input-field-output-type", "schema", BLOCK, "input 필드에 출력 타입 사용",
  "input 필드에는 scalar·enum·input 타입만 올 수 있습니다(object·interface·union 불가).")
R("schema-output-field-input-type", "schema", BLOCK, "필드 반환 타입에 input 타입 사용",
  "field 의 반환 타입에는 input 타입이 올 수 없습니다(scalar·enum·object·interface·union 만).")
R("schema-arg-not-input-type", "schema", BLOCK, "인자 타입에 input 이 아닌 타입 사용",
  "인자에는 scalar·enum·input 타입만 올 수 있습니다.")
R("schema-deprecated-required", "schema", BLOCK, "필수 인자/필드를 @deprecated 함",
  "기본값 없는 NonNull 인자·input 필드는 @deprecated 할 수 없습니다(클라이언트가 피할 방법이 없음).")
R("schema-extend-unknown-type", "schema", BLOCK, "정의 없는 타입을 extend",
  "extend 는 이미 정의된 타입에만 붙일 수 있습니다. 기준이 되는 정의를 두세요.")
R("schema-extend-kind-mismatch", "schema", BLOCK, "extend 종류가 원래 타입과 다름",
  "type 을 interface 로 extend 하는 식으로 종류를 바꿀 수 없습니다.")
R("schema-directive-unknown", "schema", BLOCK, "정의되지 않은 디렉티브 사용",
  "스키마에서 쓰는 디렉티브는 directive 정의가 있거나 내장(@include·@skip·@deprecated·@specifiedBy·@oneOf)이어야 합니다.")
R("schema-directive-location-invalid", "schema", BLOCK, "디렉티브를 허용 안 된 위치에 사용",
  "directive 정의의 on 목록과 쓰는 위치가 맞지 않습니다. 예: @deprecated 는 FIELD_DEFINITION·ARGUMENT_DEFINITION·INPUT_FIELD_DEFINITION·ENUM_VALUE.")
R("schema-directive-unique", "schema", BLOCK, "반복 불가 디렉티브를 두 번 사용",
  "repeatable 로 선언하지 않은 디렉티브는 한 위치에 한 번만 쓸 수 있습니다.")
R("schema-directive-arg-unknown", "schema", BLOCK, "디렉티브에 없는 인자",
  "directive 정의에 없는 인자를 넘겼습니다. 오타를 고치세요.")
R("schema-directive-arg-missing", "schema", BLOCK, "디렉티브 필수 인자 누락",
  "NonNull 이고 기본값이 없는 디렉티브 인자를 빠뜨렸습니다.")

# --------------------------------------------------------------------------- design — Apollo 스키마 지침
R("design-type-no-description", "design", WARN, "타입에 설명이 없음",
  "타입에 description 을 붙이세요. Apollo graphql-schema: ALWAYS add descriptions to types and fields.")
R("design-field-no-description", "design", WARN, "필드에 설명이 없음",
  "필드에 description 을 붙이세요. 빈 문자열도 없는 것으로 봅니다.")
R("design-input-field-no-description", "design", WARN, "input 필드에 설명이 없음",
  "input 필드에 description 을 붙이세요.")
R("design-enum-value-no-description", "design", NOTE, "enum 값에 설명이 없음",
  "enum 값에도 description 을 붙이면 클라이언트가 뜻을 알 수 있습니다.")
R("design-arg-no-description", "design", NOTE, "인자에 설명이 없음",
  "인자 description 을 붙이면 호출하는 쪽이 헷갈리지 않습니다.")
R("design-list-nullability", "design", WARN, "리스트가 [Type!]! 꼴이 아님",
  "Apollo graphql-schema: ALWAYS use [Type!]! for lists — 빈 목록은 null 대신 [], 항목은 non-null 로.")
R("design-deprecated-no-reason", "design", WARN, "@deprecated 에 reason 이 없음",
  "@deprecated(reason: \"...\") 로 대체 경로나 이유를 적으세요. 자동 수정은 기본 reason 만 넣습니다.",
  fixable=True)
R("design-field-name-style", "design", WARN, "필드 이름이 camelCase 가 아님",
  "GraphQL 필드는 lowerCamelCase 로 씁니다. snake_case·대문자 시작을 고치세요.")
R("design-arg-name-style", "design", WARN, "인자 이름이 camelCase 가 아님",
  "인자 이름은 lowerCamelCase 로 씁니다.")
R("design-input-field-name-style", "design", WARN, "input 필드 이름이 camelCase 가 아님",
  "input 필드 이름은 lowerCamelCase 로 씁니다.")
R("design-type-name-style", "design", WARN, "타입 이름이 PascalCase 가 아님",
  "타입 이름은 UpperCamelCase(PascalCase) 로 씁니다.")
R("design-enum-name-style", "design", WARN, "enum 타입 이름이 PascalCase 가 아님",
  "enum 타입 이름은 UpperCamelCase 로 씁니다. 값 이름이 아니라 타입 이름 규칙입니다.")
R("design-enum-value-style", "design", WARN, "enum 값이 UPPER_SNAKE_CASE 가 아님",
  "enum 값은 UPPER_SNAKE_CASE(예: IN_PROGRESS) 로 씁니다.")
R("design-list-no-pagination", "design", WARN, "목록 필드에 페이지네이션 인자가 없음",
  "끝없이 커질 수 있는 목록에는 first/last/limit 같은 슬라이싱 인자와 기본값을 두세요.")
R("design-connection-no-edges", "design", WARN, "Connection 타입에 edges 가 없음",
  "Relay Connection 규격: *Connection 타입에는 edges: [*Edge!]! 가 있어야 합니다.")
R("design-connection-no-pageinfo", "design", WARN, "Connection 타입에 pageInfo 가 없음",
  "Relay Connection 규격: *Connection 타입에는 pageInfo: PageInfo! 가 있어야 합니다.")
R("design-pageinfo-missing-fields", "design", WARN, "PageInfo 에 필수 필드가 빠짐",
  "PageInfo 에는 hasNextPage·hasPreviousPage·startCursor·endCursor 가 있어야 합니다.")
R("design-id-field-type", "design", WARN, "id 필드가 ID 타입이 아님",
  "Apollo graphql-schema: USE the ID type for identifiers — id 필드는 ID!(또는 ID)로 두세요.")
R("design-mutation-single-input", "design", NOTE, "뮤테이션이 단일 input 인자 패턴이 아님",
  "Apollo graphql-schema: PREFER dedicated input types — mutation(input: XxxInput!) 꼴이 기본형입니다.")
R("design-mutation-return-scalar", "design", NOTE, "뮤테이션 반환이 객체가 아님",
  "뮤테이션은 바뀐 객체(payload)를 돌려주는 것이 기본형입니다. 스칼라만 돌려주면 클라이언트가 다시 읽어야 합니다.")
R("design-unused-type", "design", NOTE, "루트에서 닿지 않는 타입",
  "Query·Mutation·Subscription 에서 필드·인자·인터페이스·유니온을 따라가도 닿지 않습니다. 죽은 타입일 수 있습니다.")

# --------------------------------------------------------------------------- op — 작업 문서 검증
R("op-parse-error", "op", BLOCK, "작업 문서 구문 오류",
  "실행 문서(.graphql)를 파싱하지 못했습니다. 괄호·중괄호·문자열을 고치세요.")
R("op-not-executable-definition", "op", BLOCK, "작업 문서에 실행할 수 없는 정의가 섞임",
  "type·enum·input 같은 SDL 정의는 실행 문서에 올 수 없습니다. 로컬 전용 타입이면 서버 스키마와 분리하세요.")
R("op-field-conflict", "op", BLOCK, "응답 이름이 겹치는 필드가 충돌",
  "같은 응답 이름(alias 포함)으로 다른 필드·다른 인자·다른 타입을 고르면 결과 모양이 정해지지 않습니다. 별칭을 나누거나 고르는 필드를 맞추세요.")
R("op-unknown-root", "op", BLOCK, "이 스키마에 없는 작업 종류",
  "이 스키마에는 mutation/subscription 루트가 없습니다. 해당 작업을 지우거나 스키마에 루트를 추가하세요.")
R("op-anonymous", "op", BLOCK, "이름 없는 작업",
  "Apollo graphql-operations: ALWAYS name your operations. 이름을 붙이면 로그·캐시·성능 추적이 가능합니다.",
  fixable=True)
R("op-duplicate-name", "op", BLOCK, "같은 작업 이름이 두 번",
  "한 문서 안에서 작업 이름은 유일해야 합니다.")
R("op-unknown-field", "op", BLOCK, "스키마에 없는 필드 선택",
  "타입에 정의되지 않은 필드입니다. 오타이거나 스키마 버전이 다릅니다.")
R("op-unknown-arg", "op", BLOCK, "필드에 없는 인자",
  "필드 정의에 없는 인자를 넘겼습니다.")
R("op-missing-required-arg", "op", BLOCK, "필수 인자가 빠짐",
  "NonNull 이고 기본값이 없는 인자를 넘기세요(또는 변수로 받으세요).")
R("op-duplicate-arg", "op", BLOCK, "같은 인자를 두 번",
  "인자 이름은 한 필드 호출에서 유일해야 합니다.")
R("op-leaf-with-selection", "op", BLOCK, "스칼라/enum 필드에 중괄호",
  "리프 필드는 하위 선택을 가질 수 없습니다.")
R("op-composite-without-selection", "op", BLOCK, "객체 필드에 선택 집합이 없음",
  "object·interface·union 필드는 어떤 필드를 받을지 { ... } 로 골라야 합니다.")
R("op-union-direct-field", "op", BLOCK, "유니온에 직접 필드 선택",
  "union 에서는 __typename 외에 직접 필드를 고를 수 없습니다. ... on Type { ... } 으로 좁히세요.")
R("op-unknown-directive", "op", BLOCK, "스키마에 없는 디렉티브",
  "실행 문서에서 쓰는 디렉티브는 스키마에 정의되어 있거나 내장(@include·@skip·@deprecated…)이어야 합니다.")
R("op-directive-location", "op", BLOCK, "디렉티브 위치가 틀림",
  "디렉티브 정의의 on 목록에 이 위치가 없습니다.")
R("op-directive-arg-unknown", "op", BLOCK, "디렉티브에 없는 인자",
  "디렉티브 정의에 없는 인자입니다.")
R("op-directive-arg-missing", "op", BLOCK, "디렉티브 필수 인자 누락",
  "디렉티브의 NonNull 인자를 넘기세요.")
R("op-directive-not-repeatable", "op", BLOCK, "반복 불가 디렉티브를 두 번",
  "repeatable 이 아닌 디렉티브는 같은 위치에 한 번만 쓸 수 있습니다.")
R("op-value-type-mismatch", "op", BLOCK, "인자/입력 값의 타입 불일치",
  "리터럴이 기대한 스칼라·enum·리스트·input 모양과 다릅니다.")
R("op-input-field-unknown", "op", BLOCK, "input 객체에 없는 필드",
  "input 타입 정의에 없는 필드입니다.")
R("op-input-field-required", "op", BLOCK, "input 객체의 필수 필드 누락",
  "input 타입의 NonNull(기본값 없음) 필드를 넘기세요.")
R("op-input-field-duplicate", "op", BLOCK, "input 객체에 같은 필드를 두 번",
  "입력 객체 필드는 유일해야 합니다.")
R("op-duplicate-variable", "op", BLOCK, "같은 변수 이름을 두 번 선언",
  "변수 정의 이름은 작업 안에서 유일해야 합니다.")
R("op-variable-unknown-type", "op", BLOCK, "변수 타입이 스키마에 없음",
  "변수 선언의 타입 이름이 스키마에 없습니다.")
R("op-variable-non-input", "op", BLOCK, "변수 타입이 input 타입이 아님",
  "변수에는 scalar·enum·input 타입만 쓸 수 있습니다.")
R("op-variable-default-mismatch", "op", BLOCK, "변수 기본값 타입 불일치",
  "변수 기본값이 선언한 타입과 맞지 않습니다.")
R("op-variable-undefined", "op", BLOCK, "정의되지 않은 변수를 사용",
  "쓰인 변수를 작업 머리말 ($name: Type) 에 선언하세요.")
R("op-variable-type-mismatch", "op", BLOCK, "변수 타입을 그 자리에 쓸 수 없음",
  "NonNull 자리에 nullable 변수를 쓰거나 리스트/스칼라 모양이 다릅니다. 변수 타입을 맞추거나 기본값을 주세요.")
R("op-variable-unused", "op", BLOCK, "쓰지 않는 변수 선언",
  "선언했는데 쓰지 않는 변수는 GraphQL 검증 오류입니다. 선언을 지우세요.", fixable=True)
R("op-fragment-duplicate", "op", BLOCK, "같은 이름의 fragment 를 두 번",
  "fragment 이름은 한 문서에서 유일해야 합니다.")
R("op-fragment-unknown", "op", BLOCK, "정의되지 않은 fragment 를 펼침",
  "fragment Foo on Type { ... } 정의가 같은 문서에 없습니다.")
R("op-fragment-type-unknown", "op", BLOCK, "fragment 의 on 타입이 스키마에 없음",
  "fragment 를 붙일 타입이 스키마에 없습니다.")
R("op-fragment-not-composite", "op", BLOCK, "fragment 를 붙일 수 없는 타입",
  "fragment 는 object·interface·union 에만 붙일 수 있습니다(scalar·enum·input 불가).")
R("op-fragment-cycle", "op", BLOCK, "fragment 순환",
  "fragment 가 자신을(또는 서로를) 펼쳐 무한 순환이 됩니다.")
R("op-fragment-unused", "op", BLOCK, "쓰지 않는 fragment 정의",
  "어떤 작업에서도 펼치지 않는 fragment 는 GraphQL 검증 오류입니다.", fixable=True)
R("op-fragment-impossible-spread", "op", BLOCK, "이 타입에 펼칠 수 없는 fragment",
  "fragment 의 타입 조건과 현재 타입이 겹치지 않습니다(같은 타입·인터페이스 구현·유니온 멤버 관계가 아님).")
R("op-deprecated-field", "op", WARN, "@deprecated 필드를 사용",
  "곧 사라질 필드입니다. 대체 필드로 옮기세요.")
R("op-deprecated-arg", "op", WARN, "@deprecated 인자를 사용",
  "곧 사라질 인자입니다. 대체 인자로 옮기세요.")
R("op-deprecated-enum", "op", WARN, "@deprecated enum 값을 사용",
  "곧 사라질 enum 값입니다. 대체 값을 쓰세요.")
R("op-operation-name-style", "op", NOTE, "작업 이름이 목적을 나타내지 않음",
  "Apollo graphql-operations: Query GetUser·ListPosts, Mutation CreateUser, Subscription OnMessageReceived 꼴의 PascalCase 이름을 쓰세요.")
R("op-literal-arg", "op", NOTE, "문자열/ID 리터럴을 인자에 직접 씀",
  "Apollo graphql-operations: ALWAYS use variables for dynamic values. 숫자 리터럴(first: 10)은 예외로 둡니다.")

# --------------------------------------------------------------------------- cost — 운영 안전
R("cost-depth-exceeded", "cost", BLOCK, "쿼리 깊이가 정책 한도 초과",
  "선택 중첩이 max_depth 를 넘습니다. fragment 를 펼친 뒤의 깊이입니다(루트 필드 = 1).")
R("cost-complexity-exceeded", "cost", BLOCK, "정적 추정 비용이 정책 한도 초과",
  "목록 배수(리터럴·변수 기본값·default_list_size)를 곱해 누적한 비용이 max_complexity 를 넘습니다.")
R("cost-aliases-exceeded", "cost", BLOCK, "별칭(alias) 수가 정책 한도 초과",
  "별칭으로 같은 요청에서 필드를 대량 반복할 수 있습니다. max_aliases 를 넘습니다.")
R("cost-root-fields-exceeded", "cost", BLOCK, "루트 필드 수가 정책 한도 초과",
  "한 요청의 최상위 필드 수가 max_root_fields 를 넘습니다.")
R("cost-list-limit-exceeded", "cost", BLOCK, "목록 크기 인자가 정책 한도 초과",
  "first/last/limit 값이 max_list_limit 를 넘습니다. 리터럴·변수 기본값으로 확인합니다.", fixable=True)
R("cost-list-limit-invalid", "cost", WARN, "목록 크기 인자가 0 이하",
  "first/last/limit 는 1 이상이어야 합니다. 음수나 0 은 서버 설정에 따라 오류가 됩니다.")
R("cost-introspection", "cost", BLOCK, "introspection 쿼리 (정책이 금지)",
  "Apollo security: Disable Introspection in Production. __schema/__type 는 스키마 전체를 드러냅니다. policy.allow_introspection=true 면 허용됩니다.")
R("cost-deep-list-nesting", "cost", WARN, "목록 안의 목록 (N+1·폭증 위험)",
  "목록 필드 아래에 다시 목록 필드가 있습니다. 배수가 곱해져 비용이 급증하고 리졸버 N+1 이 생기기 쉽습니다.")
R("cost-list-no-slicing-in-query", "cost", WARN, "목록 필드를 슬라이싱 인자 없이 조회",
  "first/last/limit 같은 인자 없이 목록을 요청하면 기본 크기를 서버가 정해야 합니다. 정책 require_slicing=true 일 때.")
R("cost-slicing-variable", "cost", NOTE, "목록 크기를 기본값 없는 변수로 받음",
  "런타임 변수 값은 알 수 없어 default_list_size 로 추정했습니다. 실행 시점의 상한을 서버에서 확인하세요.")
R("cost-alias-overload", "cost", WARN, "같은 필드에 별칭을 반복",
  "한 선택 집합에서 같은 필드를 별칭으로 3회 이상 반복합니다. 별칭 폭주(alias overloading) 공격에 쓰입니다.")

# --------------------------------------------------------------------------- diff — 기준선 대비 호환성
R("diff-baseline-parse-error", "diff", BLOCK, "기준선 스키마 구문 오류",
  "baseline.graphql 을 파싱하지 못해 호환성 비교를 할 수 없습니다.")
R("diff-baseline-missing", "diff", HOLD, "기준선이 없어 호환성 비교를 하지 않음",
  "baseline.graphql 을 두면 이전 스키마 대비 breaking/dangerous/compatible 변화를 계산합니다.")
R("diff-root-changed", "diff", BLOCK, "루트 작업 타입이 바뀜/사라짐",
  "query·mutation·subscription 루트 이름이 바뀌거나 사라지면 모든 클라이언트가 깨집니다.")
R("diff-type-removed", "diff", BLOCK, "타입 삭제",
  "기준선에 있던 타입이 새 스키마에 없습니다. breaking change 입니다.")
R("diff-type-kind-changed", "diff", BLOCK, "타입 종류 변경",
  "object → interface 같은 종류 변경은 클라이언트 선택·검증을 깨뜨립니다.")
R("diff-field-removed", "diff", BLOCK, "필드 삭제",
  "클라이언트가 고르던 필드가 사라졌습니다. 먼저 @deprecated 하고 충분히 기다린 뒤 지우세요.")
R("diff-field-type-changed", "diff", BLOCK, "필드 반환 타입 변경",
  "반환 타입의 이름이나 리스트 모양이 바뀌었습니다. 호환되지 않는 변경입니다.")
R("diff-output-made-nullable", "diff", BLOCK, "필드가 NonNull 에서 nullable 로 바뀜",
  "클라이언트가 null 이 아니라고 가정합니다. 출력은 더 좁은(NonNull 쪽) 방향으로만 안전합니다.")
R("diff-arg-removed", "diff", BLOCK, "인자 삭제",
  "클라이언트가 보내던 인자가 사라졌습니다.")
R("diff-arg-type-changed", "diff", BLOCK, "인자 타입 변경",
  "인자의 이름·리스트 모양·기본 타입이 바뀌었습니다.")
R("diff-arg-made-required", "diff", BLOCK, "인자가 필수가 됨",
  "nullable → NonNull 이고 기본값이 없으면 클라이언트의 기존 호출이 검증에서 실패합니다.")
R("diff-required-arg-added", "diff", BLOCK, "필수 인자가 새로 생김",
  "기본값 없는 NonNull 인자를 추가하면 기존 클라이언트가 모두 깨집니다. nullable 이나 기본값을 주세요.")
R("diff-input-field-removed", "diff", BLOCK, "input 필드 삭제",
  "클라이언트가 보내던 입력 필드가 사라졌습니다.")
R("diff-input-field-type-changed", "diff", BLOCK, "input 필드 타입 변경",
  "입력 타입의 이름·리스트 모양이 바뀌었습니다.")
R("diff-input-field-made-required", "diff", BLOCK, "input 필드가 필수가 됨",
  "nullable → NonNull 이고 기본값이 없으면 기존 입력이 검증에서 실패합니다.")
R("diff-required-input-field-added", "diff", BLOCK, "필수 input 필드가 새로 생김",
  "기본값 없는 NonNull input 필드를 추가하면 기존 클라이언트 입력이 깨집니다.")
R("diff-enum-value-removed", "diff", BLOCK, "enum 값 삭제",
  "클라이언트가 보내거나 처리하던 enum 값이 사라졌습니다.")
R("diff-union-member-removed", "diff", BLOCK, "유니온 멤버 삭제",
  "유니온에서 타입을 빼면 클라이언트의 ... on Type 선택이 깨집니다.")
R("diff-interface-removed", "diff", BLOCK, "인터페이스 구현 제거",
  "implements 에서 인터페이스를 빼면 그 인터페이스로 조회하던 클라이언트가 깨집니다.")
R("diff-directive-removed", "diff", BLOCK, "디렉티브 정의 삭제",
  "스키마/문서에서 쓰던 커스텀 디렉티브가 사라졌습니다.")
R("diff-directive-location-removed", "diff", BLOCK, "디렉티브 허용 위치 삭제",
  "디렉티브를 쓰던 위치가 on 목록에서 빠졌습니다.")
R("diff-enum-value-added", "diff", WARN, "enum 값 추가",
  "호환되지만 exhaustive switch 를 쓰는 클라이언트에겐 위험합니다. 먼저 알리고 추가하세요.")
R("diff-union-member-added", "diff", WARN, "유니온 멤버 추가",
  "호환되지만 클라이언트가 새 멤버를 처리하지 못할 수 있습니다.")
R("diff-default-removed", "diff", WARN, "기본값 삭제",
  "인자/input 필드의 기본값이 사라지면 클라이언트가 보내지 않을 때 값이 달라집니다.")
R("diff-field-deprecated", "diff", NOTE, "필드가 @deprecated 됨",
  "호환은 유지됩니다. 클라이언트를 대체 필드로 옮길 시간을 주세요.")
R("diff-compatible-change", "diff", NOTE, "호환되는 추가/완화",
  "새 타입·필드·인자, 더 좁은 출력 널러빌리티, 더 느슨한 입력 널러빌리티처럼 기존 클라이언트를 깨지 않는 변화입니다.")

# --------------------------------------------------------------------------- policy — 기준 파일
R("policy-parse-error", "policy", BLOCK, "policy.json 을 읽지 못함",
  "policy.json 은 JSON 객체여야 합니다. 문법 오류를 고치세요.")
R("policy-invalid-value", "policy", BLOCK, "정책 값이 잘못됨",
  "한도는 1 이상의 정수, 허용 플래그는 true/false 여야 합니다.")
R("policy-unknown-key", "policy", WARN, "모르는 정책 키",
  "오타일 수 있습니다. 아는 키: max_depth·max_complexity·max_aliases·max_root_fields·max_list_limit·default_list_size·allow_introspection·allow_anonymous_operations·require_slicing.")
R("policy-missing", "policy", NOTE, "policy.json 이 없어 기본값 사용",
  "기본값(max_depth 7 · max_complexity 1000 · max_aliases 20 · max_root_fields 10 · max_list_limit 100 · default_list_size 10 · introspection 금지 · 익명 작업 금지 · 슬라이싱 요구)으로 계산합니다.")
R("policy-default-assumed", "policy", NOTE, "명시하지 않은 정책 값은 기본값",
  "policy.json 에 없는 항목은 기본값으로 계산했고, 결과에도 그 가정이 남습니다.")


RULES: dict[str, RuleDef] = {r.id: r for r in _RULES}
RULE_ORDER: list[str] = [r.id for r in _RULES]


def count_by_severity() -> dict[str, int]:
    out = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    for r in _RULES:
        out[r.severity] = out.get(r.severity, 0) + 1
    return out


def count_by_area() -> dict[str, int]:
    out = {a: 0 for a in AREA_ORDER}
    for r in _RULES:
        out[r.area] = out.get(r.area, 0) + 1
    return out
