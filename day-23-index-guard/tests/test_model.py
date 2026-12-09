"""URL 정규화 · 시간 · 사이트 요약 — 판단이 아니라 좌표를 검증한다."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from index_guard.model import (Site, derive_url, host_of, is_absolute, is_encoded, normalize,
                               now_utc, parse_w3c, path_of)


@pytest.mark.parametrize("url", [
    "https://Example.com/a",
    "HTTPS://example.com/a",
    "https://example.com:443/a",
    "https://example.com/a#frag",
])
def test_normalize_collapses_host_forms(url):
    assert normalize(url) == "https://example.com/a"


def test_normalize_keeps_query_and_slash():
    assert normalize("https://e.com/a/?q=1") == "https://e.com/a/?q=1"
    assert normalize("https://e.com/A") == "https://e.com/A"


def test_normalize_keeps_custom_port():
    assert normalize("https://e.com:8443/a") == "https://e.com:8443/a"


def test_normalize_drops_fragment_only():
    assert normalize("https://e.com/a?b=1#x") == "https://e.com/a?b=1"


def test_normalize_root_adds_slash():
    assert normalize("https://e.com") == "https://e.com/"


@pytest.mark.parametrize("url,expected", [
    ("https://e.com", True),
    ("http://e.com/x", True),
    ("/entry/x", False),
    ("ftp://e.com/x", False),
    ("entry/x", False),
    ("//e.com/x", False),
])
def test_is_absolute(url, expected):
    assert is_absolute(url) is expected


@pytest.mark.parametrize("url,expected", [
    ("https://e.com/a", "e.com"),
    ("https://E.com:8443/a", "e.com"),
    ("https://e.com/", "e.com"),
])
def test_host_of(url, expected):
    assert host_of(url) == expected


def test_path_of_with_query():
    assert path_of("https://e.com/a/b?c=1") == "/a/b?c=1"
    assert path_of("https://e.com/a/b?c=1", with_query=False) == "/a/b"


def test_path_of_root():
    assert path_of("https://e.com") == "/"


@pytest.mark.parametrize("url,expected", [
    ("https://e.com/a", True),
    ("https://e.com/%EA%B0%80", True),
    ("https://e.com/공백", False),
    ("https://e.com/a b", False),
    ("https://e.com/a|b", False),
])
def test_is_encoded(url, expected):
    assert is_encoded(url) is expected


@pytest.mark.parametrize("rel,expected", [
    ("pages/index.html", "https://h.com/"),
    ("pages/entry/x.html", "https://h.com/entry/x"),
    ("entry/x.html", "https://h.com/entry/x"),
    ("pages/a/b.htm", "https://h.com/a/b"),
])
def test_derive_url(rel, expected):
    assert derive_url(rel, "h.com") == expected


@pytest.mark.parametrize("text,issue", [
    ("2026-12-09", None),
    ("2026-12-09T10:00:00+09:00", None),
    ("2026-12-09T01:00:00Z", None),
    ("2026-12-09T01:00:00", "no-timezone"),
    ("2026.12.09", "bad-format"),
    ("2026/12/09", "bad-format"),
    ("", "empty"),
    ("yesterday", "bad-format"),
])
def test_parse_w3c_issues(text, issue):
    _, problem = parse_w3c(text)
    assert problem == issue


def test_parse_w3c_value():
    moment, problem = parse_w3c("2026-12-09T10:00:00+09:00")
    assert problem is None
    assert moment.astimezone(timezone.utc).hour == 1


def test_parse_w3c_date_only_is_utc_midnight():
    moment, _ = parse_w3c("2026-12-09")
    assert moment == datetime(2026, 12, 9, tzinfo=timezone.utc)


def test_now_is_utc():
    assert now_utc().tzinfo is timezone.utc


def test_site_summary_counts_unique_urls():
    site = Site(root=".", host="e.com")
    summary = site.summary()
    assert summary["urls"] == 0 and summary["pages"] == 0


def test_site_is_listed_matches_scheme_loosely():
    from index_guard.model import SitemapDoc, SitemapEntry

    entry = SitemapEntry(loc="http://e.com/a", sitemap="s.xml")
    doc = SitemapDoc(rel="s.xml", path="s.xml", entries=[entry])
    site = Site(root=".", sitemaps=[doc], host="e.com")
    assert site.is_listed("https://e.com/a") is True
    assert site.is_listed("https://e.com/b") is False
