"""사이트맵 읽기 — urlset · sitemapindex · gzip · 깨진 파일까지.

원본(mugoosse/sitemap-mcp-server)에서 가져온 태도는 '사이트 구조를 **표로** 만든다'는 것 하나다.
여기서는 그 표에 '이 파일이 규격을 지켰는가'를 함께 적는다. 코드는 옮기지 않았다.
"""

from __future__ import annotations

import gzip
import os
import xml.etree.ElementTree as ET
from pathlib import Path

from .model import ChildRef, SitemapDoc, SitemapEntry, parse_w3c

MAX_URLS = 50_000
MAX_BYTES = 50 * 1024 * 1024
MAX_DEPTH = 1  # 0 = 루트, 1 = 인덱스의 자식. 2 는 '인덱스의 인덱스'


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _read(path: Path) -> tuple[bytes, bool]:
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b" or path.suffix == ".gz":
        try:
            return gzip.decompress(raw), True
        except OSError:
            return raw, False
    return raw, False


def _looks_like_html(text: str) -> bool:
    head = text.lstrip("\ufeff \t\r\n").lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


def parse_sitemap(content: str | bytes, rel: str = "sitemap.xml", depth: int = 0) -> SitemapDoc:
    """한 파일을 읽는다. 예외는 던지지 않고 `kind`·`error` 로 남긴다."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    text = raw.decode("utf-8", errors="replace")
    doc = SitemapDoc(rel=rel, path=rel, size=len(raw), depth=depth)
    if not text.strip():
        doc.kind = "empty"
        return doc
    if _looks_like_html(text):
        doc.kind = "html"
        doc.error = "XML 이 아니라 HTML 입니다 (오류 페이지·소프트 404)"
        return doc
    raw = raw.lstrip(b"\xef\xbb\xbf")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        doc.kind = "error"
        doc.error = f"XML 파싱 실패: {exc}"
        return doc

    root_tag = _local(root.tag)
    if root_tag not in ("urlset", "sitemapindex"):
        doc.kind = "root"
        doc.error = f"루트 요소가 urlset·sitemapindex 가 아닙니다: <{root_tag}>"
        return doc
    doc.kind = root_tag

    for node in root:
        tag = _local(node.tag)
        if root_tag == "urlset" and tag == "url":
            entry = _entry(node, rel)
            if entry:
                doc.entries.append(entry)
        elif root_tag == "sitemapindex" and tag == "sitemap":
            loc = _child_text(node, "loc")
            if loc:
                doc.children.append(ChildRef(loc=loc.strip()))
    return doc


def _child_text(node: ET.Element, name: str) -> str | None:
    for child in node:
        if _local(child.tag) == name:
            return (child.text or "")
    return None


def _entry(node: ET.Element, rel: str, ) -> SitemapEntry | None:
    loc = _child_text(node, "loc")
    if loc is None or not loc.strip():
        return None
    entry = SitemapEntry(loc=loc.strip(), sitemap=rel)
    lastmod = _child_text(node, "lastmod")
    if lastmod is not None:
        entry.raw_lastmod = lastmod.strip()
        entry.lastmod, entry.lastmod_issue = parse_w3c(entry.raw_lastmod)
    changefreq = _child_text(node, "changefreq")
    if changefreq:
        entry.changefreq = changefreq.strip()
    priority = _child_text(node, "priority")
    if priority:
        entry.priority = priority.strip()
    for child in node:
        if _local(child.tag) == "link":
            hreflang = child.get("hreflang") or child.get("{http://www.w3.org/1999/xhtml}href")
            href = child.get("href")
            if hreflang and href:
                entry.alternates.append((hreflang.strip(), href.strip()))
    return entry


def _candidate_files(root: Path) -> list[Path]:
    found = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.name.lower()
        if name.endswith((".xml", ".xml.gz", ".xml.txt")):
            found.append(path)
    return found


def _rel_for(root: Path, path: Path) -> str:
    return os.path.relpath(path, root).replace(os.sep, "/")


def load_sitemaps(root: str | Path, host: str | None = None) -> list[SitemapDoc]:
    """폴더 안의 사이트맵을 읽는다.

    인덱스가 가리키는 파일은 루트로 세지 않는다 — 한 파일이 두 번 읽히면 모든 URL 이 중복이 된다.
    루트에서 시작해 한 단계씩 내려가고, 읽지 못한 자식은 `loaded=False` 로 남긴다.
    """
    base = Path(root)
    files = _candidate_files(base)
    preview: dict[str, SitemapDoc] = {}
    for path in files:
        content, gz = _read(path)
        rel = _rel_for(base, path)
        doc = parse_sitemap(content, rel=rel, depth=0)
        doc.gzip = gz
        preview[rel] = doc

    referenced = set()
    for doc in preview.values():
        if not doc.is_index:
            continue
        for child in doc.children:
            referenced.add(_basename(child.loc))

    docs: dict[str, SitemapDoc] = {}
    order: list[str] = []

    def walk(rel: str, depth: int) -> SitemapDoc | None:
        doc = preview.get(rel)
        if doc is None or rel in docs:
            return None
        doc.depth = depth
        docs[rel] = doc
        order.append(rel)
        if doc.is_index:
            for child in doc.children:
                target = _find_child(preview, child.loc)
                if target is None:
                    continue
                child.loaded = True
                walk(target, depth + 1)
        return doc

    for rel in preview:
        if _basename(rel) in referenced:
            continue
        walk(rel, 0)
    return [docs[rel] for rel in order]


def _basename(rel: str) -> str:
    return rel.rstrip("/").rsplit("/", 1)[-1]


def _find_child(preview: dict[str, SitemapDoc], loc: str) -> str | None:
    from urllib.parse import urlsplit

    path = urlsplit(loc).path.lstrip("/")
    if path in preview:
        return path
    name = _basename(path)
    for rel in preview:
        if _basename(rel) == name:
            return rel
    return None
