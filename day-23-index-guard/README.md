# index-guard

**올리기 전에, 검색이 이 글을 아는지 잰다.**

사이트맵을 읽는 MCP와 schema.org 어휘를 읽는 MCP를 섞어, 한 URL이 **발견 → 색인 → 이해**를
어떻게 지나가는지 계산하는 MCP 서버·CLI입니다. 검색엔진에 아무것도 보내지 않고, 로컬 사본만
읽습니다. 파일은 고치지 않습니다 — 고칠 자리만 보여 줍니다.

```text
$ index-guard check examples/before
점수 0/100 · 판정 보류
발견 38건 (차단 7 · 주의 22 · 참고 9)
사이트맵 2개 · URL 10개 · 페이지 6개 · 엔티티 4개

[색인] 6건
■ [색인] 사이트맵 URL 을 robots 가 막음 — https://blog.example.com/guestbook
    `/guestbook` (2번째 줄)
■ [색인] noindex 인데 사이트맵에 있음 — https://blog.example.com/entry/old-post
    noindex 인데 사이트맵에 있습니다
...
```

```text
$ index-guard check examples/after
점수 100/100 · 판정 통과
발견 0건 (차단 0 · 주의 0 · 참고 0)
```

## 원본 둘 — 설계만 가져왔습니다

