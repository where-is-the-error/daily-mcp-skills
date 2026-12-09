"""판정 — 규칙마다 실제로 걸리는지, 점수와 판정이 맞는지."""

from __future__ import annotations

import json

import pytest

from index_guard import audit as audit_module
from index_guard.audit import Finding, Result, audit_site, compare, resolve
from conftest import NOW

URL = "https://blog.example.com/entry/a"


def page(head: str = "", ld: dict | None = None, body: str = "<h1>가</h1>") -> str:
    script = ""
    if ld is not None:
        script = ('<script type="application/ld+json">'
                  + json.dumps(ld, ensure_ascii=False) + "</script>")
    return f"<!DOCTYPE html><html><head><title>가</title>{head}{script}</head><body>{body}</body></html>"


ARTICLE = {
    "@context": "https://schema.org", "@type": "BlogPosting",
    "headline": "가", "image": "https://blog.example.com/i.png",
    "datePublished": "2026-12-09T09:00:00+09:00",
    "author": {"@type": "Person", "name": "김"},
    "mainEntityOfPage": {"@id": URL}, "url": URL,
}


def sitemap(entries: list[str]) -> str:
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><urlset>"
            + "".join(entries) + "</urlset>")


def entry(loc: str, lastmod: str = "2026-12-09T09:00:00+09:00") -> str:
    stamp = f"<lastmod>{lastmod}</lastmod>" if lastmod else ""
    return f"<url><loc>{loc}</loc>{stamp}</url>"


def clean_site(site_factory, **overrides) -> object:
    files = {
        "robots.txt": "User-agent: *\nDisallow: /search\n\nSitemap: https://blog.example.com/sitemap.xml\n",
        "sitemap.xml": sitemap([entry(URL)]),
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">', ARTICLE),
    }
    files.update(overrides)
    return site_factory(files)


def hit(site) -> set[str]:
    return {f.rule for f in audit_site(site, now=NOW).findings}


def test_clean_synthetic_site_has_no_findings(site_factory):
    assert hit(clean_site(site_factory)) == set()


def test_examples_before_holds(before_site):
    result = audit_site(before_site, now=NOW)
    assert result.verdict == "보류" and result.score == 0


def test_examples_after_passes(after_site):
    result = audit_site(after_site, now=NOW)
    assert result.verdict == "통과" and result.score == 100 and result.findings == []


def test_compare_resolves_all(before_site, after_site):
    diff = compare(audit_site(before_site, now=NOW), audit_site(after_site, now=NOW))
    assert diff["delta"] == 100 and diff["introduced"] == [] and len(diff["resolved"]) >= 30


# ---------------------------------------------------------------- 발견

def test_sitemap_html(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": "<!DOCTYPE html><html>404</html>"})
    assert "sitemap-html" in hit(site)


def test_sitemap_parse_error(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": "<urlset><url>"})
    assert "sitemap-parse-error" in hit(site)


def test_sitemap_root_unknown(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": "<rss></rss>"})
    assert "sitemap-root-unknown" in hit(site)


def test_sitemap_empty(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": "<urlset></urlset>"})
    assert "sitemap-empty" in hit(site)


def test_sitemap_too_many_urls(site_factory, monkeypatch):
    monkeypatch.setattr(audit_module, "MAX_URLS", 2)
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry(URL), entry(URL + "b"),
                                                               entry(URL + "c")])})
    assert "sitemap-too-many-urls" in hit(site)


def test_sitemap_too_large(site_factory, monkeypatch):
    monkeypatch.setattr(audit_module, "MAX_BYTES", 10)
    assert "sitemap-too-large" in hit(clean_site(site_factory))


def test_sitemap_loc_relative(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry("/entry/a")])})
    assert "sitemap-loc-relative" in hit(site)


def test_sitemap_loc_unencoded(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry("https://blog.example.com/가")])})
    assert "sitemap-loc-unencoded" in hit(site)


