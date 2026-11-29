# 인스타 캡션 — Day 13 · tool-budget

- 영상: `reels-day13.mp4` (1080×1920 · 21.5초 · H.264 High + AAC 48kHz 스테레오 · -15.1 LUFS · -1.8 dBTP · 직접 합성한 사운드)
- 커버: `reels-day13-poster.png`
- 저장소: https://github.com/where-is-the-error/daily-mcp-skills

---

## 본문 (복사용)

툴이 많으면 못 고른다

GitHub REST API 스펙에는 조작이 1,281개 있습니다. 엔드포인트마다 툴을 하나씩 만들면 1,281개입니다.
그 툴 정의를 그대로 세어 봤습니다. 1,824,354자, 384,931토큰. 200,000토큰 창의 192.5%입니다.
툴 목록을 만드는 것만으로 컨텍스트 두 개가 필요하고, 대화는 시작도 못 합니다.

공개 스펙 네 개로 재 봤습니다.
Petstore 19개 → 1,627토큰(0.8%), Petstore v2(Swagger 2.0) 20개 → 1,609토큰(0.8%),
Spotify 88개 → 21,245토큰(10.6%), GitHub 1,281개 → 384,931토큰(192.5%).
19개는 전부 노출해도 되고, 88개부터 넘치기 시작하고, 1,281개는 애초에 목록이 안 됩니다.

이름도 겹칩니다. GitHub 스펙에서 PATCH /orgs/{org}/properties/schema 와
PUT /orgs/{org}/properties/schema/{custom_property_name} 는 operationId 가
…-organization-definitions 와 …-organization-definition 입니다. 한 글자 차이인데,
툴 이름은 64자에서 잘리니까 둘 다 orgs_custom_properties_for_repos_create_or_update_organization_d 가 됩니다.
클라이언트에는 툴이 하나만 보입니다.

그래서 만들었습니다. 스펙을 툴 표면으로 옮기기 전에 값을 매기는 도구입니다.
전부 툴로 만들면 몇 개·몇 토큰인지 재고, 규칙 45종으로 이름 충돌·거의 같은 툴·입력 폭발·에러 스키마·페이지·인증을 보고,
예산(툴 40개·20,000토큰) 안에서 타입을 가장 많이 남기는 계획을 고릅니다.
GitHub 는 14개로 줄여도 1,281개 조작을 다 덮고, 17,516토큰 — 22.0배 가볍습니다. 조작별 타입이 남은 툴은 12개입니다.
메타툴 2개까지 줄이면 15,338토큰인데 타입은 0개가 됩니다. 조작 이름 1,281개가 action enum 으로 들어가기 때문입니다.
싸게 만드는 것과 타입을 지키는 것은 다른 일입니다.

스펙이 낡았는지도 봅니다. 살아 있는 응답 세 건을 스펙과 맞대 봤습니다.
GitHub 이슈 두 건 모두 state_reason 이 null 인데 스펙 enum 에는 null 이 없습니다(nullable 선언 누락).
Petstore 는 118번째 개체에 필수인 photoUrls 가 없고, tags[0] 이 객체가 아니라 문자열입니다.
응답을 조작하지 않고, 스펙과 다르다는 것만 말합니다. 고칠 곳은 보통 스펙입니다.

검증
· pytest 339 passed (규칙 45종 × 걸리는 경우·예외, MCP in-memory·stdio 포함)
· 공개 스펙 4종 실측: 19 · 20 · 88 · 1,281 조작 — OpenAPI 3.0 · 3.1 · Swagger 2.0
· 실제 응답 3건 대조: 노드 761개 중 어긋난 자리 4곳 (state_reason null 2 · photoUrls 1 · tags 타입 1)
· 깨끗한 예제 100/100 통과(걸린 규칙 0), 나쁜 예제 54/100 보류(22종)
· 토큰 1,408개 툴 정의로 보정: 중앙값 4.438자/토큰 · tiktoken 없으면 추정이라고 밝힘

오늘의 조합
· janwilmake/openapi-mcp-server (MIT · ★906): 큰 스펙을 메타툴 2개로 접는 답
· harsha-iiiv/openapi-mcp-generator (MIT · ★645): 조작 1개 = 툴 1개, 요청 전 JSON Schema 검증
둘 다 코드는 복사하지 않았습니다. 두 답을 만들어 보고 숫자로 비교하는 도구를 새로 썼습니다.

코드·README·릴스 전부 매일 올라갑니다.
github.com/where-is-the-error/daily-mcp-skills

#MCP #OpenAPI #AI에이전트 #1일1스킬 #컨텍스트엔지니어링

---

## 짧은 버전 (스레드/릴스 첫 줄용)

GitHub REST 는 조작이 1,281개. 전부 툴로 만들면 정의만 384,931토큰 — 200,000토큰 창의 192.5%입니다.
툴 목록을 만드는 것만으로 대화가 끝납니다.
14개로 줄여도 1,281개를 다 덮고 17,516토큰(22.0배 가벼움). 대신 조작별 타입은 12개만 남습니다.
스펙을 툴로 옮기기 전에 개수·토큰·이름 충돌·에러 스키마·페이지를 재고, 예산 안의 계획을 고르는 도구를 만들었습니다.
오늘의 조합은 openapi-mcp-server × openapi-mcp-generator (둘 다 MIT, 코드 복사 0).

## 해시태그만

#MCP #OpenAPI #AI에이전트 #1일1스킬 #컨텍스트엔지니어링

---

## 업로드 체크리스트

- [ ] `reels-day13.mp4` — 21.5초 · 1080×1920 · H.264 High · AAC 48kHz 스테레오 · -15.1 LUFS · -1.8 dBTP · 앞뒤 무음 0
- [ ] 커버 `reels-day13-poster.png` 선택
- [ ] 첫 줄 "툴이 많으면 못 고른다" (10자) — 1.5초 안에 화면 문구와 같은 말
- [ ] 본문 붙여넣기 후 2,200자 상한 확인 (이 캡션 1,985자)
- [ ] 해시태그 5개 — 학교명 해시태그 없음
- [ ] 스레드·X 에는 '짧은 버전' 사용
- [ ] 댓글 고정: "14개로 줄여도 1,281개를 다 덮습니다. 줄어든 건 툴 수이고, 잃은 조작은 0개입니다."
