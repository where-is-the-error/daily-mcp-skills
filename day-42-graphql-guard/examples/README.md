# examples — before / after

가상 팀 워크스페이스 API 의 **v1 기준선**(`baseline.graphql`)과 **v2 초안**(`before`), 고친 **v2**(`after`)입니다.
정책(`policy.json`)은 두 쪽이 같고, 기준선도 두 쪽이 같습니다.

## `before/` — 일부러 심은 것 (0/100 · 보류, 막음 47 · 주의 40 · 참고 21, 규칙 64종)

**기준선 대비 breaking 17 · dangerous 1 · compatible 9**

| 종류 | 심은 것 |
|---|---|
| 타입·필드 | `LegacyTag` 삭제 · `Post implements Node` 제거 · `User.id: String!` · `Post.body: String! → String`(nullable) · `UserConnection.pageInfo` 삭제 |
| 인자·입력 | `User.posts(first: Int = 10) → first: Int!` + `after` 삭제 · `Post.tags(limit: Int = 20)` 인자 삭제 · `Query.user(locale: String!)` 추가 · `Query.posts(status)` 삭제 · `CreatePostInput` 에서 `draft` 삭제 + 필수 `spaceId: ID!` 추가 |
| enum·union·디렉티브 | `PostStatus.ARCHIVED` 삭제 · `in_review` 추가(소문자 값) · `SearchResult` 에서 `Comment` 제거 · `@authz` 디렉티브 삭제 · 루트 `Mutation` 은 그대로 |
| 구조 오류 | `Post.summary: Summary!`(정의 없는 타입) · `CreatePostInput.title: String! @deprecated`(기본값 없는 필수 필드에 deprecated) · `User.id` 가 `Node.id: ID!` 와 불일치 |
| 설계 주의 | 설명 없음 다수 · `tags: [String]`(리스트 널러빌리티) · `followers`/`tags`/`trending` 페이지네이션 없음 · `UserConnection` pageInfo 없음 · `PostTagConnection` edges 없음 · `bio @deprecated` reason 없음 · `last_login_at`(snake_case) · `audit_log`(타입 이름) · `DraftNote`·`audit_log`·`PostTagConnection` 닿지 않는 타입 |
| 비용·문서 | `Feed` 깊이 15 · 비용 640,206,359,793 · `first: 999999` · 목록 4단 · `AliasSpam` 별칭 14/루트 14/같은 필드 3회 이상 · `IntrospectionQuery`(`__schema`) · `userProfile` 이름 없는 스타일(소문자)·`$unused`·안 쓰는 `UnusedFrag`·`bio` 사용·`locale` 누락 · `BadQuery` 변수 타입 불일치·`fullName` 없는 필드·리프 선택·fragment 순환·`on String`·없는 fragment · `createPostQuick` input 에 없는 `draft`/필수 `spaceId` 누락 · `Search` 빠진 유니온 멤버 `Comment` 펼침 · `postsByStatus` 삭제된 `status` 인자·사라진 `ARCHIVED` 기본값 · `anon` 익명 query |

## `after/` — 고친 것 (100/100 · 통과, 참고 9건만)

**기준선 대비 breaking 0 · dangerous 0 · compatible 9** — 호환되는 추가만 합니다.

- 새 필드: `User.avatarUrl: String` · `User.lastLoginAt: DateTime` · `User.followers(first: Int = 20, after: String): UserConnection!` · `Post.updatedAt: DateTime` · `Query.feed(first: Int = 20, after: String): PostConnection!` · `Query.trending(limit: Int = 10): [String!]!`
- 새 선택 인자: `Query.posts(tag: String)` · `CreatePostInput.coverImage: String`
- `Query.legacyTag` 는 지우지 않고 `@deprecated(reason: "Use Post.tags instead.")` — 고객을 옮길 시간을 준다
- 오퍼레이션 7개: `GetFeed` · `GetUserProfile` · `SearchContent` · `CreatePost` · `GetPostsByStatus` · `GetMeAndAuthor` · `Me` — 모두 정책 안(깊이 ≤ 7 · 비용 ≤ 1000 · 별칭 ≤ 12 · 루트 ≤ 8 · introspection 없음 · 슬라이싱 인자 있음)
- 남는 참고 9건은 위 호환 추가 8건 + deprecated 1건입니다(참고는 점수에 영향을 주지 않음).

## 자동 수정

`graphql-guard fix examples/before --out <새 폴더>` 는 6개를 자동으로 고칩니다:
`User.bio @deprecated` 기본 reason · 익명 query → `QueryMe` · 안 쓰는 fragment `UnusedFrag` · `BadFrag`(on String) ·
`first: 999999 → 100` · 안 쓰는 변수 `$unused` → 막음 47→41 · 주의 40→39 · 해결 6종(7건) · 새로 생김 0.
