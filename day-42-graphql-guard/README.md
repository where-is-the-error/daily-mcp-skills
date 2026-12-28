# graphql-guard — GraphQL 스키마·쿼리 문서를 배포 전에 읽는 MCP

> **Day 42** · [apollographql/skills](https://github.com/apollographql/skills) (`graphql-schema` · `graphql-operations` · `apollo-router/references/demand-control.md`) × [amanhammadK/graphql-schema-mcp](https://github.com/amanhammadK/graphql-schema-mcp)

GraphQL 은 **스키마가 맞는 것**과 **쿼리가 안전한 것**이 다릅니다. 스키마에 `type Query { users: [User!]! }` 가
있다고 통과시키면, 누군가는 `users(first: 999999) { posts(first: 50) { comments(first: 50) { author { posts(first: 50) { … } } } } }`
한 줄로 비용 **640,206,359,793** 을 만듭니다(깊이 15 · 목록 4단). 별칭 14개로 같은 필드를 반복하면 한 요청이
14요청이 되고, `__schema` 한 줄이 스키마 전체를 드러냅니다. 반대로 스키마 쪽에서는 `String! → String` 같은
변경 하나가 기존 클라이언트를 전부 깨뜨립니다 — `User.posts(first: Int = 10)` 에서 기본값을 빼기만 해도
`Query.user` 에 `locale: String!` 을 더하기만 해도 기존 호출이 검증에서 죽습니다.

graphql-guard 는 **schema.graphql · operations/**/*.graphql · baseline.graphql · policy.json** 한 묶음을
**네트워크·실행 없이** 읽어, SDL 과 실행 문서를 직접 파싱·검증하고, 깊이·정적 비용·별칭·목록 한도·introspection 을
계산하고, 기준선 스키마와의 **breaking / dangerous / compatible** 변화를 분류하고, **규칙 137종**으로 점수·판정
(통과/주의/보류)을 냅니다. 뜻이 보존되는 자동 수정만 **새 폴더에** 쓰고 다시 읽어 채점합니다.

```
$ graphql-guard check examples/before --limit 8
스키마: 타입 24 (객체 17 · 인터페이스 1 · 유니온 1 · enum 2 · input 2 · 스칼라 1) · 필드 68 · 인자 18 · 오퍼레이션 파일 9개 · 오퍼레이션 9개(파싱 9) · 기준선 있음 · 정책 max_depth 7 · max_complexity 1000 · max_aliases 12 · max_root_fields 8 · max_list_limit 100 · default_list_size 10 · introspection 금지 · 익명 작업 금지 · 슬라이싱 요구
점수 0/100 · 판정 보류 (막음 47 · 주의 40 · 참고 21 · 확인 0)
  [cost-aliases-exceeded] 별칭 14개 > max_aliases 12 (aliasSpam.graphql · op AliasSpam · 줄 1)
  [cost-complexity-exceeded] 정적 추정 비용 640206359793 > max_complexity 1000 (feed.graphql · op Feed · 줄 1)
  [cost-depth-exceeded] 깊이 15 > max_depth 7 (feed.graphql · op Feed · 줄 1)
  [cost-introspection] Query.__schema — introspection 쿼리 (정책이 금지: allow_introspection=false) (introspect.graphql · op IntrospectionQuery · 줄 2)
  [cost-list-limit-exceeded] Query.feed(first: 999999) > max_list_limit 100 (feed.graphql · op Feed · 줄 1)
  [cost-root-fields-exceeded] 루트 필드 14개 > max_root_fields 8 (aliasSpam.graphql · op AliasSpam · 줄 1)
  [diff-arg-made-required] User.posts(first) 가 필수가 되었습니다: nullable → NonNull (Int → Int!) (기본값 없음) (schema.graphql · 줄 62)
  [diff-arg-removed] User.posts(after) 인자 삭제 (schema.graphql · 줄 62)
  … 나머지 100건은 findings 로 봅니다
기준선 대비: breaking 17 · dangerous 1 · compatible 9

$ graphql-guard check examples/after
점수 100/100 · 판정 통과 (막음 0 · 주의 0 · 참고 9 · 확인 0)
  [diff-compatible-change] User.avatarUrl 필드 추가: String
  … 기준선 대비 breaking 0 · dangerous 0 · compatible 9
```

(점수는 `100 − 막음×25 − 주의×8`, 0 아래로 안 내려갑니다. 막음이나 확인(hold)이 하나라도 있으면 **보류**,
주의만 있으면 **주의**, 아니면 **통과**. `before` 는 막음 47건이라 0/100 입니다.)

## 원본 2개 (실제 공개 저장소, 2026-12-28 확인)

| 원본 | 라이선스 | ★ | 최근 푸시 | 가져온 설계 |
|---|---|---:|---|---|
| [apollographql/skills](https://github.com/apollographql/skills) — `graphql-schema` · `graphql-operations` · `apollo-router/references/demand-control.md` | MIT | 146 | 2026-12-23 | **스키마 지침**(타입·필드 설명, `[Type!]!` 리스트 널러빌리티, `ID!` 식별자, Connection/PageInfo 규격, 끝없는 목록의 페이지네이션, 단일 `input` 뮤테이션, deprecated 에 reason, 호환성 있는 진화) · **오퍼레이션 지침**(모든 작업 이름, 변수 사용, fragment 재사용, 쓰는 필드만) · **demand control**(정적 추정 비용: 필드 1 + 리스트 배수, `first/last` 슬라이싱 인자, `list_size 10 · max 1000`, measure→enforce) · **security**(운영 introspection 금지, depth 5–7/7–10 한도) → `design-*` 21종의 대부분, `cost-*` 11종, `op-anonymous`·`op-operation-name-style`·`op-literal-arg`, `policy` 기본값 |
| [amanhammadK/graphql-schema-mcp](https://github.com/amanhammadK/graphql-schema-mcp) (MCP 서버, Python) | MIT | 0 | 2026-12-15 | **오프라인 SDL 파서·문서 파서**(표준 라이브러리만으로 SDL·query 를 직접 읽는다) · **스키마 diff 분류**(BREAKING/DANGEROUS/NON_BREAKING, 출력은 공변·입력은 반공변 호환성 검사) · **리치어빌리티**(루트에서 닿지 않는 타입) · **깊이·복잡도 추정**(목록 배수, fragment 펼침, 순환 fragment 탐지) → lexer/parser/schema 모델, `diff-*` 26종, `design-unused-type`, `metrics.py`(깊이·비용·순환 보호) |

두 원본의 **코드는 한 줄도 복사하지 않았습니다**(라이선스 표기만). 렉서·SDL/실행 문서 파서·검증기·메트릭·diff·고치기·보고서를
직접 구현했습니다. 런타임 의존성은 `mcp` 뿐입니다(`pytest`·`graphql-core` 는 개발용, `graphql-core` 는 대조용).

## 무엇을 재는가 — 규칙 137종 (막음 96 · 주의 28 · 참고 12 · 확인 1)

| 영역 | 규칙 수 | 예 |
|---|---:|---|
| 스키마 구조 `schema` | 33 | SDL 구문 오류 · 빈 스키마 · **스키마 파일에 query 가 섞임** · 중복 타입/필드/인자/디렉티브/schema 정의 · 같은 루트 두 번 · Query 루트 없음/객체 아님 · 예약 `__` 이름 · 정의 없는 타입/인터페이스 · 인터페이스 필드 누락·타입 불일치(공변)·인자 불일치 · 유니온 비객체/중복 멤버 · 빈 enum/input · **input↔output 타입 오용** · **기본값 없는 필수 인자/input 필드에 `@deprecated`(거부)** · 없는 타입 extend·종류 다른 extend · 모르는/위치 틀린/중복 디렉티브·인자 |
| 스키마 설계 `design` | 21 | 타입·필드·input 필드 설명 없음 · enum 값/인자 설명(참고) · **`[Type!]!` 널러빌리티** · `@deprecated` reason 없음(자동) · 필드/인자/input 필드/타입/enum 이름 규칙 · enum 값 `UPPER_SNAKE_CASE` · **페이지네이션 없는 목록** · Connection `edges`/`pageInfo` · PageInfo 필수 필드 · `id` 가 `ID!` 아님 · 뮤테이션 단일 `input`·객체 반환(참고) · 루트에서 닿지 않는 타입(참고) |
| 작업 문서 `op` | 41 | 구문 오류 · **작업 문서에 SDL 정의 섞임** · 응답 이름 충돌(병합) · 없는 루트(구독 등) · 이름 없는 작업(자동) · 작업 이름 중복 · 없는 필드/인자 · 필수 인자 누락 · 인자 중복 · 리프에 선택·복합에 선택 없음·유니온 직접 필드 · 모르는/위치 틀린/반복 불가 디렉티브·인자 · 값 타입 불일치·input 필드 없음/필수 누락/중복 · 변수 중복/없는 타입/비 input 타입/기본값 불일치/정의 안 됨/타입 불일치/**안 쓰는 변수(자동)** · fragment 중복/없음/타입 없음/비복합/순환/**안 쓰는 fragment(자동)**/펼칠 수 없음 · **`@deprecated` 필드·인자·enum 사용(주의)** · 작업 이름 규칙·문자열/ID 리터럴(참고) |
| 비용·한도 `cost` | 11 | **깊이 > max_depth** · **정적 비용 > max_complexity** · **별칭 > max_aliases** · **루트 필드 > max_root_fields** · **목록 크기 > max_list_limit**(자동 깎기) · 0 이하 목록 크기 · **introspection 금지** · **목록 안의 목록** · 슬라이싱 인자 없는 목록 · 기본값 없는 변수 슬라이싱(참고) · 같은 필드 별칭 3회 이상(폭주) |
| 호환성 변화 `diff` | 26 | 타입/필드/인자/input 필드/union 멤버/enum 값/인터페이스/디렉티브 삭제 · 타입 종류 변경 · 필드 타입 변경 · **NonNull → nullable(출력)** · 인자 nullable → NonNull(기본값 없으면 막음, 있으면 호환) · **필수 인자/input 필드 추가** · 기본값 삭제/변경(주의) · enum 값/union 멤버 추가(주의) · deprecated 추가(참고) · 호환되는 추가·완화(참고, 출력 공변·입력 반공변) · 루트 변경 · 기준선 없음(확인) · 기준선 구문 오류 |
| 정책 `policy` | 5 | policy.json 구문 오류 · 값 범위/형식 오류 · 모르는 키(주의) · 정책 파일 없음(참고) · 명시 안 한 항목 기본값 가정(참고) |

막음이나 확인이 하나라도 있으면 **보류**, 주의만 있으면 **주의**, 아니면 **통과**.
카탈로그 밖·묶음 밖·확인 못 한 것은 통과로 바꾸지 않습니다.

## 어떻게 읽는가

- **렉서·파서 직접 구현** — GraphQL 사양의 구두점(`...`), 이름, 정수/실수(선행 0·`.` 뒤 숫자 금지), 문자열(이스케이프
  `\uXXXX`·서로게이트 짝·`\u{…}`), **블록 문자열**(`BlockStringValue` 공통 들여쓰기 제거), 주석·쉼표 무시, BOM,
  줄·열·바이트 오프셋을 그대로 남깁니다. SDL(`schema`·`scalar`·`type`·`interface`·`union`·`enum`·`input`·
  `directive`·완전한 `extend` 7종)과 실행 문서(query/mutation/subscription·shorthand·변수·fragment·inline fragment·값 10종)를
  같은 `Document` 로 읽습니다.
- **스키마 모델** — 내장 스칼라 5종·introspection 타입 13종·내장 디렉티브 5종(`@include`·`@skip`·`@deprecated`·
  `@specifiedBy`·`@oneOf`)을 넣고, 사용자 타입의 필드·인자·enum·인터페이스·유니온을 만든 뒤 구조 검사를 합니다.
  `schema { query: … }` 와 기본 이름(`Query`·`Mutation`·`Subscription`)을 모두 지원하고, `extend` 로 필드·인터페이스·
  멤버·enum 값을 합칩니다. 인터페이스 반환 타입은 **공변**(`Node` → `User`)을 허용합니다.
- **문서 검증** — 사양 검증 규칙을 graphql-core 와 맞추도록 구현했습니다: 필드/인자/값 타입(input 객체 필수·중복),
  변수 정의·사용·타입 호환(`IsVariableUsageAllowed`: NonNull 자리에 nullable 변수는 기본값이 있을 때만), 디렉티브
  위치·인자·반복, fragment 타입 조건·순환·미사용·펼칠 수 없음, `__typename`·`__schema`·`__type`, **응답 이름 병합**
  (graphql-core 3.3 의 `do_types_conflict` — 리스트/NonNull 모양과 리프 타입이 다르면 서로 배타적인 객체 부모라도 충돌).
  fragment 는 **묶음 전체에서 공유**합니다(다른 파일의 fragment 를 펼칠 수 있고, 중복 정의는 파일 쪽에 보고).
- **정적 비용** — Apollo Router demand control 의 `static_estimated` 를 따릅니다: 모든 필드 1, 목록형 필드는
  슬라이싱 값(리터럴·변수 기본값, 없으면 `default_list_size` 10)을 곱하고, Relay Connection 의 `edges`/`nodes` 는
  연결 필드가 이미 배수를 냈으므로 다시 곱하지 않습니다. 깊이는 필드 단계(루트 필드 = 1), fragment 펼침은 깊이를
  늘리지 않습니다. 슬라이싱 인자: `first`·`last`·`limit`·`take`·`size`·`pageSize`·`perPage`·`count`·`top`.
- **호환성 diff** — 출력은 **공변**(NonNull → nullable 은 breaking, nullable → NonNull 과 추상→구현 좁힘은 compatible),
  입력은 **반공변**(nullable → NonNull 은 기본값이 없으면 breaking, NonNull → nullable 은 compatible). 리스트/Named
  모양은 재귀로 비교하고, 기본값 삭제·enum/union 추가는 dangerous(주의)로 둡니다.
- **자동 수정(새 폴더만)** — 안 쓰는 변수(전부면 괄호까지)·안 쓰는 fragment 삭제, 익명 작업에 결정적 이름
  (`QueryMe`…), `max_list_limit` 초과 리터럴/변수 기본값 깎기, `@deprecated` 기본 reason 추가. 나머지는 사람 몫으로
  `harden_plan` 에 남깁니다.

## 실측 (2026-12-28 KST, 원문은 저장소에 넣지 않음 · `work/corpus-report.json` · `work/crosscheck.json`)

**공개 코퍼스** (`tools/corpus_probe.py`; `schemas/` 62개 = 스키마 53 · 실행 문서 8 · 해석 불가 1):

| 대상 | 크기 | 타입 | 필드 | 인자 | enum 값 | 파싱 | 설계 주의/참고 |
|---|---:|---:|---:|---:|---:|---:|---|
| GitHub GraphQL 스키마 (`octokit/graphql-schema`) | 1.52MB | **1,869** | **8,550** | 2,477 | 1,367 | 491ms | 주의 539 · 참고 33 (타입 0건, 구조 오류 0) |
| GitLab GraphQL 스키마 (공개 introspection → SDL) | 4.26MB | **4,969** | **21,504** | 10,357 | 3,757 | 1.51s | 주의 4,292 · 참고 47 (구조 오류 0) |
| Saleor 스키마 (`saleor/saleor`) | 1.08MB | **1,471** | **6,422** | 1,475 | 2,798 | 354ms | 주의 2,857 · 참고 1,758 |
| Hive `huge-schema` 픽스처 | 2.3MB | 13,443 | 120,971 | — | — | 3.42s | (구조 파싱 스트레스) |

| 공개 오퍼레이션 묶음 | 파일 | 파싱 | 오퍼레이션 | 감사 | 막음/주의/참고/확인 | 걸린 규칙 |
|---|---:|---:|---:|---:|---|---:|
| `gitlabhq/gitlabhq` `**/*.graphql` (fragment 공유) | **1,216** | 1,215 | 1,017 | **2.86s** | 714 / 6,747 / 1,118 / 1 | 47종 |

- GitLab 오퍼레이션 지표: 깊이 중앙 **3** · 최대 **12** / 정적 비용 중앙 **22** · p90 **992** · 최대 **3,147,049** /
  introspection **2편** · 별칭 합계 **348**.
- 상위 적중: `design-list-no-pagination` 1,455 · `design-list-nullability` 1,410 · `cost-list-no-slicing-in-query` 1,248 ·
  `op-deprecated-field` 987 · `op-operation-name-style` 931 · `design-field-no-description` 523 · `design-type-no-description` 436 ·
  `design-id-field-type` 229 · `design-enum-value-style` 187 · `op-unknown-field` 169 · `cost-deep-list-nesting` 154 ·
  `op-unknown-directive` 139 · `cost-slicing-variable` 127 · `cost-complexity-exceeded` 100 · `op-not-executable-definition` 95 ·
  `cost-depth-exceeded` 53 · `op-anonymous` 25 · `op-field-conflict` 21 · `cost-alias-overload` 8.
- **fragment 공유 효과**: 파일 단위 검증에서는 `op-fragment-unknown` 이 691건이었는데, 묶음 전체 fragment 풀을 쓰면 **1건**으로
  줄고 실제 없는 참조만 남습니다(중복 fragment 이름 17건).
- **diff 픽스처 12쌍**(graphql-inspector·hive): `breaking-schema`(B=1) · `breaking-schema-detailed`(B=1) · `comments-to-descriptions`(B=5) ·
  2027 before→after(B=2) · 2088 old→new(B=1) · 2239(B=2) · example new(B=2) — **breaking 픽스처는 모두 breaking>0**;
  `nonbreaking-schema`(B=0) · `new-valid`(B=0) · 2961(B=0) — **호환 픽스처는 breaking 0**. `enum-with-deprecation` 은 dangerous 1,
  `interface-extension` 은 compatible 3.

**독립 구현과 대조** (`tools/crosscheck.py`, **graphql-core 3.3.2**):

- SDL 파싱 일치 **62/62**.
- 스키마 수치(타입·필드·인자·enum 값) GitHub·GitLab·Saleor **3/3 완전 일치**
  (GitHub 1,869/8,550/2,477/1,367 · GitLab 4,969/21,504/10,357/3,757 · Saleor 1,471/6,422/1,475/2,798).
- GitLab 오퍼레이션 **파싱 1,216/1,216 일치** · **검증 판정 1,214/1,215 일치(99.92%)**.
  불일치 1건은 사양 규칙이 아니라 graphql-core 자체의 `Maximum introspection depth exceeded` 가드(재귀 introspection 픽스처)입니다.
  이 대조에서 잡아 고친 것: 변수를 NonNull 자리에 넘길 때 기대 타입을 내부 nullable 타입으로 기록하던 버그(→ `ID!` 유지),
  `[String!]` 변수가 `[String]` 자리에 호환됨, 응답 이름 병합의 `do_types_conflict`(리스트/NonNull 모양·리프 타입), 작업 문서 안 SDL 정의 거부.
- 예제 `after` 문서 7/7 통과 일치 · `before` 스키마는 graphql-core 가 `Unknown type 'Summary'.` 로 **빌드를 거부**(우리 `schema-unknown-type` 막음과 같은 곳).

**예제 before → after** (`examples/before` → `examples/after`):

| | 점수·판정 | 막음/주의/참고/확인 | 걸린 규칙 | 오퍼레이션 | diff |
|---|---|---|---|---|---|
| **before** | **0/100 · 보류** | 47 / 40 / 21 / 0 | 64종 | 9개 | breaking **17** · dangerous 1 · compatible 9 |
| **after** | **100/100 · 통과** | 0 / 0 / 9 / 0 | 2종(참고만) | 7개 | breaking **0** · dangerous 0 · compatible 9 |

- before 지표: `Feed` 깊이 **15** · 비용 **640,206,359,793** · 목록 4단 · `first: 999999` / `AliasSpam` 별칭 14 · 루트 14 /
  `IntrospectionQuery` introspection / `BadQuery` 변수 타입 불일치·리프 선택·fragment 순환 / `Search` 유니온에서 빠진 `Comment` 펼침.
  before 스키마는 `LegacyTag` 삭제 · `Post.body` nullable 화 · `User.id: String!`(인터페이스 불일치+ID 규칙) · `User.posts(first: Int!)` ·
  `Query.user(locale: String!)` · `posts(status)` 삭제 · `CreatePostInput` 필수 `spaceId` 추가/`draft` 삭제/필수 `title` 에 deprecated ·
  `PostStatus.ARCHIVED` 삭제+`in_review` 추가 · `SearchResult` 에서 `Comment` 제거 · `@authz` 디렉티브 삭제 · `UserConnection.pageInfo` 삭제.
- **자동 수정 6개** (`graphql-guard fix examples/before --out <새 폴더>`): 막음 **47 → 41** · 주의 **40 → 39** ·
  해결 **6종(지적 7건)** · 새로 생김 0 · 남음 58종. 자동으로 고친 것: 안 쓰는 변수 `$unused` · 안 쓰는 fragment `UnusedFrag` ·
  `BadFrag`(on String) · 익명 query → `QueryMe` · `first: 999999 → 100` · `User.bio @deprecated` 기본 reason.
  나머지(스키마 breaking·타입 불일치·깊이·별칭·introspection)는 사람이 판단해 `after` 로 정리합니다.
- `examples/README.md` 에 before 가 일부러 심은 문제 목록과 after 의 호환 추가 목록을 적어 두었습니다.

## 한계 (판정하지 않는 것)

- **아무것도 실행하지 않는다** — 서버·해석기·DB·`graphql-core` 를 부르지 않는다(대조는 개발용 `tools/crosscheck.py` 만).
- **응답 크기·실제 실행 시간·리졸버 N+1**(코드 안 DataLoader 여부)은 판정하지 않는다. 비용은 **정적 추정**이다.
- **런타임 변수 값**을 알 수 없다 — 기본값 없는 변수 슬라이싱은 `default_list_size` 로 추정하고 참고로 표시한다.
- **커스텀 스칼라 내부 값 검증**을 하지 않고(리터럴 모양만 봄), **입력 기본값 유효성**도 자세히 보지 않는다.
- **필드 병합 충돌**은 간이 규칙(응답 모양·필드 이름·인자·하위 선택)만 본다. 다이렉티브 조건·변수 스코프 차이에 따른 병합은 다루지 않는다.
- **기준선이 없으면 호환성 비교를 하지 않고 '확인(hold)'** 으로 남긴다 — 통과로 바꾸지 않는다.
- **Federation supergraph SDL**(`@key`·`@external`·`@link` 등을 base 에 정의하지 않은 형태)은 모르는 디렉티브로 막는다
  (하이브 `federation-*` 픽스처에서 실제로 그렇게 보고). 단일 스키마 기준으로 설계했다.
- **인가(authz)·리졸버 권한·게이트웨이 설정**은 스키마 밖이라 판정하지 않는다.
- 인라인 문자열·`gql` 안의 쿼리(코드 안 템플릿)는 검사하지 않는다 — `operations/**/*.graphql` 파일만 본다.

## 설치·사용

```bash
pip install -e .            # 런타임 의존성: mcp
pip install -e ".[dev]"     # 테스트: pytest, graphql-core(대조용)
```

```bash
graphql-guard check examples/before --limit 12      # 점수·판정·걸린 규칙 (exit 0 통과 / 1 주의 / 2 보류)
graphql-guard check examples/after --json           # 기계가 읽는 결과
graphql-guard check examples/before --metrics --diff --types --plan --verification
graphql-guard metrics examples/after                # 오퍼레이션별 깊이·비용·별칭·목록 지표
graphql-guard diff baseline.graphql new.graphql     # 호환성 변화 (exit 0 / 1 dangerous / 2 breaking)
graphql-guard fix examples/before --out /tmp/fixed  # 자동 수정본을 새 폴더에 쓰고 다시 채점
graphql-guard catalog [--area op] · explain cost-depth-exceeded · overview
```

### MCP 서버 (22 툴)

```json
{"mcpServers": {"graphql-guard": {
  "command": "python", "args": ["-m", "graphql_guard.server"],
  "env": {"GRAPHQL_GUARD_DIR": "/path/to/graphql-bundle"}}}}
```

| 툴 | 하는 일 |
|---|---|
| `reset` · `load_bundle` · `load_schema` · `load_operation` · `load_baseline` · `set_policy` | 묶음 모으기(`schema.graphql` · `operations/` · `baseline.graphql` · `policy.json`) |
| `list_types` · `inspect_type` · `find_field` | 스키마 살펴보기(타입 목록·필드/인자/인터페이스/enum/설명·이름 검색) |
| `validate_operation` · `operation_metrics` | 문서 하나 검증 + 지표 / 묶음 오퍼레이션 지표 표 |
| `audit` · `findings` · `unused_types` · `compare_schemas` | 점수·판정·걸린 규칙 / 영역·심각도 필터 / 닿지 않는 타입 / 기준선 대비 diff |
| `harden_plan` · `write_fixed` · `compare_audits` · `verification_plan` | 자동/사람 몫 / 새 폴더에 써서 다시 채점 / 전·후 비교 / 밖에서 확인할 순서 |
| `rule_catalog` · `explain_rule` · `overview` | 규칙 137종 / 규칙 설명 / 무엇을 하고 하지 않는지 |

`GRAPHQL_GUARD_DIR` 을 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않습니다. 원본 덮어쓰기 거부, 비어 있지 않은 폴더도 거부.

## 테스트

**207 passed** (`pytest`, 25초): `test_lexer` 28 · `test_parser` 31 · `test_schema` 15 · `test_validate` 18 · `test_metrics` 16 ·
`test_design` 12 · `test_diff` 15 · `test_policy` 7 · `test_rule_battery` 10(규칙 137종 전부 1:1 트리거 + 카탈로그 검사) ·
`test_audit_cli` 12 · `test_fix` 19 · `test_examples` 8 · `test_server` 10(in-memory + **stdio 서브프로세스**) · `test_tools` 6.
깨끗한 트리(`git archive`)에서도 같은 수로 통과합니다.

## 파일 구조

```
day-42-graphql-guard/
  graphql_guard/  lexer.py · ast.py · parser.py · schema.py · validate.py · metrics.py · design.py
                  diff.py · policy.py · bundle.py · audit.py · fix.py · finding.py · rule_defs.py
                  report.py · cli.py · server.py
  examples/       before/ · after/ (schema.graphql · baseline.graphql · policy.json · operations/*.graphql) · README.md
  tools/          corpus_probe.py (공개 코퍼스 실측) · crosscheck.py (graphql-core 대조)
  tests/          207 tests
  reels/          build_reels.py · build_audio.py · verify.py
  reels-day42.mp4 · reels-day42-poster.png · instagram-caption.md
```
