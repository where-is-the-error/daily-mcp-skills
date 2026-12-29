# proto-guard — Protobuf/gRPC 스키마를 배포 전에 읽는 MCP

> **Day 43** · [github/awesome-copilot `protobuf-grpc-api-review`](https://github.com/github/awesome-copilot/tree/main/skills/protobuf-grpc-api-review) × [RustLangLatam/aip-proto](https://github.com/RustLangLatam/aip-proto)

`.proto` 가 **컴파일된다**는 것과 **배포해도 된다**는 것은 다릅니다. 필드 번호 하나를 다른 타입으로 재사용하면
(`string title = 2` → `int32 edition_count = 2`) 옛 로그·큐·저장 데이터가 조용히 깨지고, `name` 필드를
`book_name` 으로 바꾸면 gRPC 경로와 `google.api.http` 의 `{name=...}` 가 같이 깨집니다. `int32` → `int64` 는
와이어가 같아 파싱은 되지만 64비트 값은 32비트 리더에서 잘리고, enum 에 값을 하나 더하면 `switch` 를 빠짐없이
쓴 옛 클라이언트가 죽습니다. 반대로 필드를 지우고 `reserved 14; reserved "legacy_shelf";` 를 남기면
깨끗한 삭제입니다.

proto-guard 는 **protos/** · **baseline/** 한 묶음을 **네트워크·실행 없이** 읽어, proto2·proto3·edition 선언을
직접 파싱해 메시지·enum·서비스 모델을 만들고, 이름 해석(안쪽 스코프부터)과 import 가시성(직접 import + public 사슬),
와이어 분류를 직접 계산합니다. **규칙 157종**으로 점수·판정(통과/주의/보류)을 내고, 기준선 대비 호환성 변화를
**breaking / dangerous / compatible** 로 나누며, 메시지를 **ProtoJSON JSON Schema** 로, RPC 를 **MCP 툴 입력
스키마**로 투영합니다. 뜻이 보존되는 자동 수정 7종만 **새 폴더에** 쓰고 다시 읽어 채점합니다.

```
$ proto-guard check examples/before --limit 6
파일 4 · 메시지 17(필드 75) · enum 2(값 8) · 서비스 1(메서드 12) · 기준선 있음
점수 0/100 · 판정 보류 (막음 64 · 주의 34 · 참고 31 · 확인 0)
기준선 대비: breaking 20 · dangerous 8 · compatible 19
  [diff-field-number-reused] 번호 2: 'title'(string) 삭제 후 'edition_count'(int32) 가 재사용 (protos/acme/library/v1/library.proto · acme.library.v1.Book.title · 줄 24)
  [diff-field-type-breaking] isbn: 타입 string → int32 (와이어 표현이 다름) (… · acme.library.v1.Book.isbn · 줄 30)
  [diff-field-oneof-moved] grade: oneof 'level' 밖으로 이동 (… · acme.library.v1.Book.grade · 줄 54)
  [diff-method-streaming-changed] ListBooks: 스트리밍 unary → server-stream (… · acme.library.v1.LibraryService.ListBooks · 줄 22)
  [diff-reserved-number-reused] 기준선에서 reserved 였던 번호 55 를 새 필드 'retired_note' 이 사용 (… · Book.retired_note · 줄 77)
  [diff-enum-zero-changed] 0 값: 'STATE_UNSPECIFIED' → 'STATE_UNKNOWN' (… · acme.library.v1.State · 줄 86)
  … 나머지는 findings 로 봅니다

$ proto-guard check examples/after
파일 4 · 메시지 15(필드 51) · enum 2(값 7) · 서비스 1(메서드 8) · 기준선 있음
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 16 · 확인 0)
기준선 대비: breaking 0 · dangerous 0 · compatible 14
  [diff-field-added] 새 필드 'subtitle'(번호 18) … [diff-field-added] 새 필드 'request_id'(번호 4) …
  [diff-method-added] 새 RPC GetAuthor · GetShelf … [diff-symbol-added] 새 메시지 Author · Shelf · Format …
```

(점수는 `100 − 막음×25 − 주의×8`, 0 아래로 안 내려갑니다. 막음이나 확인(hold)이 하나라도 있으면 **보류**,
주의만 있으면 **주의**, 아니면 **통과**. `before` 는 막음 64건 → 0/100, `after` 는 참고 16건만 남아 100/100.)

## 원본 2개 (실제 공개 저장소, 2026-12-29 확인)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---:|---|---|
| [github/awesome-copilot — `skills/protobuf-grpc-api-review`](https://github.com/github/awesome-copilot/tree/main/skills/protobuf-grpc-api-review) (`SKILL.md` + 참고 2개: `protobuf-compatibility.md` · `grpc-contract-review.md`) | MIT | 42,525 | 2026-12-25 | **네 호환 축**(이진 와이어 · 이름 기반 형식 ProtoJSON · 소스/생성 API · 동작) · **판정 4종**(Compatible / Rollout-dependent / Breaking / Insufficient context) · 와이어 위험표(`int32↔int64`·`sint32↔sint64`·`fixed32↔sfixed32`·`string↔bytes`·message↔bytes·enum↔int·singular↔repeated·map↔entry) · 필드 번호 재사용·oneof 이동 금지 · 삭제+`reserved` 절차 · ProtoJSON 이름 계약 · gRPC 계약(메서드 경로·입력/출력 타입·스트리밍·상태 코드·재시도·보안 경계) → `diff-*` 46종, `rpc-*` 규칙 대부분, `json-*` 규칙 |
| [RustLangLatam/aip-proto](https://github.com/RustLangLatam/aip-proto) — Agent Skills `aip-audit` · `aip-design` (Google api-linter 340규칙 + 38항목 수동 체크리스트) | MIT | 1 | 2026-11-22 | **AIP 설계 체크리스트**(리소스 `name`·`google.api.resource`·표준 메서드 Get/List/Create/Update/Delete 모양·`page_size`/`page_token`/`next_page_token`·`update_mask` FieldMask·`request_id`·`validate_only`·`etag`·`filter`·`order_by`·`*_time` Timestamp·`*_duration` Duration·단위 접미사·`language_code`/`region_code`/`currency_code`·`INPUT_ONLY` 비밀·`OUTPUT_ONLY` state·패키지 버전 `v1`·버전별 호환) → `aip-*` 33종, `enum-value-prefix`·`enum-zero-name`, `diff` 판정 태도(“모르면 통과로 바꾸지 않는다”) |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(라이선스 표기만). 렉서·파서·이름 해석·diff·JSON Schema 투영·
고치기·보고서를 직접 구현했습니다. 런타임 의존성은 `mcp` 뿐입니다(`pytest`·`grpcio-tools` 는 개발용, `protoc` 대조용).

## 무엇을 재는가 — 규칙 157종 (막음 78 · 주의 52 · 참고 21 · 확인 6)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 파일·패키지·import `file` | 16 | 구문 오류 · syntax 선언 없음(proto2 해석) · edition 부분 검사(확인) · package 누락/스타일 · **import 못 찾음 · 중복 · 안 씀(자동) · 순환** · weak · 빈 파일 · 파일 이름 · **심볼 중복** · extend 대상 없음 |
| 메시지·필드 `message` | 25 | 빈 메시지 · 이름 스타일 · **필드 번호 범위(19000~19999)** · **reserved 번호/이름 충돌** · 번호/이름 중복 · **모르는 타입 · import 로 안 보이는 타입** · **map 키 타입 · oneof 안 map/repeated** · **proto3 required** · proto2 required(주의) · default(proto3·repeated·타입 불일치) · oneof 이름/빈 oneof(자동) · reserved 범위 잘못/겹침 · group 미지원(확인) |
| enum `enum` | 13 | 빈 enum · 이름/값 스타일 · **proto3 0값 없음(자동)** · proto2 첫 값 0 아님 · 0 값이 `*_UNSPECIFIED` 아님 · **ENUM_ 접두사 없음** · **allow_alias 없이 번호 중복(자동)** · 이름 중복 · reserved 충돌 · allow_alias 안 씀 |
| gRPC 서비스 `service` | 17 | 서비스/RPC 이름 스타일 · 빈 서비스 · RPC 이름 중복 · **입출력 타입 없음/메시지 아님** · `<Rpc>Request`/`<Rpc>Response` 관례 · 같은 입출력 · **google.api.http 경로 변수 없음(중첩 `book.name` 포함)** · **GET/DELETE 에 body** · request_id 없음 · 주석 없음 |
| API 설계(AIP) `aip` | 33 | 패키지 버전 없음/minor · **리소스 name 없음/타입 불일치** · Get name · List `page_size`/`page_token`/`next_page_token`/반복 리소스 · `update_mask` 없음/FieldMask 아님 · `request_id`·`validate_only`·`etag`·`filter`·`order_by`·`page_size`·`page_token` 타입 · **`*_time` 이 Timestamp 아님** · Timestamp 이름 · `*_duration` · 단위 없는 수량(`size`·`length`…) · 단위 접미사 타입 · `language_code`/`region_code`/`currency_code` · **비밀 필드가 응답에 · 요청에 INPUT_ONLY 없음** · state OUTPUT_ONLY · 리소스 주석 없음 · Delete 응답 · 표준 응답 타입 |
| ProtoJSON·MCP 표면 `json` | 7 | **JSON 이름 충돌** · json_name 빈 문자열/스타일/중복/계약 · **64비트 정수는 문자열** · **MCP 툴 이름(snake_case) 충돌** |
| 기준선 호환성 `diff` | 46 | 메시지/enum/서비스/메서드 삭제 · **번호 바뀜 · 번호 재사용 · 타입 breaking/rollout · cardinality · required 추가** · **oneof 이동 · 새 oneof · 멤버 삭제** · presence · JSON 이름 · default · deprecated · **reserved 없이 삭제(자동) / 이름만 빠짐(자동) / reserved 번호 재사용** · enum 값 삭제(자동)/번호 변경/이름 변경/추가/0값 변경 · 서비스 패키지 이동 · 메서드 입출력·스트리밍 변경 · 패키지 변경 · syntax 변경 · 기준선 없음(확인) · 기준선/현재 구문 오류(확인) |

자동 수정 7종(뜻이 보존되는 것만): 안 쓰는 import 삭제 · 빈 oneof 삭제 · proto3 enum 0 값 추가 ·
enum allow_alias 추가 · 지운 필드/enum 값의 **번호와 이름을 reserved 로 추가**.

## 실측 — 공개 .proto 583개 (2026-12-29, 원문은 저장소에 넣지 않음)

`tools/corpus_probe.py` 가 내려받은 코퍼스(googleapis 431 · protobuf 113 · grpc-proto 27 · opentelemetry-proto 11 · client_model 1)
**583개 파일**을 그대로 읽었습니다.

| 항목 | 값 |
|---|---|
| 파일 | **583** (파싱 실패 **0**) |
| 메시지 · 필드 | **5,026** · **18,660** |
| enum · 값 | **645** · **3,218** |
| 서비스 · 메서드 | **129** · **1,096** |
| 파싱 속도 | **1.62초 전체 · 2.78ms/파일** |
| lint 속도 | **180ms 전체 · 0.31ms/파일** |
| 심각도 | 막음 **257** · 주의 **3,393** · 참고 **3,031** · 확인 **64** (걸린 규칙 53종) |
| 파일 판정 | 보류(막음) **65** · 보류(확인) **58** · 주의 **313** · 참고만 **59** · **통과 88** |

- 상위 적중: `enum-value-prefix` 2,381 · `json-int64-string` 950 · `message-no-comment` 801 · `rpc-no-request-id` 618 ·
  `message-empty` 312 · `aip-package-version-missing` 229 · **`json-mcp-tool-name-collision` 217** · `enum-zero-name` 172 ·
  `enum-no-comment` 161 · `field-name-style` 90 · `aip-unit-suffix-type` 79 · `aip-timestamp-name` 63 · `edition-partial`(확인) 56.
- **MCP 툴 이름 충돌 217**: 구글 API 여러 서비스·버전(v1/v1beta)을 한 번들에 넣으면 `get_iam_policy`·`list_operations` 처럼
  같은 snake_case 메서드가 겹칩니다 — “모든 서비스를 한 MCP 툴 목록으로 투영하면 이름이 부딪친다”는 실제 신호.
- **실제 스냅샷 diff** (같은 저장소의 두 태그):
  - `opentelemetry-proto v1.4.0 → v1.8.0` (10파일): **breaking 31 · dangerous 4 · compatible 8** —
    profiles proto 재배치로 `period_type 13→5` 같은 번호 변경 11 · 번호 재사용 12 · reserved 없이 삭제 6.
  - `protocolbuffers/protobuf v25.0 → v29.0` (`src` 103→79파일): **breaking 38 · dangerous 84 · compatible 278 · 확인 1** —
    `pb.TestFeatures` 실험 필드 번호 재사용 19 · 타입 변경 13 · presence 변경 73. 기준선 구문 오류 1파일은 건너뛰고 나머지 비교.
  - `prometheus/client_model v0.6.1 → v0.6.3`: 변화 0.

**독립 구현과 대조** (`tools/crosscheck.py`, **`libprotoc 35.1`** = grpcio-tools, FieldDescriptorProto):

- 583개 시도 → protoc 컴파일 **556** · 거부 27(edition UNSTABLE·시험용 proto 등 이 묶음 맥락에서 protoc 이 거부) ·
  컴파일된 556개 중 **우리 파싱 실패 0**.
- 파일별 수치(메시지·필드·enum·enum 값·서비스·메서드) **551/556 일치**. 남은 5파일은 전부 **proto2 `group`** 을 쓰는 파일
  (group 은 의도적으로 `group-unsupported` 확인 hold — 모르는 것은 통과로 바꾸지 않음).
- 필드 단위 비교 **17,425개 중 17,421 일치(99.977%)** — 이름·번호·타입·라벨·oneof·proto3 optional·json_name 전부.
  불일치 4개는 한 파일(`repeated_field_proxy_test.proto`, `edition = "UNSTABLE"`)의 `features.(pb.cpp).repeated_type = PROXY`
  로 protoc 이 타입을 `sfixed32` 로 바꿔 내는 실험 기능.
- 깨진 픽스처: 구문 오류 2개 **2/2** (우리 parse-error ↔ protoc 거부) · 의미 오류 3개(번호 중복·모르는 타입·map 키 메시지)
  **3/3** (우리 막음 ↔ protoc 거부).
- **와이어 행렬 17/17**: `google.protobuf` 동적 메시지로 옛 타입 값을 직렬화해 새 타입으로 파싱 —
  rollout 쌍(`int32→int64`·`uint32→uint64`·`int32→bool`·`sint32↔sint64`·`fixed32↔sfixed32`·`string↔bytes`)
  은 파싱 성공, breaking 쌍(`string→int32`·`int32→fixed32`·`float→double`·`bool→double`·`fixed32→float` 등)은 실패/값 깨짐.

### 예제 before → after (`examples/before` → `examples/after`)

가상 도서관 API(`acme.library.v1`)의 **v1 기준선**과 고장 난 **v2 초안(before)**, 고친 **v2(after)** 입니다.

| | 점수·판정 | 막음/주의/참고/확인 | 걸린 규칙 | 메시지 · 필드 | diff |
|---|---|---|---|---|---|
| **before** | **0/100 · 보류** | 64 / 34 / 31 / 0 | 80종 | 17 메시지 · 75 필드 · 12 RPC | breaking **20** · dangerous 8 · compatible 19 |
| **after** | **100/100 · 통과** | 0 / 0 / 16 / 0 | 4종(참고만) | 15 메시지 · 51 필드 · 8 RPC | breaking **0** · dangerous 0 · compatible 14 |

- before 에 심은 것: `title`(2) 삭제 + `edition_count`(2) 재사용 · `isbn` string→int32 · `page_count` int32→int64 ·
  `tags` repeated→singular · `create_time` Timestamp→int64 · `grade` oneof 밖으로 · `lexile` oneof 안 repeated ·
  existing oneof 에 `format` 추가 · `legacy_shelf`(14) reserved 없이 삭제 · `labels` map 키 string→int32 ·
  `language_code` string→int32 · `retired_note`(55) 이 기준선 `reserved 50 to 60` 재사용 · `api_key` 응답 메시지에 ·
  `State` 0값 `STATE_UNSPECIFIED`→`STATE_UNKNOWN` · `STATE_ARCHIVED`(3) reserved 없이 삭제 · `STATE_PUBLISHED 2→20` ·
  `STATE_RETIRED = 9` (reserved 9 재사용 + allow_alias 없이 별칭 1) · `book_review` 메시지에 번호 중복·19000·reserved 충돌·
  모르는 타입·map 키 메시지·oneof 안 map·빈 oneof·proto3 default·JSON 이름 충돌 4건·`json_name: ""`·`json_name` 스타일·
  64비트 정수·`updated_time` 문자열·단위 없는 `size`·`region_code`/`currency_code` 타입 · `GetBookRequest.name`→`book_name`
  (HTTP 경로 변수 `{name=...}` 깨짐) · `ListBooks` server-streaming + GET 에 body · `ListBooksResponse` `next_page_token`
  삭제·`books` repeated string · `UpdateBookRequest.update_mask`→string·`request_id` int32 · `ArchiveRequest`(잘못된 요청 이름,
  `ArchiveBookRequest` 삭제)·`ArchiveBook` 입력 타입 변경 · `Ghost`(모르는 요청) · `Bad(State)` · 중복 `GetBook` ·
  `Ping` 같은 입출력 · `GetAuthor`(name int32) · `GetShelf`(name 없음) · 쓰지 않는 import 2개 + 없는 import 1개 ·
  `legacy.proto`(proto2) `capacity` optional→required.
- **자동 수정 7건** (`proto-guard fix examples/before --out <새 폴더>`):
  막음 **64 → 59** · 주의 **34 → 32** · 참고 31 → 34 · 해결 **5종(지적 7건)** · **새로 생김(막음·주의) 0** · 호환 참고 2종.
  고친 것: `oneof empty_pick` 삭제 · `enum State` 에 `option allow_alias = true;` · 지운 `legacy_shelf` → `reserved 14; reserved "legacy_shelf";` ·
  지운 `next_page_token` → `reserved 2; reserved "next_page_token";` · 지운 `STATE_ARCHIVED` → `reserved 3; reserved "STATE_ARCHIVED";` ·
  안 쓰는 import `duration.proto`·`field_mask.proto` 삭제. 원본 파일은 바이트 단위로 그대로입니다.
- after 는 기준선과 호환되는 추가만 합니다: `Book.subtitle(18)`·`edition(19)`·`format(20)` · 새 `Author`·`Shelf`·`Format` ·
  `GetAuthor`·`GetShelf` RPC · 요청 4개에 `request_id` 추가 · 모두 깨끗한 AIP 모양.

## 한계 (판정하지 않는 것)

- **아무것도 실행하지 않는다** — `protoc`·`buf`·gRPC 서버·직렬화 런타임을 부르지 않는다(대조는 개발용 `tools/crosscheck.py` 만).
- **동작 계약**(데드라인·취소·재시도/멱등성·상태 코드·인증/인가·스트리밍 수명주기·리소스 한도)은 스키마 밖이라 판정하지 않는다.
- **proto2 `group`** 은 검사하지 않고 `group-unsupported` 확인(hold)으로 남긴다.
- **edition** 은 읽고 일부 규칙만 적용(`edition-partial` 확인). `features.(pb.cpp).repeated_type` 같은 edition 기능 변환은 모른다.
- **기준선이 없으면** 호환성 비교는 `diff-baseline-missing` 확인 — 통과로 바꾸지 않는다. 기준선/현재 파일에 구문 오류가 있으면 그 파일은 건너뛰고 확인.
- **well-known·google/api import** 는 파일이 없어도 이름만 알고(WKT 가상 심볼) 타입 정의는 검사하지 않는다. 화이트리스트 밖 외부 import 는 `import-not-found`.
- 참조만 하는(필드로 안 쓰고 옵션 문자열에만 적은) 타입 사용은 일부 휴리스틱으로 잡는다.
- **AIP 규칙은 Google API 스타일** 기준이라 다른 스타일의 정상 API에도 주의가 붙는다(참고·주의이며 판정은 막음만 보류).
- **MCP 툴 투영**은 정적 스키마 투영이다 — 실제 MCP 서버 등록·호출·권한은 밖에서 확인(`verification_plan`).

## 설치·사용

```bash
pip install -e .            # 런타임 의존성: mcp
pip install -e ".[dev]"     # 테스트: pytest, grpcio-tools(대조용)
```

```bash
proto-guard check examples/before --limit 12      # 점수·판정·걸린 규칙 (exit 0 통과 / 1 주의 / 2 보류)
proto-guard check examples/after --json           # 기계가 읽는 결과
proto-guard check examples/before --diff --surface --plan --grouped
proto-guard lint examples/after --area json       # 기준선 없이 현재 파일만
proto-guard diff examples/before                   # 기준선 대비 (exit 0 / 1 dangerous / 2 breaking)
proto-guard diff old/protos new/protos             # 두 폴더/파일 직접 비교
proto-guard surface examples/after                 # MCP 툴 투영
proto-guard surface examples/after --message Book  # ProtoJSON JSON Schema
proto-guard fix examples/before --out /tmp/fixed   # 자동 수정본을 새 폴더에 쓰고 다시 채점
proto-guard catalog [--area diff] · explain diff-field-number-reused · overview
```

### MCP 서버 (22 툴)

```json
{"mcpServers": {"proto-guard": {
  "command": "python", "args": ["-m", "proto_guard.server"],
  "env": {"PROTO_GUARD_DIR": "/path/to/proto-bundle"}}}}
```

| 툴 | 하는 일 |
|---|---|
| `reset` · `load_bundle` · `load_proto` · `load_baseline` | 묶음 모으기(`protos/**/*.proto` · `baseline/**/*.proto`) 또는 텍스트 한 파일 |
| `list_files` · `list_messages` · `inspect_message` · `list_services` · `inspect_service` · `find_symbol` | 스키마 살펴보기(필드·JSON 이름·옵션·oneof·reserved·HTTP 매핑·심볼 검색) |
| `json_surface` · `mcp_tools` | 메시지 → ProtoJSON JSON Schema / RPC → MCP 툴(이름·설명·입력 스키마·힌트, 스트리밍 제외) |
| `compare_baseline` · `audit` · `findings` | 기준선 대비 diff / 점수·판정·걸린 규칙 / 영역·심각도 필터 |
| `harden_plan` · `write_fixed` · `compare_audits` · `verification_plan` | 자동/사람 몫 / 새 폴더에 쓰고 다시 채점 / 전·후 비교 / 밖에서 확인할 순서 |
| `rule_catalog` · `explain_rule` · `overview` | 규칙 157종 / 규칙 설명 / 무엇을 하고 하지 않는지 |

`PROTO_GUARD_DIR` 을 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다. 원본 덮어쓰기 거부, 원본 안/부모 출력도 거부, 비어 있지 않은 폴더도 거부.

## 테스트

**334 passed** (`pytest`, 약 2.4초): `test_lexer` 16 · `test_parser` 22 · `test_model` 17 · `test_lint` 25 ·
`test_rule_battery` 159(규칙 157종 1:1 트리거 + 카탈로그 검사 + file-read-error) · `test_diff` 43(타입 변화 행렬 포함) ·
`test_surface` 9 · `test_audit_cli` 21 · `test_fix` 6 · `test_examples` 6 · `test_server` 8(in-memory + **stdio 서브프로세스**) · `test_tools` 2.
깨끗한 트리(`git archive`)에서도 같은 수로 통과합니다.

## 파일 구조

```
day-43-proto-guard/
  proto_guard/    errors.py · finding.py · rule_defs.py · lexer.py · ast.py · parser.py · model.py
                  bundle.py · lint.py · diff.py · surface.py · audit.py · fix.py · report.py
                  cli.py · server.py
  examples/       before/ · after/ (protos/ · baseline/) · README.md
  tools/          corpus_probe.py (공개 코퍼스 실측) · crosscheck.py (protoc·동적 메시지 대조)
  tests/          334 tests
  work/           corpus-report.json · crosscheck.json
  reels/          build_reels.py · build_audio.py · verify.py
  reels-day43.mp4 · reels-day43-poster.png · instagram-caption.md
```