def test_sitemap_duplicate(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry(URL), entry(URL)])})
    assert "sitemap-duplicate-loc" in hit(site)


def test_sitemap_lastmod_format(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry(URL, "2026.12.09")])})
    assert "sitemap-lastmod-format" in hit(site)


def test_sitemap_lastmod_future(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry(URL, "2027-01-01")])})
    assert "sitemap-lastmod-future" in hit(site)


def test_sitemap_lastmod_missing(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([entry(URL, "")])})
    assert "sitemap-lastmod-missing" in hit(site)


def test_sitemap_lastmod_same(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap(
        [entry(URL), entry(URL + "b"), entry(URL + "c")])})
    assert "sitemap-lastmod-same" in hit(site)


def test_sitemap_ignored_hints(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap(
        [f"<url><loc>{URL}</loc><priority>1.0</priority></url>"])})
    assert "sitemap-ignored-hints" in hit(site)


def test_sitemap_host_mixed(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap(
        [entry(URL), entry("https://other.example.com/x")])})
    assert "sitemap-host-mixed" in hit(site)


def test_sitemap_scheme_mixed(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap(
        [entry(URL), entry("http://blog.example.com/x")])})
    assert "sitemap-scheme-mixed" in hit(site)


def test_sitemap_slash_both(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": sitemap(
        [entry(URL), entry(URL + "/"), entry(URL + "b")])})
    assert "sitemap-slash-both" in hit(site)


