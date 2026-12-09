사이트맵에 넣으면 검색에 잡힌다고 생각하기 쉽다.
아니다. robots 가 막으면 사이트맵은 안내문일 뿐이다.

Day 23 · index-guard
올리기 전에 "검색이 이 글을 아는지" 계산하는 MCP를 만들었다.
사이트맵 · robots.txt · JSON-LD를 세 층(발견 · 색인 · 이해)과 그 사이(연결)로 나눠 재고,
파일은 건드리지 않고 고칠 자리만 보여 준다.

실제로 확인한 것들
· 사이트맵에 있는 /guestbook 을 robots 가 막고 있었다 → 색인 불가
· noindex 인데 사이트맵에 올라 있는 글 → 목록은 소용없다
· CPython urllib 은 "Disallow: /?" 를 "Disallow: /" 로 읽어 구글 robots.txt 를 통째로 차단으로 판정
· CPython urllib 은 "Allow :" 처럼 콜론 앞에 공백이 있으면 지시자를 통째로 무시
· theverge.com/sitemap.xml 은 404 + HTML 99KB — 사이트맵 자리에 오류 페이지

공개 데이터 실측
· robots 10개 · 140회 판정 → Scrapy protego 와 140/140 일치, CPython urllib 과 107/140
· 사이트맵 6개 · 2,605 URL → 독립 집계(grep)와 5/5 일치
· 공개 글 4편 · 엔티티 18개 → schema.org 932타입 · 1,538속성으로 대조
· theverge 오류 페이지처럼 '사이트맵이 아닌 사이트맵'도 잡힌다

규칙 73종 · MCP 툴 15개 · pytest 363.
예제는 before 0/100 보류 → after 100/100 통과, 규칙 32개 해결.

한계도 적어 뒀다.
HTTP 상태는 로컬 사본에 없고, 다른 페이지에 정의된 @id 는 고아로 센다.
표에 없는 타입은 어휘 검사만 하고, 순위·품질은 판정하지 않는다.
모르는 것은 '모른다'고 남긴다.

github.com/where-is-the-error/daily-mcp-skills/tree/main/day-23-index-guard

#MCP #SEO #검색최적화 #사이트맵 #robots #schemaorg #JSONLD #크롤링 #개발 #1일1스킬 #파이썬
