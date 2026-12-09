"""폴더 하나 → Site. 사이트맵 → 호스트 추정 → 페이지 → robots 순서."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .model import Site, host_of, is_absolute
from .page import load_pages
from .sitemap import load_sitemaps


def infer_host(sitemaps) -> str:
    hosts = Counter()
    for doc in sitemaps:
        for entry in doc.entries:
            if is_absolute(entry.loc):
                hosts[host_of(entry.loc)] += 1
    if hosts:
        return hosts.most_common(1)[0][0]
    return "example.com"


def load_site(root: str | Path, host: str | None = None,
              robots_text: str | None = None) -> Site:
    base = Path(root)
    if not base.exists():
        raise FileNotFoundError(f"폴더가 없습니다: {base}")
    if base.is_file():
        base = base.parent
    sitemaps = load_sitemaps(base)
    resolved = host or infer_host(sitemaps)
    pages = load_pages(base, resolved)
    if robots_text is None:
        path = base / "robots.txt"
        robots_text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
        site_meta = base / "site.json"
        if path.is_file() and site_meta.is_file():
            try:
                meta = json.loads(site_meta.read_text(encoding="utf-8"))
                resolved = meta.get("host", resolved)
                if pages and meta.get("host"):
                    pages = load_pages(base, meta["host"])
            except json.JSONDecodeError:
                pass
    if pages and host is None:
        first = pages[0]
        if first.canonical and is_absolute(first.canonical):
            resolved = host_of(first.canonical)
    return Site(root=str(base), sitemaps=sitemaps, pages=pages,
                robots_text=robots_text, host=resolved)