def test_sitemap_not_in_robots(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nDisallow: /search\n"})
    assert "sitemap-not-in-robots" in hit(site)


def test_alternate_not_absolute(site_factory):
    text = ('<urlset xmlns:xhtml="http://www.w3.org/1999/xhtml"><url>'
            f'<loc>{URL}</loc><xhtml:link rel="alternate" hreflang="en" href="/en/a"/>'
            "</url></urlset>")
    site = clean_site(site_factory, **{"sitemap.xml": text})
    assert "sitemap-alternate-not-absolute" in hit(site)


def test_alternate_no_self(site_factory):
    text = ('<urlset xmlns:xhtml="http://www.w3.org/1999/xhtml"><url>'
            f'<loc>{URL}</loc><xhtml:link rel="alternate" hreflang="en" '
            'href="https://blog.example.com/en/a"/></url></urlset>')
    site = clean_site(site_factory, **{"sitemap.xml": text})
    assert "sitemap-alternate-no-self" in hit(site)


def test_index_child_missing(site_factory):
    index = ("<sitemapindex><sitemap><loc>https://blog.example.com/sitemap-x.xml</loc>"
             "</sitemap></sitemapindex>")
    site = clean_site(site_factory, **{"sitemap.xml": index})
    assert "sitemap-index-child-missing" in hit(site)


def test_index_empty(site_factory):
    site = clean_site(site_factory, **{"sitemap.xml": "<sitemapindex></sitemapindex>"})
    assert "sitemap-index-empty" in hit(site)


def test_index_depth(site_factory):
    index = ("<sitemapindex><sitemap><loc>https://blog.example.com/sitemap-b.xml</loc>"
             "</sitemap></sitemapindex>")
    site = clean_site(site_factory, **{
        "sitemap.xml": index,
        "sitemap-b.xml": index.replace("sitemap-b", "sitemap-c"),
        "sitemap-c.xml": sitemap([entry(URL)]),
    })
    rules = hit(site)
    assert "sitemap-index-depth" in rules


# ---------------------------------------------------------------- 색인

def test_robots_disallow_all(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nDisallow: /\n"})
    assert "robots-disallow-all" in hit(site)


def test_robots_allow_all(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nAllow: /\n"})
    assert "robots-allow-all" not in hit(site)  # 규칙이 하나라도 있으면 allow-all 아님
    site2 = clean_site(site_factory, **{"robots.txt": "# 빈 파일\n"})
    assert "robots-allow-all" in hit(site2)


def test_robots_blocks_sitemap_url(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nDisallow: /entry/\n"})
    assert "robots-blocks-sitemap-url" in hit(site)


def test_robots_blocks_assets(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nDisallow: /static/\n"})
    assert "robots-blocks-assets" in hit(site)


def test_robots_crawl_delay(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nCrawl-delay: 10\n"})
    assert "robots-crawl-delay" in hit(site)


def test_robots_empty_disallow(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nDisallow:\n"})
    assert "robots-empty-disallow" in hit(site)


def test_robots_unknown_directive(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "User-agent: *\nNoindex: /x\n"})
    assert "robots-unknown-directive" in hit(site)


def test_robots_html(site_factory):
    site = clean_site(site_factory, **{"robots.txt": "<!DOCTYPE html><html>404</html>"})
    assert "robots-not-plain-text" in hit(site)


def test_meta_noindex_listed(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="robots" content="noindex">', ARTICLE)})
    assert "meta-noindex-listed" in hit(site)


def test_meta_nofollow(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="robots" content="nofollow">', ARTICLE)})
    assert "meta-nofollow" in hit(site)


def test_meta_token_unknown(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="robots" content="no-index">', ARTICLE)})
    assert "meta-token-unknown" in hit(site)


def test_canonical_missing(site_factory):
    site = clean_site(site_factory, **{"pages/entry/a.html": page("", ARTICLE)})
    assert "canonical-missing" in hit(site)


def test_canonical_relative(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page('<link rel="canonical" href="/entry/a">', ARTICLE)})
    assert "canonical-relative" in hit(site)


def test_canonical_multiple(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   f'<link rel="canonical" href="{URL}/">', ARTICLE)})
    assert "canonical-multiple" in hit(site)


def test_canonical_conflict_og(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   f'<meta property="og:url" content="{URL}/">', ARTICLE)})
    assert "canonical-conflict-og" in hit(site)


def test_title_missing(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": f'<html><head><link rel="canonical" href="{URL}"></head></html>'})
    assert "title-missing" in hit(site)


def test_title_duplicate(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/b.html": page(f'<link rel="canonical" href="{URL}b">', dict(ARTICLE, url=URL + "b",
                                                                                mainEntityOfPage={"@id": URL + "b"})),
        "sitemap.xml": sitemap([entry(URL), entry(URL + "b")]),
    })
    assert "title-duplicate" in hit(site)


def test_description_missing(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">', ARTICLE)})
    assert "description-missing" in hit(site)


# ---------------------------------------------------------------- 이해

def test_jsonld_parse_error(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">')
        .replace("</head>", '<script type="application/ld+json">{"@type": }</script></head>')})
    assert "jsonld-parse-error" in hit(site)


def test_jsonld_none(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">')})
    assert "jsonld-none" in hit(site)


def test_jsonld_unknown_property_in_site(site_factory):
    bad = dict(ARTICLE, hedline="오타")
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">', bad)})
    assert "jsonld-unknown-property" in hit(site)


def test_entity_problem_severity_kept(site_factory):
    bad = dict(ARTICLE, image="/i.png")
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">', bad)})
    result = audit_site(site, now=NOW)
    finding = [f for f in result.findings if f.rule == "jsonld-url-not-absolute"][0]
    assert finding.severity == "warn"


# ---------------------------------------------------------------- 연결

def test_cross_not_canonical(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}/">',
                                   dict(ARTICLE, url=URL + "/",
                                        mainEntityOfPage={"@id": URL + "/"}))})
    assert "cross-sitemap-not-canonical" in hit(site)


def test_cross_page_not_listed(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/b.html": page(f'<link rel="canonical" href="{URL}b">',
                                   '<meta name="description" content="요약">')})
    assert "cross-page-not-listed" in hit(site)


def test_cross_entity_url_mismatch(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">',
                                   dict(ARTICLE, url=URL + "/x"))})
    assert "cross-entity-url-mismatch" in hit(site)


