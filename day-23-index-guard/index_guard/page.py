"""HTML 한 장에서 '검색이 보는 것'만 꺼낸다 — canonical · meta robots · 제목 · JSON-LD.

본문은 읽지 않는다. 이 도구가 답하는 질문은 "이 글이 색인되고, 무엇으로 이해되는가"이지
"글이 좋은가"가 아니다.
"""

from __future__ import annotations

import html as html_module
import json
from html.parser import HTMLParser
from pathlib import Path

from .model import Page, derive_url, is_absolute

LD_TYPE = "application/ld+json"


class _Scanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.canonicals: list[str] = []
        self.robots: list[str] = []
        self.description: str | None = None
        self.og_url: str | None = None
        self.title_parts: list[str] = []
        self.in_title = False
        self.ld_blocks: list[str] = []
        self._collecting_ld = False
        self._ld_buffer: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = {key.lower(): (value or "") for key, value in attrs}
        if tag == "link":
            rels = attrs.get("rel", "").lower().split()
            if "canonical" in rels and attrs.get("href"):
                self.canonicals.append(attrs["href"].strip())
        elif tag == "meta":
            name = attrs.get("name", "").lower()
            prop = attrs.get("property", "").lower()
            if name in ("robots", "googlebot") and attrs.get("content"):
                self.robots.append(attrs["content"].strip())
            elif name == "description" and attrs.get("content") is not None:
                self.description = attrs["content"].strip()
            elif prop == "og:url" and attrs.get("content"):
                self.og_url = attrs["content"].strip()
        elif tag == "title":
            self.in_title = True
        elif tag == "script":
            if attrs.get("type", "").lower() == LD_TYPE:
                self._collecting_ld = True
                self._ld_buffer = []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "script" and self._collecting_ld:
            self._collecting_ld = False
            self.ld_blocks.append("".join(self._ld_buffer).strip())

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if self._collecting_ld:
            self._ld_buffer.append(data)

    def handle_entityref(self, name):
        text = f"&{name};"
        if self.in_title:
            self.title_parts.append(text)
        if self._collecting_ld:
            self._ld_buffer.append(text)

    def handle_charref(self, name):
        text = f"&#{name};"
        if self.in_title:
            self.title_parts.append(text)
        if self._collecting_ld:
            self._ld_buffer.append(text)


def parse_page(text: str, rel: str = "pages/index.html", host: str = "example.com") -> Page:
    scanner = _Scanner()
    try:
        scanner.feed(text)
        scanner.close()
    except Exception:  # pragma: no cover - HTMLParser 는 거의 던지지 않는다
        pass

    title = html_module.unescape("".join(scanner.title_parts)).strip() or None
    canonicals = [href for href in scanner.canonicals if href]
    url = ""
    if scanner.og_url and is_absolute(scanner.og_url):
        # og:url 은 '이 페이지의 주소'를 선언한다 — canonical 은 '어느 판을 색인할지'라서 다르다.
        url = scanner.og_url
    else:
        url = derive_url(rel, host)

    page = Page(
        rel=rel,
        path=rel,
        url=url,
        canonicals=canonicals,
        meta_robots=scanner.robots,
        title=title,
        description=scanner.description,
        og_url=scanner.og_url,
        ld_blocks=scanner.ld_blocks,
    )
    page.entities, page.ld_errors = collect_entities(page.ld_blocks)
    return page


def collect_entities(blocks: list[str]) -> tuple[list[dict], list[str]]:
    """JSON-LD 블록들 → 평평한 엔티티 목록. `@graph` 는 펼친다."""
    entities: list[dict] = []
    errors: list[str] = []
    for text in blocks:
        if not text.strip():
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            errors.append(f"JSON 파싱 실패: {exc.msg} (줄 {exc.lineno}, 칸 {exc.colno})")
            continue
        entities.extend(flatten(payload))
    return entities, errors


def flatten(payload, depth: int = 0) -> list[dict]:
    if depth > 6:
        return []
    if isinstance(payload, list):
        out: list[dict] = []
        for item in payload:
            out.extend(flatten(item, depth + 1))
        return out
    if isinstance(payload, dict):
        if "@graph" in payload and isinstance(payload["@graph"], list):
            return flatten(payload["@graph"], depth + 1)
        if "@type" in payload:
            return [payload]
        return []
    return []


def load_pages(root: str | Path, host: str = "example.com") -> list[Page]:
    base = Path(root)
    folder = base / "pages"
    pages: list[Page] = []
    if not folder.is_dir():
        return pages
    for path in sorted(folder.rglob("*.htm*")):
        rel = path.relative_to(base).as_posix()
        pages.append(parse_page(path.read_text(encoding="utf-8", errors="replace"), rel, host))
    return pages
