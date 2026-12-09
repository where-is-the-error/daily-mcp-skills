"""자료 구조 — 사이트 하나를 '발견 → 색인 → 이해' 세 층으로 담는다.

여기에는 판단이 없다. 파일에서 읽은 사실만 담고, 판단은 `audit.py` 가 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

DEFAULT_HOST = "example.com"


# ---------------------------------------------------------------- URL

def is_absolute(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def normalize(url: str) -> str:
    """비교용 정규형 — 스킴·호스트 소문자, 기본 포트 제거, 프래그먼트 제거.

    경로의 대소문자·끝 슬래시·쿼리는 **그대로 둔다**. 서버가 다른 자원으로 볼 수 있어서다.
    """
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = parts.hostname or ""
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = parts.path or "/"
    return urlunsplit((scheme, host, path, parts.query, ""))


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def path_of(url: str, with_query: bool = True) -> str:
    parts = urlsplit(url)
    path = parts.path or "/"
    return f"{path}?{parts.query}" if with_query and parts.query else path


UNSAFE = set(' "<>\\^`{|}')


def is_encoded(url: str) -> bool:
    """`<loc>` 는 percent-encoding 되어 있어야 한다 — 공백·한글·`|` 가 그대로면 서버마다 다르게 읽는다."""
    return not any(ord(ch) > 126 or ch in UNSAFE for ch in url)


def derive_url(rel: str, host: str = DEFAULT_HOST) -> str:
    """페이지 파일 경로 → URL. `pages/index.html` 은 `/`, 나머지는 확장자를 떼고 경로로."""
    rel = rel.replace("\\", "/")
    if rel.startswith("pages/"):
        rel = rel[len("pages/"):]
    for suffix in (".html", ".htm"):
        if rel.endswith(suffix):
            rel = rel[: -len(suffix)]
            break
    if rel in ("index", ""):
        rel = ""
    return f"https://{host}/{rel}"


# ---------------------------------------------------------------- 시간

def parse_w3c(text: str) -> tuple[datetime | None, str | None]:
    """W3C datetime 을 읽는다. 돌려주는 둘째 값은 문제 코드(없으면 None).

    Google 이 받는 형식: `YYYY-MM-DD` 또는 `YYYY-MM-DDThh:mm:ss[.sss](Z|±hh:mm)`.
    시간대가 없는 전체 시각은 실제로는 UTC 로 읽히므로 '시간대 없음'으로 표시한다.
    """
    value = (text or "").strip()
    if not value:
        return None, "empty"
    if len(value) == 10:
        try:
            moment = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None, "bad-format"
        return moment, None
    candidate = value.replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        return None, "bad-format"
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc), "no-timezone"
    return moment, None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- 사이트맵

@dataclass
class SitemapEntry:
    loc: str
    sitemap: str
    raw_lastmod: str | None = None
    lastmod: datetime | None = None
    lastmod_issue: str | None = None
    changefreq: str | None = None
    priority: str | None = None
    alternates: list[tuple[str, str]] = field(default_factory=list)

    @property
    def url(self) -> str:
        return normalize(self.loc)


@dataclass
class ChildRef:
    loc: str
    loaded: bool = False


@dataclass
class SitemapDoc:
    rel: str
    path: str
    kind: str = "urlset"          # urlset | sitemapindex | html | empty | error
    entries: list[SitemapEntry] = field(default_factory=list)
    children: list[ChildRef] = field(default_factory=list)
    size: int = 0                 # 압축을 푼 바이트
    gzip: bool = False
    depth: int = 0
    error: str | None = None

    @property
    def is_index(self) -> bool:
        return self.kind == "sitemapindex"


# ---------------------------------------------------------------- 페이지

@dataclass
class Page:
    rel: str
    path: str
    url: str
    canonicals: list[str] = field(default_factory=list)
    meta_robots: list[str] = field(default_factory=list)
    title: str | None = None
    description: str | None = None
    og_url: str | None = None
    ld_blocks: list[str] = field(default_factory=list)
    entities: list[dict] = field(default_factory=list)
    ld_errors: list[str] = field(default_factory=list)

    @property
    def url_key(self) -> str:
        return normalize(self.url)

    @property
    def canonical(self) -> str | None:
        return self.canonicals[0] if self.canonicals else None

    def robots_tokens(self) -> set[str]:
        tokens: set[str] = set()
        for item in self.meta_robots:
            for token in item.replace(";", ",").split(","):
                token = token.strip().lower()
                if token:
                    tokens.add(token)
        return tokens

    def noindex(self) -> bool:
        tokens = self.robots_tokens()
        return "noindex" in tokens or "none" in tokens


# ---------------------------------------------------------------- 사이트

@dataclass
class Site:
    root: str
    sitemaps: list[SitemapDoc] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    robots_text: str | None = None
    robots_reachable: bool = True
    host: str = DEFAULT_HOST

    def sitemap_entries(self) -> list[SitemapEntry]:
        out: list[SitemapEntry] = []
        for doc in self.sitemaps:
            out.extend(doc.entries)
        return out

    def entries_for(self, url: str) -> list[SitemapEntry]:
        key = normalize(url)
        return [e for e in self.sitemap_entries() if e.url == key]

    def entries_for_loose(self, url: str) -> list[SitemapEntry]:
        """스킴을 무시하고 같은 호스트·경로를 찾는다 — http/https 차이는 따로 보고한다."""
        target = normalize(url).split("://", 1)[-1]
        return [e for e in self.sitemap_entries() if e.url.split("://", 1)[-1] == target]

    def is_listed(self, url: str, loose: bool = True) -> bool:
        if self.entries_for(url):
            return True
        return bool(loose and self.entries_for_loose(url))

    def page_for(self, url: str) -> Page | None:
        key = normalize(url)
        for page in self.pages:
            if page.url_key == key:
                return page
        return None

    def summary(self) -> dict[str, int]:
        entries = self.sitemap_entries()
        return {
            "sitemaps": len([d for d in self.sitemaps if d.kind in ("urlset", "sitemapindex")]),
            "urls": len({e.url for e in entries}),
            "listed": len(entries),
            "pages": len(self.pages),
            "entities": sum(len(p.entities) for p in self.pages),
            "children": sum(len(d.children) for d in self.sitemaps),
        }
