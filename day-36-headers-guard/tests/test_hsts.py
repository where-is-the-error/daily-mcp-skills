"""HSTS — max-age·includeSubDomains·preload·중복·모르는 지시어."""

from __future__ import annotations

from headers_guard.hsts import parse_hsts


def test_missing():
    h = parse_hsts([])
    assert h.present is False and h.max_age is None and h.duplicate_headers is False


def test_full_header():
    h = parse_hsts(["max-age=31536000; includeSubDomains; preload"])
    assert h.present and h.max_age == 31536000
    assert h.include_subdomains and h.preload
    assert h.unknown_directives == [] and not h.max_age_invalid
    assert h.ok_max_age == 31536000


def test_case_insensitive_directives_and_spaces():
    h = parse_hsts(["MAX-AGE=63072000 ; IncludeSubdomains ; PRELOAD"])
    assert h.max_age == 63072000 and h.include_subdomains and h.preload


def test_zero_and_invalid():
    assert parse_hsts(["max-age=0"]).max_age == 0
    bad = parse_hsts(["max-age=abc"])
    assert bad.max_age_invalid and bad.max_age is None
    quoted = parse_hsts(['max-age="31536000"'])
    assert quoted.max_age == 31536000
    neg = parse_hsts(["max-age=-1"])
    assert neg.max_age_invalid


def test_missing_and_empty_and_unknown():
    h = parse_hsts(["includeSubDomains"])
    assert h.max_age_present is False and h.include_subdomains
    assert not h.max_age_invalid
    empty = parse_hsts(["   "])
    assert empty.empty is True
    unknown = parse_hsts(["max-age=100; foo=bar; preloadx"])
    assert unknown.unknown_directives == ["foo=bar", "preloadx"]


def test_duplicate_headers_and_directives():
    h = parse_hsts(["max-age=100", "max-age=200"])
    assert h.duplicate_headers is True and h.max_age == 100
    d = parse_hsts(["max-age=100; max-age=200"])
    assert d.directives_duplicate == ["max-age"] and d.max_age == 100
