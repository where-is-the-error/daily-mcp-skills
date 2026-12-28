# Day 42 인스타그램 캡션 — graphql-guard

- 영상: `reels-day42.mp4` (1080×1920 · 20.5초 · H.264 High + AAC 48kHz 스테레오 · -15.1 LUFS · -3.2 dBTP)
- 커버: `reels-day42-poster.png`
- 해시태그·본문에 학교명 없음

## 복사용 본문

```text
스키마가 맞다고? 쿼리는 터진다 🔥

GraphQL 쿼리 한 줄이 서버를 멈추는 법:

feed(first: 999999) { … }
→ 깊이 15 · 목록 4단 · 정적 비용 640,206,359,793

a1: me … a14: me
→ 별칭 14개 = 한 요청이 14요청

query { __schema { types … } }
→ 운영 introspection, 스키마 전체 노출

User.id: String! · posts(first: Int!)
→ 기준선 대비 breaking 17 (NonNull→nullable, 필수 인자 추가)

Day 42 · graphql-guard — GraphQL 스키마·쿼리 문서를 배포 전에 읽는 MCP
(네트워크 없음 · 실행 없음 · 런타임 의존성 mcp 뿐)

무엇을 보나
· 스키마 구조 33 + 설계 21 = 54종 (인터페이스 공변, [Type!]!, ID!, 페이지네이션, 입출력 타입 오용…)
· 작업 문서 41종 (필드·인자·값·변수·디렉티브·fragment 공유·순환·응답 이름 병합)
· 비용 11종 (깊이·정적 비용·별칭·루트 필드·목록 한도·목록 4단·introspection)
· 기준선 diff 26종 (출력 공변·입력 반공변 → breaking/dangerous/compatible)
· 정책 5종 — 합쳐서 규칙 137종 (막음 96 · 주의 28 · 참고 12 · 확인 1)

실측 (2026-12-28, 원문은 저장소에 넣지 않음)
· GitHub 1,869타입·8,550필드 / GitLab 4,969·21,504 / Saleor 1,471·6,422 — 구조 오류 0
· gitlabhq 오퍼레이션 1,216개 → 파싱 1,215 · 오퍼레이션 1,017 · 감사 2.86초 · 47규칙
· 깊이 중앙 3 · 최대 12 / 비용 p90 992 · 최대 3,147,049 / introspection 2편 / 별칭 합계 348
· fragment 풀 공유로 unknown 691→1
· 상위: 페이지네이션 없음 1,455 · [Type!]! 1,410 · 슬라이싱 없음 1,248 · deprecated 987

graphql-core 3.3.2 와 대조
· SDL 파싱 62/62 · 스키마 수치 3/3 완전 일치
· 검증 판정 1,214/1,215 일치(99.92%) — 불일치 1건은 graphql-core 자체의 introspection 깊이 가드
· breaking 픽스처 7쌍 모두 breaking>0 · 호환 픽스처 3쌍 모두 breaking 0

before → after
· before 0/100 보류 (막음 47·주의 40·참고 21, 규칙 64종) → after 100/100 통과 (참고 9건)
· 자동 수정 6개: 막음 47→41 · 주의 40→39 · 해결 6종(7건) · 새로 생김 0
  (안 쓰는 변수·fragment, 익명 이름, 999999→100, @deprecated reason — 새 폴더만, 원본 불변)

판정하지 않는 것
· 실행하지 않는다 — 응답 크기·실제 시간·리졸버 N+1·런타임 변수 값은 모른다
· 기준선이 없으면 호환 비교는 '확인(hold)' — 모르는 것은 통과로 바꾸지 않는다

#GraphQL #graphql #MCP #API #백엔드 #개발자 #코드리뷰 #DevTools #오픈소스 #1일1스킬
```
