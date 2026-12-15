"""접근성 — 남이 읽을 수 있는가.

문서를 여는 사람이 나만 있는 것은 아니다. 화면 낭독기와 PDF 변환기, 그리고
검색·개요는 모두 문서의 **구조**를 읽는다. 그림의 대체 텍스트, 제목 스타일,
표 머리글, 링크 글자, 언어 — 다섯 가지만 본다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rules
from .model import Finding
from .ooxml import paragraph_style, paragraphs, walk, w
from .package import NS, Package

WP = "{" + NS["wp"] + "}"
STYLES = "word/styles.xml"
SETTINGS = "word/settings.xml"

VAGUE_LINKS = {"여기", "여기를", "여기로", "클릭", "클릭하세요", "바로가기", "링크", "이곳",
               "here", "click here", "link", "this", "more", "더보기"}


@dataclass
class AccessScan:
    images: int = 0
    images_without_alt: int = 0
    alt_samples: list[str] = field(default_factory=list)
    headings: int = 0
    paragraphs: int = 0
    tables: int = 0
    tables_without_header: int = 0
    vague_links: list[str] = field(default_factory=list)
    empty_links: int = 0
    lang: str = ""

    def as_dict(self) -> dict:
        return {
            "images": self.images,
            "images_without_alt": self.images_without_alt,
            "headings": self.headings,
            "paragraphs": self.paragraphs,
            "tables": self.tables,
            "tables_without_header": self.tables_without_header,
            "vague_links": list(self.vague_links),
            "empty_links": self.empty_links,
            "lang": self.lang,
        }


def _doc_lang(package: Package) -> str:
    if package.has(SETTINGS):
        try:
            root = package.xml(SETTINGS)
            for node in walk(root):
                if node.tag.rsplit("}", 1)[-1] == "themeFontLang":
                    value = node.get(w("val"), "") or node.get(w("eastAsia"), "")
                    if value:
                        return value
        except Exception:
            pass
    if package.has(STYLES):
        try:
            root = package.xml(STYLES)
            for node in walk(root):
                if node.tag == w("lang"):
                    value = node.get(w("val"), "")
                    if value:
                        return value
        except Exception:
            pass
    return ""


def scan(package: Package) -> AccessScan:
    result = AccessScan(lang=_doc_lang(package))
    names = [package.main_part] + [name for name in package.names()
                                   if name.startswith(("word/header", "word/footer"))
                                   and name.endswith(".xml")]
    for part in names:
        if not package.has(part):
            continue
        try:
            root = package.xml(part)
        except Exception:
            continue
        for paragraph in paragraphs(root):
            result.paragraphs += 1
            style = paragraph_style(paragraph).lower()
            if style.startswith("heading") or style.startswith("제목") or style.startswith("title"):
                result.headings += 1
        for node in walk(root):
            tag = node.tag
            if tag == WP + "docPr":
                result.images += 1
                descr = (node.get("descr") or "").strip()
                if not descr:
                    result.images_without_alt += 1
                    name = (node.get("name") or "").strip()
                    if name and name not in result.alt_samples:
                        result.alt_samples.append(name)
            elif tag == w("hyperlink"):
                text = "".join(child.text or "" for child in walk(node)
                               if child.tag == w("t")).strip()
                if not text:
                    result.empty_links += 1
                elif text.lower() in VAGUE_LINKS and text not in result.vague_links:
                    result.vague_links.append(text)
            elif tag == w("tbl"):
                result.tables += 1
                first_row = None
                for child in node:
                    if child.tag == w("tr"):
                        first_row = child
                        break
                has_header = False
                if first_row is not None:
                    trpr = first_row.find(w("trPr"))
                    has_header = trpr is not None and trpr.find(w("tblHeader")) is not None
                if not has_header:
                    result.tables_without_header += 1
    return result


def report(package: Package, scan_result: AccessScan | None = None
           ) -> tuple[list[Finding], AccessScan]:
    scan_result = scan_result or scan(package)
    found: list[Finding] = []
    subject = package.path.name

    if scan_result.images_without_alt:
        found.append(rules.finding(
            "a11y-img-alt", subject,
            f"대체 텍스트 없는 그림 {scan_result.images_without_alt}/{scan_result.images}개",
            " / ".join(scan_result.alt_samples[:2]),
        ))
    if scan_result.paragraphs and not scan_result.headings:
        found.append(rules.finding("a11y-heading", subject,
                                   f"제목 스타일이 하나도 없다 (문단 {scan_result.paragraphs}개)"))
    if scan_result.tables_without_header:
        found.append(rules.finding(
            "a11y-table-header", subject,
            f"머리글 행이 없는 표 {scan_result.tables_without_header}/{scan_result.tables}개",
        ))
    if scan_result.vague_links:
        found.append(rules.finding("a11y-link-text", subject,
                                   f"'여기'·'클릭' 링크 {len(scan_result.vague_links)}개",
                                   ", ".join(scan_result.vague_links[:4])))
    if scan_result.empty_links:
        found.append(rules.finding("a11y-empty-link", subject,
                                   f"글자 없는 링크 {scan_result.empty_links}개"))
    if not scan_result.lang:
        found.append(rules.finding("a11y-lang", subject, "문서 언어가 지정되지 않았다"))
    return found, scan_result
