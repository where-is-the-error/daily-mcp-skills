#!/usr/bin/env python3
"""실측 — 공개 데이터로 이 도구를 실제로 돌려 본다.

    python3 tools/measure.py                 # 실시간(네트워크 필요)
    python3 tools/measure.py --offline       # work/cache 의 사본으로

세 가지를 잰다.
1. robots.txt — 우리 판정 vs CPython `urllib.robotparser` vs Scrapy `protego`
2. 사이트맵 — 우리 파서 vs `grep -c "<loc>"` 독립 집계, 인덱스·gzip·깨진 파일
3. JSON-LD — 공개 글에서 꺼낸 엔티티를 **지금 받은 schema.org 어휘**로 검사

결과는 work/measure.json 에 남는다. 원본 코드는 쓰지 않고, 판정만 견준다.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from build_vocab import build as build_vocab_payload, SOURCE as VOCAB_URL  # noqa: E402
from index_guard.entities import page_problems  # noqa: E402
from index_guard.model import Site, SitemapDoc, host_of, is_encoded, parse_w3c  # noqa: E402
from index_guard.page import parse_page  # noqa: E402
from index_guard.robots import Robots  # noqa: E402
from index_guard.sitemap import MAX_URLS, parse_sitemap  # noqa: E402
from index_guard.vocab import load_vocab  # noqa: E402

UA_HEADER = "Mozilla/5.0 (compatible; index-guard/0.1; +https://github.com/where-is-the-error/daily-mcp-skills)"
CACHE = ROOT / "work" / "cache"
OUT = ROOT / "work" / "measure.json"

ROBOTS_URLS = [
    "https://www.google.com/robots.txt",
    "https://github.com/robots.txt",
    "https://en.wikipedia.org/robots.txt",
    "https://www.youtube.com/robots.txt",
    "https://www.naver.com/robots.txt",
    "https://www.daum.net/robots.txt",
    "https://www.cloudflare.com/robots.txt",
    "https://www.bbc.com/robots.txt",
    "https://www.instagram.com/robots.txt",
    "https://x.com/robots.txt",
]
PROBES = ["/", "/search?q=test", "/private/x", "/admin", "/api/v1/x", "/static/app.css", "/wiki/Main_Page"]
AGENTS = ["Googlebot", "Bingbot"]

SITEMAP_URLS = [
    "https://www.cloudflare.com/sitemap.xml",
    "https://nextjs.org/sitemap.xml",
    "https://modelcontextprotocol.io/sitemap.xml",
    "https://techcrunch.com/sitemap.xml",
    "https://www.bbc.com/sitemap.xml",
    "https://www.theverge.com/sitemap.xml",
]
PAGE_SITES = ["https://techcrunch.com/sitemap.xml", "https://www.cloudflare.com/sitemap.xml"]


def _key(url: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", url)[-80:]


def fetch(url: str, offline: bool = False, timeout: int = 45) -> tuple[int, bytes, str]:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (_key(url) + ".bin")
    meta = CACHE / (_key(url) + ".json")
    if offline:
        if not path.exists():
            raise FileNotFoundError(url)
        info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
        return info.get("status", 200), path.read_bytes(), info.get("content_type", "")
    request = urllib.request.Request(url, headers={"User-Agent": UA_HEADER,
                                                   "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            status = response.status
            ctype = response.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        ctype = exc.headers.get("content-type", "") if exc.headers else ""
    path.write_bytes(body)
    meta.write_text(json.dumps({"status": status, "content_type": ctype, "url": url}),
                    encoding="utf-8")
    return status, body, ctype


def _decode(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        try:
            body = gzip.decompress(body)
        except OSError:
            pass
    return body.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- 1) robots

def measure_robots(offline: bool) -> dict:
    try:
        import protego
    except ImportError:  # pragma: no cover
        protego = None
    try:
        import urllib.robotparser as robotparser
    except ImportError:  # pragma: no cover
        robotparser = None

    files = []
    total = agree_urllib = agree_protego = 0
    divergences: list[dict] = []
    for url in ROBOTS_URLS:
        try:
            status, body, ctype = fetch(url, offline)
        except Exception as exc:
            files.append({"url": url, "error": str(exc)})
            continue
        text = _decode(body)
        ours = Robots(text if status == 200 else None, status=status)
        reference = None
        if robotparser is not None:
            reference = robotparser.RobotFileParser()
            reference.parse(text.splitlines() if status == 200 else [])
        other = protego.Protego.parse(text) if protego is not None and status == 200 else None
        row = {"url": url, "status": status, "bytes": len(body),
               "groups": len(ours.groups), "rules": ours.rule_count(),
               "sitemaps": len(ours.sitemaps), "html": text.lstrip()[:15].lower().startswith("<!doctype")}
        per_file = {"url": url, "probes": 0, "urllibAgree": 0, "protegoAgree": 0}
        for agent in AGENTS:
            for probe in PROBES:
                target = url.split("/robots.txt")[0] + probe
                mine = ours.check(target, agent).allowed
                total += 1
                per_file["probes"] += 1
                if reference is not None:
                    theirs = reference.can_fetch(agent, target)
                    if theirs == mine:
                        agree_urllib += 1
                        per_file["urllibAgree"] += 1
                    else:
                        divergences.append({"tool": "urllib", "url": url, "agent": agent,
                                            "path": probe, "ours": mine, "theirs": theirs})
                if other is not None:
                    theirs = other.can_fetch(target, user_agent=agent)
                    if theirs == mine:
                        agree_protego += 1
                        per_file["protegoAgree"] += 1
                    else:
                        divergences.append({"tool": "protego", "url": url, "agent": agent,
                                            "path": probe, "ours": mine, "theirs": theirs})
        row.update(per_file)
        files.append(row)
    return {"files": files, "comparisons": total,
            "urllibAgree": agree_urllib, "protegoAgree": agree_protego,
            "divergences": divergences}


# ---------------------------------------------------------------- 2) sitemaps

def independent_loc_count(text: str) -> int:
    return len(re.findall(r"<loc>\s*\S+?\s*</loc>", text, flags=re.IGNORECASE))


def measure_sitemaps(offline: bool) -> dict:
    rows = []
    agree = compared = 0
    total_urls = 0
    for url in SITEMAP_URLS:
        try:
            status, body, ctype = fetch(url, offline)
        except Exception as exc:
            rows.append({"url": url, "error": str(exc)})
            continue
        text = _decode(body)
        doc = parse_sitemap(text, rel=url)
        row = {"url": url, "status": status, "contentType": ctype, "bytes": len(body),
               "kind": doc.kind, "entries": len(doc.entries), "children": len(doc.children),
               "gzip": body[:2] == b"\x1f\x8b"}
        if doc.kind in ("urlset", "sitemapindex"):
            expected = independent_loc_count(text)
            actual = len(doc.entries) + len(doc.children)
            compared += 1
            if expected == actual:
                agree += 1
            row["grepCount"] = expected
            row["oursCount"] = actual
            total_urls += len(doc.entries)
            if doc.kind == "urlset" and doc.entries:
                dates = [e.lastmod for e in doc.entries if e.lastmod]
                bad = [e for e in doc.entries if e.lastmod_issue == "bad-format"]
                row["lastmodPresent"] = len(dates)
                row["lastmodBad"] = len(bad)
                row["lastmodRange"] = [min(dates).date().isoformat(), max(dates).date().isoformat()] if dates else []
                row["unencoded"] = sum(1 for e in doc.entries if not is_encoded(e.loc))
                row["duplicates"] = len(doc.entries) - len({e.url for e in doc.entries})
                row["overLimit"] = len(doc.entries) > MAX_URLS
                row["priority"] = sum(1 for e in doc.entries if e.priority)
                row["hosts"] = len({host_of(e.loc) for e in doc.entries})
            if doc.kind == "sitemapindex":
                row["childSample"] = [c.loc for c in doc.children[:3]]
        rows.append(row)
    return {"files": rows, "compared": compared, "agree": agree, "urls": total_urls}


# ---------------------------------------------------------------- 3) JSON-LD

def sample_urls(sitemap_url: str, offline: bool, count: int = 3) -> list[str]:
    status, body, _ = fetch(sitemap_url, offline)
    doc = parse_sitemap(_decode(body), rel=sitemap_url)
    if doc.is_index:
        children = [c.loc for c in doc.children if "post" in c.loc or "news" in c.loc] or \
                   [c.loc for c in doc.children]
        for child in children[:3]:
            try:
                _, child_body, _ = fetch(child, offline)
            except Exception:
                continue
            child_doc = parse_sitemap(_decode(child_body), rel=child)
            if child_doc.entries:
                return [e.loc for e in child_doc.entries if e.loc.endswith(("/", ".html"))
                        or "/20" in e.loc][:count] or [e.loc for e in child_doc.entries[:count]]
        return []
    return [e.loc for e in doc.entries if "/20" in e.loc][:count] or [e.loc for e in doc.entries[:count]]


def measure_jsonld(offline: bool, vocab) -> dict:
    rows = []
    rule_counts: Counter = Counter()
    types: Counter = Counter()
    pages = 0
    for sitemap_url in PAGE_SITES:
        try:
            urls = sample_urls(sitemap_url, offline)
        except Exception as exc:
            rows.append({"site": sitemap_url, "error": str(exc)})
            continue
        for url in urls:
            try:
                status, body, ctype = fetch(url, offline)
            except Exception as exc:
                rows.append({"url": url, "error": str(exc)})
                continue
            if status != 200 or "html" not in (ctype or "").lower():
                rows.append({"url": url, "status": status, "skipped": ctype})
                continue
            page = parse_page(_decode(body), rel=url, host=host_of(url))
            code_problems = page_problems(page, vocab)
            pages += 1
            for problem in code_problems:
                rule_counts[problem.code] += 1
            for entity in page.entities:
                raw = entity.get("@type")
                for name in (raw if isinstance(raw, list) else [raw]):
                    if isinstance(name, str):
                        types[name] += 1
            rows.append({"url": url, "status": status, "blocks": len(page.ld_blocks),
                         "entities": len(page.entities), "errors": page.ld_errors,
                         "problems": len(code_problems),
                         "codes": sorted({p.code for p in code_problems}),
                         "canonical": page.canonical})
            time.sleep(0.4)
    return {"pages": pages, "rows": rows, "ruleCounts": dict(rule_counts),
            "types": dict(types.most_common(12))}


# ---------------------------------------------------------------- 4) vocabulary

def measure_vocab(offline: bool) -> dict:
    bundled = load_vocab().stats()
    try:
        status, body, _ = fetch(VOCAB_URL, offline)
        fresh = build_vocab_payload(json.loads(_decode(body)))
        counts = {"types": len(fresh["types"]), "properties": len(fresh["properties"])}
        same = counts == bundled
    except Exception as exc:
        counts = {"error": str(exc)}
        same = None
    return {"bundled": bundled, "fresh": counts, "same": same}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)

    vocab = load_vocab()
    report = {"robots": measure_robots(args.offline),
              "sitemaps": measure_sitemaps(args.offline),
              "jsonld": measure_jsonld(args.offline, vocab),
              "vocabulary": measure_vocab(args.offline)}

    robots = report["robots"]
    print(f"robots.txt {len(robots['files'])}개 · {robots['comparisons']}회 판정")
    print(f"  urllib.robotparser 일치 {robots['urllibAgree']}/{robots['comparisons']}")
    print(f"  protego 일치 {robots['protegoAgree']}/{robots['comparisons']}")
    for item in robots["divergences"][:10]:
        print(f"  ≠ {item['tool']} {item['url']} {item['agent']} {item['path']} "
              f"우리 {item['ours']} · 그쪽 {item['theirs']}")
    sitemaps = report["sitemaps"]
    print(f"사이트맵 {len(sitemaps['files'])}개 · 독립 집계 일치 {sitemaps['agree']}/{sitemaps['compared']} "
          f"· URL {sitemaps['urls']:,}개")
    jsonld = report["jsonld"]
    print(f"공개 글 {jsonld['pages']}편 · 엔티티 {sum(jsonld['types'].values())}개 "
          f"· 문제 {sum(jsonld['ruleCounts'].values())}건")
    print(f"어휘 bundled {report['vocabulary']['bundled']} ↔ fresh {report['vocabulary']['fresh']} "
          f"(같음: {report['vocabulary']['same']})")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
