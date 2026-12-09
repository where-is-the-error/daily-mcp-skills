"""예제 폴더 — before 는 보류, after 는 통과. 숫자를 고정한다."""

from __future__ import annotations

from index_guard.audit import audit_site, compare
from index_guard.loader import load_site
from conftest import AFTER, BEFORE, NOW


def test_before_score_and_verdict():
    result = audit_site(load_site(BEFORE), now=NOW)
    assert (result.score, result.verdict) == (0, "보류")


def test_after_score_and_verdict():
    result = audit_site(load_site(AFTER), now=NOW)
    assert (result.score, result.verdict) == (100, "통과")


def test_before_counts():
    counts = audit_site(load_site(BEFORE), now=NOW).counts()
    assert counts["block"] == 7, counts
    assert counts["warn"] >= 18
    assert counts["info"] >= 8


def test_before_has_every_area():
    result = audit_site(load_site(BEFORE), now=NOW)
    assert set(result.by_area()) == {"발견", "색인", "이해", "연결"}


def test_before_sitemap_shape():
    site = load_site(BEFORE)
    summary = site.summary()
    assert summary["sitemaps"] == 2
    assert summary["urls"] == 10
    assert summary["pages"] == 6


def test_after_sitemap_shape():
    summary = load_site(AFTER).summary()
    assert summary["sitemaps"] == 1
    assert summary["urls"] == 4
    assert summary["pages"] == 4


def test_compare_numbers():
    diff = compare(audit_site(load_site(BEFORE), now=NOW), audit_site(load_site(AFTER), now=NOW))
    assert diff["delta"] == 100
    assert len(diff["resolved"]) == 32
    assert diff["introduced"] == []
    assert diff["kept"] == []


def test_after_every_page_has_entity():
    for page in load_site(AFTER).pages:
        assert page.entities, page.rel
        assert page.canonical, page.rel
        assert page.description, page.rel


def test_before_block_rules_are_the_expected_seven():
    result = audit_site(load_site(BEFORE), now=NOW)
    blocks = {f.rule for f in result.findings if f.severity == "block"}
    assert blocks == {
        "sitemap-index-child-missing",
        "robots-blocks-sitemap-url",
        "meta-noindex-listed",
        "jsonld-required-missing",
        "jsonld-parse-error",
        "cross-sitemap-not-canonical",
    }