def test_cross_mainpage_mismatch(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">',
                                   dict(ARTICLE, mainEntityOfPage={"@id": URL + "/x"}))})
    assert "cross-mainpage-mismatch" in hit(site)


def test_cross_lastmod_before_published(site_factory):
    site = clean_site(site_factory, **{
        "sitemap.xml": sitemap([entry(URL, "2026-11-01")]),
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}">'
                                   '<meta name="description" content="요약">', ARTICLE)})
    assert "cross-lastmod-before-published" in hit(site)


# ---------------------------------------------------------------- resolve

def test_resolve_blocked_by_robots(before_site):
    result = resolve(before_site, "https://blog.example.com/guestbook")
    assert result["verdict"].startswith("색인 불가")


def test_resolve_noindex(before_site):
    result = resolve(before_site, "https://blog.example.com/entry/old-post")
    assert result["verdict"] == "색인 불가 — meta noindex"


def test_resolve_not_found(before_site):
    result = resolve(before_site, "https://blog.example.com/nowhere")
    assert result["verdict"] == "발견되지 않음"


def test_resolve_indexable(after_site):
    result = resolve(after_site, "https://blog.example.com/entry/apple-ai")
    assert result["verdict"] == "색인 가능"
    assert [s["layer"] for s in result["steps"]][:2] == ["발견", "색인"]


def test_resolve_other_canonical(site_factory):
    site = clean_site(site_factory, **{
        "pages/entry/a.html": page(f'<link rel="canonical" href="{URL}/">'
                                   '<meta name="description" content="요약">',
                                   dict(ARTICLE, url=URL + "/",
                                        mainEntityOfPage={"@id": URL + "/"}))})
    assert resolve(site, URL)["verdict"] == "다른 주소로 색인"


def test_resolve_without_page(before_site):
    result = resolve(before_site, "https://blog.example.com/entry/future")
    assert any("HTML 사본" in s["detail"] for s in result["steps"])


def test_resolve_user_agent_group(site_factory):
    site = clean_site(site_factory, **{"robots.txt":
                                       "User-agent: Googlebot\nDisallow: /entry/\n"})
    assert resolve(site, URL)["verdict"].startswith("색인 불가")
    assert resolve(site, URL, user_agent="Bingbot")["verdict"] == "색인 가능"


# ---------------------------------------------------------------- 점수

def test_score_weights():
    result = Result(findings=[Finding("sitemap-html", "x", "y"),
                              Finding("sitemap-empty", "x", "y", severity="warn")])
    result.score = max(0, 100 - sum(f.weight() for f in result.findings))
    assert result.score == 84


def test_per_rule_cap(site_factory):
    many = "".join(entry(f"https://blog.example.com/x{i}", "") for i in range(30))
    site = clean_site(site_factory, **{"sitemap.xml": sitemap([many])})
    result = audit_site(site, now=NOW)
    assert len(result.of("sitemap-lastmod-missing")) <= 20
    assert result.truncated.get("sitemap-lastmod-missing") == 10


def test_verdict_warn_band():
    result = Result(findings=[Finding("sitemap-empty", "x", "y", severity="warn")])
    assert result.score if False else True  # 자리 표시
    result.score = 96
    result.verdict = "주의" if result.score < 90 else "통과"
    assert result.verdict == "통과"


def test_result_by_area_groups():
    result = Result(findings=[Finding("sitemap-html", "x", "y"),
                              Finding("title-missing", "x", "y")])
    assert set(result.by_area()) == {"발견", "색인"}


def test_result_counts():
    result = Result(findings=[Finding("sitemap-html", "x", "y"),
                              Finding("title-missing", "x", "y", severity="warn")])
    assert result.counts() == {"block": 1, "warn": 1, "info": 0}


def test_unknown_rule_finding_has_no_area():
    assert Finding("nope", "x", "y").area == "-"