| 원본 | 라이선스 | ★ | 마지막 푸시 | 가져온 것 |
|---|---|---|---|---|
| [mugoosse/sitemap-mcp-server](https://github.com/mugoosse/sitemap-mcp-server) | MIT | 8 | 2026-08-08 | 사이트맵을 **표로** 읽고(인덱스·페이지 수·수정일) 구조를 세는 태도 |
| [Theycallmeholla/schema-org-mcp](https://github.com/Theycallmeholla/schema-org-mcp) | MIT | 24 | 2026-09-20 | 어휘를 캐시해 **'모르는 이름'을 말하고** 가까운 후보를 대 주는 태도 |

코드는 한 줄도 옮기지 않았습니다(둘 다 TypeScript·Python 이지만 이 구현은 별도). 새로 더한 것은
**그 사이의 질문**입니다 — 사이트맵이 말하는 주소와 canonical 과 구조화 데이터가 같은 곳을
가리키는가, 그리고 그 URL 이 실제로 색인될 수 있는가.

## 세 층과 그 사이

| 층 | 묻는 것 | 재는 것 |
|---|---|---|
| **발견** | 이 URL 이 사이트맵에 있는가 | urlset·인덱스·gzip·5만/50MB 한도·lastmod 형식·중복·인코딩·hreflang |
| **색인** | 크롤러가 와도 되는가 | robots 그룹·가장 긴 패턴·`*`·`$`·meta robots·canonical·title |
| **이해** | 무엇으로 읽히는가 | schema.org 932타입·1,538속성 대조, Google 리치 결과 필수 칸, 날짜·가격·URL 형식 |
| **연결** | 셋이 같은 주소를 말하는가 | 사이트맵 ↔ canonical ↔ `url`·`mainEntityOfPage` ↔ `datePublished` |

## 설치

```bash
cd day-23-index-guard
pip install -e ".[dev]"
index-guard check examples/before        # 0/100 · 보류 (exit 2)
index-guard check examples/after         # 100/100 · 통과
index-guard compare examples/before examples/after
```

MCP 클라이언트에 붙일 때:

```json
{"mcpServers": {"index-guard": {
  "command": "python", "args": ["-m", "index_guard.server"],
  "env": {"INDEX_GUARD_DIR": "/path/to/site"}}}}
```

## 툴 15개

| 툴 | 하는 일 |
|---|---|
| `open_site` | 폴더를 연다 — 사이트맵·robots·pages/ 를 읽는다 |
| `check` | 점수(0~100)·판정(통과/주의/보류)·발견 |
| `find_findings` | severity·규칙·영역으로 걸러 보기 |
| `resolve_url` | URL 하나의 발견→색인→이해, 어디서 멈추는지 |
| `list_sitemaps` | 파일별 종류·URL 수·자식·크기·lastmod 범위 |
| `sitemap_stats` | URL·중복·lastmod 요약 |
| `robots_test` | 어떤 규칙이 몇 번째 줄에서 허용/차단을 정했는지 |
| `list_entities` | 페이지별 JSON-LD 타입과 파싱 오류 |
| `validate_entity` | JSON-LD 한 덩이를 어휘와 필수 칸으로 |
| `cross_check` | 사이트맵·canonical·엔티티 대조표 |
| `fix_plan` | 무거운 것부터 고칠 순서 |
| `compare_sites` | 고치기 전/후 점수와 해결된 규칙 |
| `rule_catalog` | 규칙 73개 (영역별) |
| `explain_rule` | 규칙 하나의 뜻·이유·고치는 법·감점 |
| `overview` | 요약과 한계 |

## 규칙 73개

| 영역 | 개수 | 차단 | 주의 | 참고 |
|---|---|---|---|---|
| 발견 (사이트맵) | 24 | 9 | 9 | 6 |
| 색인 (robots·meta·canonical) | 18 | 4 | 9 | 5 |
| 이해 (JSON-LD) | 26 | 5 | 13 | 8 |
| 연결 (교차) | 5 | 1 | 4 | 0 |
| 합계 | 73 | 19 | 35 | 19 |

점수는 100에서 감점합니다: **차단 12 · 주의 4 · 참고 1**. 차단이 하나라도 있으면 판정은 `보류`,
90점 미만이면 `주의`, 나머지는 `통과`입니다.

## 예제 — before 0/100 → after 100/100

`examples/before` 는 한 블로그를 일부러 망가뜨린 사본입니다. 38건이 잡히고 32개 규칙이 걸립니다
(차단 7). `examples/after` 는 같은 글을 고친 사본으로, 발견 0건입니다.

```text
$ index-guard compare examples/before examples/after
0 → 100 (+100) · 보류 → 통과
해결 32개 · 남음 0개 · 새로 생김 0개
```

before 에서 차단된 것들 — 전부 실제로 흔한 실수입니다.

| 무엇 | 왜 |
|---|---|
| 인덱스가 없는 자식을 가리킴 | 그 아래 URL 이 통째로 사라진다 |
| 사이트맵 URL 을 robots 가 막음 | 사이트맵은 안내문일 뿐, 허락이 아니다 |
| `noindex` 인데 사이트맵에 있음 | meta robots 가 사이트맵보다 세다 |
| `BlogPosting` 에 `image`·`author` 없음 | Google 리치 결과 대상에서 빠진다 |
| JSON-LD 에 쉼표가 하나 더 | 블록 전체가 버려진다 |
| 사이트맵은 `http`, canonical 은 `https` | 목록이 다른 문서를 가리킨다 |

## 실측 — 공개 데이터로 돌려 봤습니다

`python3 tools/measure.py` (2026-12-09 실행, 결과 `work/measure.json`)

**1. robots.txt — 공개 10개 · 140회 판정**

| 비교 대상 | 일치 |
|---|---|
| Scrapy `protego` 0.3 | **140/140** |
| CPython `urllib.robotparser` | 107/140 |

`urllib` 과 갈린 33회는 전부 `urllib` 쪽 해석 차이였습니다.

- `Disallow: /?` 를 `Disallow: /` 로 바꿔 **사이트 전체 차단**으로 읽는다(google.com, 12회)
- `Allow : /$` 처럼 콜론 앞에 공백이 있으면 지시자를 통째로 무시한다(naver.com·daum.net)
- 연속된 `User-agent` 줄을 한 그룹으로 합쳐 **다른 크롤러의 규칙**을 적용한다(x.com, `Disallow: /`)
- 쿼리 문자열을 버리고 경로만 비교한다(github.com `/*?q=*`, bbc.com `/search?`)

우리 판정은 RFC 9309 의 "가장 구체적인 그룹 · 가장 긴 패턴 · 같은 길이면 Allow" 를 따릅니다.

**2. 사이트맵 — 공개 6개**

| 사이트맵 | 결과 |
|---|---|
| cloudflare.com | URL 1,072 · lastmod 1,072개 전부 같은 날 |
| nextjs.org | URL 1,162 · lastmod 2026-01-04 ~ 2026-12-09 |
| modelcontextprotocol.io | URL 366 |
| techcrunch.com | 인덱스 · 자식 2,065개 |
| bbc.com | URL 5 · lastmod 0개 |
| theverge.com | 404 + HTML 99KB — **사이트맵 자리에 오류 페이지** |

우리 파서의 개수와 독립 집계(`grep -c '<loc>'`)가 **5/5 일치**(비교 가능한 5개, 총 URL 2,605개).

**3. JSON-LD — 공개 글 4편 · 엔티티 18개**

- 타입: `WebPage` 4 · `WebSite` 4 · `Organization` 4 · `ImageObject` 3 · `BreadcrumbList` 3
- 잡힌 문제 3건: `jsonld-id-orphan` — `Organization` 이 `#/schema/logo/image/` 를 참조하는데
  그 객체가 **그 페이지 안에** 없습니다(TechCrunch 3편). 사이트 전체 그래프에만 있는 노드라
  실제로는 문제가 아닐 수 있습니다 — 아래 한계 참고.
- Cloudflare 자료 페이지 1편은 문제 0건.

**4. 어휘** — `index_guard/data/vocab.json` 은 schema.org 공식 배포본에서 만든 것이고,
실행 시점에 다시 받아 만든 것과 **타입 932 · 속성 1,538 로 동일**했습니다.

## 한계

- **robots.txt 는 계산합니다** — 실제 크롤러를 부르지 않습니다. Googlebot·Bingbot 같은 제품
  토큰은 흉내 내지만, 네이버·다음 크롤러의 실제 동작은 모릅니다.
- **사이트맵은 로컬 사본**입니다. HTTP 상태·리다이렉트·Content-Type 은 `tools/measure.py` 처럼
  직접 받아야 보입니다(그래서 theverge 의 404+HTML 을 그때 잡습니다).
- **JSON-LD 는 한 페이지 안에서만** 봅니다. 다른 페이지에 정의된 `@id` 를 참조하는 것은
  합법일 수 있는데, 우리는 '고아'로 셉니다.
- 리치 결과 필수 칸은 Google 문서를 표로 옮긴 것입니다. 표에 없는 타입은 **어휘 검사만** 합니다.
- 순위·품질·콘텐츠 적합성은 판정하지 않습니다. 검색 노출은 그 뒤의 일입니다.
- 파일을 고치지 않고, 새 파일도 쓰지 않습니다. 네트워크도 쓰지 않습니다.

## 출처와 라이선스

- 이 저장소의 코드: MIT (`where-is-the-error`)
- [mugoosse/sitemap-mcp-server](https://github.com/mugoosse/sitemap-mcp-server) — MIT, 설계 참고
- [Theycallmeholla/schema-org-mcp](https://github.com/Theycallmeholla/schema-org-mcp) — MIT, 설계 참고
- 어휘 데이터: [schema.org](https://schema.org/docs/schemas.html) (CC BY-SA 3.0) —
  `tools/build_vocab.py` 로 공식 JSON-LD 에서 생성, `index_guard/data/vocab.json`

```bash
python3 tools/build_vocab.py        # 최신 schema.org 배포본으로 어휘 재생성
python3 tools/measure.py            # 공개 사이트로 실측 (네트워크 필요)
python3 -m pytest                   # 363 tests
```
