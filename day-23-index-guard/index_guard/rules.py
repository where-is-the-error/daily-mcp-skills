"""규칙 목록 — 이 도구가 아는 것의 전부.

각 규칙은 '무엇이 문제인가(title)' · '왜 그런가(why)' · '어떻게 고치나(fix)'를 갖는다.
점수는 severity 로만 매긴다: block 12 · warn 4 · info 1.
"""

from __future__ import annotations

from dataclasses import dataclass

WEIGHT = {"block": 12, "warn": 4, "info": 1}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    why: str
    fix: str


def _rule(ident: str, area: str, severity: str, title: str, why: str, fix: str) -> Rule:
    return Rule(ident, area, severity, title, why, fix)


RULES: dict[str, Rule] = {rule.id: rule for rule in [
    # ---------------------------------------------------------------- 발견
    _rule("sitemap-html", "발견", "block", "사이트맵 자리에 HTML",
          "오류 페이지나 소프트 404 를 사이트맵으로 읽으면 URL 이 0개가 된다",
          "XML 본문을 돌려주는지, 상태 코드가 200 인지 확인한다"),
    _rule("sitemap-parse-error", "발견", "block", "XML 을 읽지 못함",
          "깨진 XML 은 통째로 버려진다 — 그 파일의 URL 은 하나도 발견되지 않는다",
          "XML 선언·닫는 태그·이스케이프(& → &amp;)를 고친다"),
    _rule("sitemap-root-unknown", "발견", "block", "루트 요소가 틀림",
          "루트는 <urlset> 이나 <sitemapindex> 여야 한다",
          "루트 요소를 바꾼다"),
    _rule("sitemap-empty", "발견", "warn", "빈 사이트맵",
          "URL 이 0개인 사이트맵은 '아직 없다'는 신호로만 읽힌다",
          "URL 을 채우거나 파일을 내린다"),
    _rule("sitemap-too-many-urls", "발견", "block", "한 파일에 URL 5만 초과",
          "규격 상한(50,000)을 넘으면 그 파일 전체를 읽지 않는다",
          "사이트맵 인덱스로 나눈다"),
    _rule("sitemap-too-large", "발견", "block", "압축 전 50MB 초과",
          "규격 상한(52,428,800바이트)을 넘으면 잘려서 읽힌다",
          "파일을 나누고 gzip 으로 제공한다"),
    _rule("sitemap-loc-relative", "발견", "block", "<loc> 이 절대 URL 이 아님",
          "loc 은 스킴부터 있는 전체 URL 이어야 한다 — 상대 경로는 무시된다",
          "https://호스트/경로 로 적는다"),
    _rule("sitemap-loc-unencoded", "발견", "warn", "<loc> 에 인코딩 안 된 문자",
          "공백·한글·| 가 그대로면 서버마다 다른 URL 로 읽힌다",
          "퍼센트 인코딩한다(공백 → %20)"),
    _rule("sitemap-duplicate-loc", "발견", "warn", "같은 URL 이 두 번",
          "중복은 오류는 아니지만 마지막 수정일이 갈리면 신뢰를 잃는다",
          "한 번만 적는다"),
    _rule("sitemap-lastmod-format", "발견", "warn", "lastmod 형식",
          "W3C datetime(YYYY-MM-DD 또는 ISO 8601)만 읽힌다",
          "`2026-12-09` 또는 `2026-12-09T10:00:00+09:00`"),
    _rule("sitemap-lastmod-future", "발견", "warn", "lastmod 가 미래",
          "미래 날짜는 무시되고, 계속 그러면 이 사이트의 lastmod 전체를 믿지 않는다",
          "실제 수정 시각으로 되돌린다"),
    _rule("sitemap-lastmod-missing", "발견", "info", "lastmod 없음",
          "없어도 색인된다 — 다만 다시 읽을지 판단할 근거가 줄어든다",
          "수정한 URL 에만 넣는다"),
    _rule("sitemap-lastmod-same", "발견", "info", "모든 lastmod 가 같음",
          "전부 같은 값이면 생성 시각을 넣은 것으로 보여 신뢰도가 떨어진다",
          "URL 별 실제 수정 시각을 넣는다"),
    _rule("sitemap-ignored-hints", "발견", "info", "priority·changefreq 는 무시됨",
          "Google 은 두 값을 읽지 않는다 — 넣어도 순위에 영향이 없다",
          "지워도 되고, 다른 검색엔진을 위해 남겨도 된다"),
    _rule("sitemap-host-mixed", "발견", "warn", "사이트맵 안에 다른 호스트",
          "한 사이트맵은 한 호스트의 URL 만 담아야 한다",
          "호스트별로 파일을 나눈다"),
    _rule("sitemap-scheme-mixed", "발견", "warn", "http 와 https 가 섞임",
          "http URL 은 https 로 리다이렉트되며, 사이트맵의 http 판은 정식 URL 이 아니다",
          "정식 URL(https)로 통일한다"),
    _rule("sitemap-slash-both", "발견", "info", "/a 와 /a/ 가 함께",
          "서버가 둘을 같은 문서로 볼 수 있다 — 그때는 중복 문서가 된다",
          "canonical 로 하나를 고른다"),
    _rule("sitemap-index-empty", "발견", "warn", "인덱스에 자식 없음",
          "자식이 0개인 인덱스는 아무것도 발견시키지 않는다",
          "자식 사이트맵을 넣는다"),
    _rule("sitemap-index-child-missing", "발견", "block", "인덱스 자식을 읽지 못함",
          "인덱스가 가리키는 파일이 없거나 깨지면 그 아래 URL 은 전부 사라진다",
          "자식 파일 경로·상태 코드를 확인한다"),
    _rule("sitemap-index-depth", "발견", "block", "인덱스의 인덱스",
          "사이트맵 인덱스는 다른 인덱스를 담을 수 없다",
          "인덱스 아래에는 urlset 만 둔다"),
    _rule("sitemap-index-too-many-children", "발견", "block", "인덱스 자식 5만 초과",
          "인덱스 하나에 사이트맵 50,000개까지다",
          "인덱스를 나눈다"),
    _rule("sitemap-not-in-robots", "발견", "info", "robots.txt 에 Sitemap: 없음",
          "robots.txt 의 Sitemap 줄은 발견 경로 하나를 더 열어 준다(검색콘솔 등록과 별개)",
          "`Sitemap: https://호스트/sitemap.xml` 한 줄"),
    _rule("sitemap-alternate-not-absolute", "발견", "warn", "hreflang href 가 절대 URL 이 아님",
          "alternate 의 href 도 전체 URL 이어야 한다",
          "스킴부터 적는다"),
    _rule("sitemap-alternate-no-self", "발견", "info", "hreflang 에 자기 자신 없음",
          "hreflang 은 서로를 가리켜야 하고, 자기 자신을 포함해야 한다",
          "각 URL 에 자기 언어와 x-default 를 넣는다"),

    # ---------------------------------------------------------------- 색인
    _rule("robots-allow-all", "색인", "info", "모든 경로 허용",
          "규칙이 사실상 없다 — robots.txt 가 없는 것과 같다",
          "막을 경로가 없다면 그대로 둔다"),
    _rule("robots-disallow-all", "색인", "block", "전부 차단",
          "`Disallow: /` 는 사이트 전체를 색인에서 뺀다",
          "허용할 경로를 `Allow:` 로 열거나 규칙을 지운다"),
    _rule("robots-blocks-sitemap-url", "색인", "block", "사이트맵 URL 을 robots 가 막음",
          "robots 가 막은 URL 은 사이트맵에 있어도 크롤되지 않는다 — 사이트맵은 안내문일 뿐이다",
          "사이트맵에서 빼거나 robots 규칙을 고친다"),
    _rule("robots-blocks-assets", "색인", "warn", "CSS·JS 경로 차단",
          "렌더링에 필요한 자원을 막으면 검색이 빈 페이지를 본다",
          "`/static/`·`/_next/`·`*.css`·`*.js` 는 허용한다"),
    _rule("robots-crawl-delay", "색인", "info", "Crawl-delay 는 Google 이 무시",
          "Google 은 Crawl-delay 를 읽지 않는다(서버 부하는 검색콘솔에서 조절)",
          "남겨도 되지만 효과는 없다"),
    _rule("robots-empty-disallow", "색인", "info", "`Disallow:` (빈 값)",
          "빈 값은 '전부 허용'이다 — 실수로 전부 막으려던 자리라면 반대다",
          "전부 막으려면 `Disallow: /`"),
    _rule("robots-unknown-directive", "색인", "info", "모르는 지시자",
          "RFC 9309 에 없는 지시자는 무시된다",
          "지우거나 표준 지시자로 바꾼다"),
    _rule("robots-not-plain-text", "색인", "warn", "robots.txt 가 HTML",
          "소프트 404·오류 페이지를 robots 로 읽으면 규칙이 0개가 된다",
          "text/plain 으로 규칙만 돌려준다"),
    _rule("meta-noindex-listed", "색인", "block", "noindex 인데 사이트맵에 있음",
          "noindex 는 사이트맵보다 세다 — 목록에 있어도 색인되지 않는다",
          "색인할 글이면 noindex 를 빼고, 아니면 사이트맵에서 뺀다"),
    _rule("meta-nofollow", "색인", "warn", "nofollow",
          "이 페이지의 링크를 따라가지 않는다 — 새 글이 발견되는 길이 줄어든다",
          "링크를 따라가게 하려면 토큰을 뺀다"),
    _rule("meta-token-unknown", "색인", "warn", "모르는 robots 토큰",
          "오타 난 토큰은 무시된다 — `noindex` 를 `no-index` 로 쓰면 색인된다",
          "표준 토큰만 쓴다"),
    _rule("canonical-missing", "색인", "warn", "canonical 없음",
          "비슷한 URL 이 여럿이면 검색이 임의로 하나를 고른다",
          "자기 자신을 가리키는 canonical 을 넣는다"),
    _rule("canonical-relative", "색인", "warn", "canonical 이 상대 경로",
          "상대 경로는 처리 방식이 갈린다 — 절대 URL 이 안전하다",
          "https://호스트/경로 로 적는다"),
    _rule("canonical-multiple", "색인", "block", "canonical 이 둘 이상",
          "여럿이면 검색이 어느 것도 믿지 않고 스스로 고른다",
          "하나만 남긴다"),
    _rule("canonical-conflict-og", "색인", "warn", "canonical 과 og:url 이 다름",
          "두 신호가 다르면 공유와 색인이 다른 주소를 가리킨다",
          "같은 URL 로 맞춘다"),
    _rule("title-missing", "색인", "warn", "title 없음",
          "title 이 없으면 검색이 본문에서 제목을 지어낸다",
          "<title> 을 넣는다"),
    _rule("title-duplicate", "색인", "warn", "같은 title 두 페이지",
          "제목이 같으면 검색이 둘 중 하나를 대표로 고르고 다른 쪽은 밀린다",
          "페이지마다 다른 제목"),
    _rule("description-missing", "색인", "info", "description 없음",
          "검색 스니펫을 직접 쓰지 못하고 본문에서 잘라 쓴다",
          "한두 문장 요약을 넣는다"),

    # ---------------------------------------------------------------- 이해
    _rule("jsonld-parse-error", "이해", "block", "JSON-LD 가 JSON 이 아님",
          "따옴표·쉼표 하나로 블록 전체가 버려진다",
          "JSON 검증기를 통과시킨다"),
    _rule("jsonld-no-context", "이해", "warn", "@context 없음",
          "문맥이 없으면 속성 이름을 해석하지 못한다",
          "`\"@context\": \"https://schema.org\"`"),
    _rule("jsonld-foreign-context", "이해", "warn", "@context 가 schema.org 가 아님",
          "다른 어휘의 이름은 schema.org 속성으로 읽히지 않는다",
          "schema.org 문맥을 쓴다"),
    _rule("jsonld-http-context", "이해", "info", "@context 가 http",
          "동작하지만 https 가 권장값이다",
          "`https://schema.org`"),
    _rule("jsonld-no-type", "이해", "block", "@type 없음",
          "타입이 없으면 검색은 이 객체를 읽지 않는다",
          "`@type` 을 적는다"),
    _rule("jsonld-unknown-type", "이해", "block", "schema.org 에 없는 타입",
          "어휘에 없는 이름은 오타로 취급되어 객체 전체가 무시된다",
          "제안된 타입으로 고친다"),
    _rule("jsonld-deprecated-type", "이해", "warn", "폐기된 타입",
          "폐기 타입은 새 타입으로 대체되었다",
          "supersededBy 의 타입으로"),
    _rule("jsonld-unknown-property", "이해", "warn", "schema.org 에 없는 속성",
          "어휘에 없는 속성은 검색이 읽지 않는다",
          "제안된 속성으로 고친다"),
    _rule("jsonld-deprecated-property", "이해", "info", "폐기된 속성",
          "폐기 속성은 새 속성으로 대체되었다",
          "supersededBy 의 속성으로"),
    _rule("jsonld-property-not-for-type", "이해", "warn", "이 타입에 없는 속성",
          "속성은 정의된 타입에서만 뜻이 있다",
          "맞는 타입으로 옮기거나 지운다"),
    _rule("jsonld-null-value", "이해", "info", "값이 null",
          "null 은 '값이 없다'로 읽힌다",
          "값을 채우거나 속성을 지운다"),
    _rule("jsonld-required-missing", "이해", "block", "리치 결과 필수 칸이 빔",
          "필수 칸이 없으면 리치 결과 대상에서 빠진다",
          "빠진 칸을 채운다"),
    _rule("jsonld-required-one-of", "이해", "block", "필수 칸 중 하나도 없음",
          "여럿 중 하나는 있어야 리치 결과가 된다",
          "offers·review·aggregateRating 중 하나"),
    _rule("jsonld-date-format", "이해", "warn", "날짜가 ISO 8601 이 아님",
          "날짜를 읽지 못하면 그 칸은 없는 것이 된다",
          "`2026-12-09` 또는 ISO 8601 전체 시각"),
    _rule("jsonld-url-not-absolute", "이해", "warn", "URL 이 절대 주소가 아님",
          "상대 경로는 다른 사이트의 주소로 읽힐 수 있다",
          "https:// 부터 적는다"),
    _rule("jsonld-sameas-relative", "이해", "info", "sameAs 가 상대 경로",
          "sameAs 는 다른 곳의 프로필 주소다 — 전체 URL 이어야 한다",
          "전체 URL 로 적는다"),
    _rule("jsonld-price-not-number", "이해", "warn", "가격이 숫자가 아님",
          "price 는 숫자(문자열 허용)다 — 통화·쉼표가 들어가면 읽지 못한다",
          "`\"price\": \"12900\"` + `priceCurrency`"),
    _rule("jsonld-currency-missing", "이해", "warn", "priceCurrency 없음",
          "통화가 없으면 가격이 어느 나라 돈인지 모른다",
          "`\"priceCurrency\": \"KRW\"`"),
    _rule("jsonld-availability-format", "이해", "info", "availability 형식",
          "availability 는 URL(열거형)이다",
          "`https://schema.org/InStock`"),
    _rule("jsonld-nested-typeless", "이해", "warn", "객체인데 @type 없음",
          "타입 없는 객체는 무엇인지 읽히지 않는다",
          "`\"@type\"` 을 적는다"),
    _rule("jsonld-id-orphan", "이해", "warn", "@id 참조가 풀리지 않음",
          "참조한 @id 의 객체가 페이지에 없으면 빈 값으로 읽힌다",
          "같은 @graph 에 그 객체를 넣는다"),
    _rule("jsonld-id-conflict", "이해", "warn", "같은 @id 에 다른 이름",
          "한 @id 는 한 객체다 — 값이 갈리면 검색이 하나를 버린다",
          "한 객체로 합친다"),
    _rule("jsonld-size-not-number", "이해", "info", "width·height 가 숫자가 아님",
          "이미지 크기는 숫자(또는 QuantitativeValue)다 — `800px` 같은 문자열은 읽지 못한다",
          "`\"width\": 800` 단위 없이 적는다"),
    _rule("jsonld-html-entity", "이해", "info", "HTML 엔티티가 남음",
          "`&mdash;` 같은 문자열은 그대로 화면에 보인다",
          "디코드한 텍스트를 넣는다"),
    _rule("jsonld-html-tag", "이해", "info", "값 안에 HTML 태그",
          "태그는 텍스트로 읽히지 않는다",
          "텍스트만 넣는다"),
    _rule("jsonld-none", "이해", "warn", "페이지에 JSON-LD 없음",
          "구조화 데이터가 없으면 검색은 제목·본문만으로 문서를 이해한다",
          "Article·Product 등 맞는 타입으로 하나 추가"),

    # ---------------------------------------------------------------- 연결
    _rule("cross-sitemap-not-canonical", "연결", "block", "사이트맵 URL 과 canonical 이 다름",
          "사이트맵에 적은 URL 이 다른 URL 을 정식이라고 하면, 그 줄은 다른 문서를 가리킨다",
          "사이트맵에는 canonical URL 만 적는다"),
    _rule("cross-page-not-listed", "연결", "warn", "발행한 페이지가 사이트맵에 없음",
          "사이트맵에 없어도 링크로 발견되지만, 새 글일수록 늦게 발견된다",
          "사이트맵에 추가한다"),
    _rule("cross-entity-url-mismatch", "연결", "warn", "엔티티 url ≠ canonical",
          "구조화 데이터가 다른 주소를 가리키면 그 주소의 문서로 읽힌다",
          "`url` 을 canonical 과 같게"),
    _rule("cross-mainpage-mismatch", "연결", "warn", "mainEntityOfPage ≠ canonical",
          "이 글의 주소가 다르게 적혀 있다",
          "`mainEntityOfPage` 를 canonical 과 같게"),
    _rule("cross-lastmod-before-published", "연결", "warn", "lastmod 가 발행일보다 이름",
          "사이트맵이 '그 뒤로 안 바뀌었다'고 말하는데 문서는 더 늦게 발행됐다",
          "lastmod 를 datePublished·dateModified 와 맞춘다"),
]}


def by_area(area: str | None = None) -> list[Rule]:
    rules = sorted(RULES.values(), key=lambda rule: rule.id)
    if area:
        rules = [rule for rule in rules if rule.area == area]
    return rules


def get(ident: str) -> Rule | None:
    return RULES.get(ident)


def areas() -> list[str]:
    order = ["발견", "색인", "이해", "연결"]
    return [area for area in order if any(rule.area == area for rule in RULES.values())]


def weight(ident: str) -> int:
    rule = RULES.get(ident)
    return WEIGHT[rule.severity] if rule else 0
