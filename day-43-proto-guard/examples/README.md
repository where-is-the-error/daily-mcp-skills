# examples — before / after

가상 도서관 API `acme.library.v1` 의 **v1 기준선**(`baseline/protos/…`)과 고장 난 **v2 초안**(`before/`),
고친 **v2**(`after/`)입니다. 기준선은 before·after 양쪽에 같은 파일로 들어 있습니다.

- `protos/acme/library/v1/library.proto` — `Book` 메시지 · `State` enum
- `protos/acme/library/v1/library_service.proto` — `LibraryService` 와 요청/응답 메시지
- `protos/acme/common/v1/types.proto` — `Money` (import 대상)
- `protos/acme/legacy/v1/legacy.proto` — proto2 `ShelfRecord`

## `before/` — 일부러 심은 것 (0/100 · 보류, 막음 64 · 주의 34 · 참고 31, 규칙 80종)

**기준선 대비 breaking 20 · dangerous 8 · compatible 19**

| 종류 | 심은 것 |
|---|---|
| 기준선 breaking | `title`(2) 삭제 + `edition_count`(2) 재사용 · `isbn` string→int32 · `create_time` Timestamp→int64 · `labels` map 키 변경 · `grade` oneof 밖으로 · `legacy_shelf`(14) reserved 없이 삭제 · `retired_note`(55) 이 `reserved 50 to 60` 재사용 · `State` 0값 변경 · `STATE_ARCHIVED`(3) 삭제 · `STATE_PUBLISHED 2→20` · `STATE_RETIRED = 9`(reserved 재사용) · `ListBooks` server-streaming · `ArchiveBookRequest` 삭제·`ArchiveBook` 입력 `ArchiveRequest` 로 변경 · `legacy.proto` `capacity` required |
| 기준선 dangerous | `page_count` int32→int64 · `tags` repeated→string · `lexile` oneof 안 repeated · existing oneof 에 `format` 추가 · `language_code` string→int32 · `ListBooksResponse.books` repeated Book→repeated string · `UpdateBookRequest.update_mask` FieldMask→string · `STATE_BANNED` 추가 |
| 기준선 compatible | 새 메시지 `Author`·`Shelf`·`GetAuthorRequest`·`GetShelfRequest`·`PingRequest`·`ArchiveRequest` · 새 RPC `GetAuthor`·`GetShelf`·`Ping`·`Ghost`·`Bad`(·중복 `GetBook`) · 새 필드 |
| 구조 막음 | `book_review`: 필드 번호 중복(1) · 이름 중복(`note`) · 번호 19000 · `reserved 5` 에 `pub=5` · `reserved "old"` 에 `old` · 모르는 타입 `UnknownThing` · map 키가 메시지 `book_review` · oneof 안 map · 빈 oneof `empty_pick` · proto3 `default` · `json_name=""` · JSON 이름 충돌 4건(`foo_bar`/`fooBar`, `note`×2) |
| 구조 주의 | `book_review` 이름 스타일 · `ID`·`fooBar` 필드 이름 · `json_name` 스타일/계약 · `updated_time` 이 string(aip-timestamp-type 막음) · `size` 단위 없음 · `region_code`·`currency_code` int32(막음) · `State` `STATE_UNKNOWN = 0` · `STATE_DRAFT_ALIAS = 1` (allow_alias 없음) · `Priority` 값 접두사 없음 · `Author.name` int32(막음) · `Book.api_key` 응답 비밀(막음) · `ListBooksRequest.password` INPUT_ONLY 없음 · `Book.state` OUTPUT_ONLY 없음 |
| 서비스 | `GetBookRequest.name`→`book_name` 으로 HTTP 경로 변수 `{name=...}` 깨짐 · `ListBooks` GET 에 `body: "*"` · `UpdateBookRequest.update_mask`/`request_id`/`validate_only` 타입(막음) · `ArchiveRequest` `etag`·`order_by`·`request_id`·`validate_only` 타입(막음) · `ArchiveBook` 요청 이름 관례 · `Ping` 같은 입출력 · `Ghost` 모르는 입력 · `Bad(State)` 입력이 enum · 중복 `GetBook` · HTTP 경로 변수 없음 2건 · import `duration.proto`·`field_mask.proto` 안 씀 · `acme/missing/v1/missing.proto` 없음(막음) |
| 리소스·AIP | `GetShelf` 응답 `Shelf` 에 `name` 없음 · `GetAuthor` 응답 `Author.name` 이 int32 · `ListBooksResponse` `next_page_token` 없음 · `books` repeated string · `archive` 경로 변수 `{name=...}` 가 `ArchiveRequest` 에 없음 · `Shelf` 에 resource 옵션 없음(참고) |

## `after/` — 고친 것 (100/100 · 통과, 참고 16건만)

**기준선 대비 breaking 0 · dangerous 0 · compatible 14** — 기준선과 호환되는 추가만 합니다.

- 새 필드: `Book.subtitle(18)` · `edition(19)` · `format(20)` · `request_id` 4개 요청(CreateBook 4 · UpdateBook 3 · DeleteBook 2 · ArchiveBook 2)
- 새 메시지·enum: `Author` · `Shelf` · `Format` (모두 resource 옵션·`name` string·0값 `*_UNSPECIFIED`·접두사 준수)
- 새 RPC: `GetAuthor` · `GetShelf` (요청 `string name`, HTTP 경로 변수 존재, `GetX → X` 응답)
- 남는 참고 16건 = 호환 추가 14건(`diff-field-added` 7 · `diff-method-added` 2 · `diff-symbol-added` 5) + `json-int64-string` 2건(`Money.units`·`Book.size_bytes`).

## 자동 수정

`proto-guard fix examples/before --out <새 폴더>` 는 7개를 자동으로 고칩니다:
`oneof empty_pick` 삭제 · `enum State` 에 `option allow_alias = true;` · 지운 `legacy_shelf` → `reserved 14; reserved "legacy_shelf";` ·
지운 `next_page_token` → `reserved 2; reserved "next_page_token";` · 지운 `STATE_ARCHIVED` → `reserved 3; reserved "STATE_ARCHIVED";` ·
안 쓰는 import `duration.proto`·`field_mask.proto` 삭제 → **막음 64→59 · 주의 34→32 · 해결 5종(지적 7건) · 새로 생김(막음·주의) 0 · 호환 참고 2종**.
원본은 바이트 단위로 그대로이고, 바뀐 파일은 2개(`library.proto` · `library_service.proto`)입니다.
