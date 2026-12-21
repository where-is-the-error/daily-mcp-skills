"""Set-Cookie — 값은 가리고 속성·수명·크기·접두 조건만."""

from __future__ import annotations

from datetime import datetime, timezone

from headers_guard.cookies import (Cookie, domain_covers, is_public_suffix, parse_cookie,
                                    parse_cookies, valid_cookie_name)

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def test_parse_full_cookie_and_value_masked():
    c = parse_cookie("session_id=super-secret-token; Domain=.example.com; Path=/; "
                     "Max-Age=3600; Secure; HttpOnly; SameSite=Lax; Priority=High")
    assert c.name == "session_id" and c.valid_pair
    assert c.value_len == len("super-secret-token")
    assert c.value_preview == "«18자 가림»"
    text = c.attributes_text()
    assert "super-secret-token" not in text
    assert c.domain == ".example.com" and c.domain_stripped == "example.com"
    assert c.path == "/" and c.max_age == 3600 and c.secure and c.httponly
    assert c.samesite == "lax" and c.samesite_raw == "Lax"
    assert c.priority == "high"
    assert c.session_like is True
    assert c.lifetime_seconds(NOW) == 3600
    assert c.expired(NOW) is False


def test_expires_parsing_and_expiry():
    c = parse_cookie("a=1; Expires=Tue, 01 Jan 2020 00:00:00 GMT")
    assert c.expires == datetime(2020, 1, 1, tzinfo=timezone.utc)
    assert c.expired(NOW) is True
    future = parse_cookie("a=1; Expires=Tue, 01 Jan 2030 00:00:00 GMT")
    assert future.expired(NOW) is False
    assert future.lifetime_seconds(NOW) > 0


def test_max_age_zero_or_negative_is_expired():
    assert parse_cookie("a=1; Max-Age=0").expired(NOW) is True
    assert parse_cookie("a=1; Max-Age=-5").expired(NOW) is True
    c = parse_cookie("a=1; Max-Age=10; Expires=Tue, 01 Jan 2030 00:00:00 GMT")
    assert c.max_age == 10 and c.expires is not None
    assert c.lifetime_seconds(NOW) == 10  # Max-Age 가 이긴다


def test_session_cookie_lifetime_none():
    c = parse_cookie("theme=dark; Path=/")
    assert c.lifetime_seconds(NOW) is None
    assert c.expired(NOW) is False
    assert c.session_like is False
    assert c.attributes_text() == "Path=/"


def test_samesite_and_invalid_attributes():
    c = parse_cookie("a=1; SameSite=bogus; Max-Age=abc; Expires=not a date; Foo=bar; Secure=1")
    assert c.samesite_raw == "bogus" and c.samesite == "bogus"
    assert any("max-age=abc" in x for x in c.invalid_attrs)
    assert any("expires=not a date" in x for x in c.invalid_attrs)
    assert c.unknown_attrs == ["Foo=bar"]
    assert "Secure=1" in c.invalid_attrs
    assert c.secure is False and "Secure" not in c.attributes_text()


def test_duplicate_attrs_and_empty_attr():
    c = parse_cookie("a=1; Path=/; Path=/x; Secure; ; HttpOnly")
    assert c.duplicate_attrs == ["path"]
    assert c.path == "/" and c.httponly
    assert "(빈 속성)" in c.invalid_attrs


def test_invalid_pair_and_empty_name():
    c = parse_cookie("just-a-name; Secure")
    assert c.valid_pair is False and c.name == "just-a-name"
    e = parse_cookie("=value; Secure")
    assert e.valid_pair is False and e.name == ""
    assert parse_cookie("").valid_pair is False


def test_size_bytes_utf8():
    c = parse_cookie("a=" + "가" * 10)
    assert c.size == len("a=".encode()) + 10 * 3
    assert c.value_len == 10


def test_partitioned_and_priority():
    c = parse_cookie("a=1; Partitioned; Secure; Priority=Low")
    assert c.partitioned and c.priority == "low"


def test_valid_cookie_name():
    assert valid_cookie_name("session_id-1") and valid_cookie_name("__Host-sid")
    assert not valid_cookie_name("bad name") and not valid_cookie_name("a;b") and not valid_cookie_name("")


def test_public_suffix_and_domain_covers():
    assert is_public_suffix(".com") and is_public_suffix("co.kr") and is_public_suffix("localhost")
    assert not is_public_suffix("example.com") and not is_public_suffix("shop.example.co.kr")
    assert domain_covers("shop.example.com", ".example.com")
    assert domain_covers("example.com", "example.com")
    assert not domain_covers("shop.example.com", "other.com")
    assert not domain_covers("shop.example.com", "")


def test_parse_cookies_keeps_order_and_separate_values():
    cookies = parse_cookies(["a=1", "b=2; Secure"])
    assert [c.name for c in cookies] == ["a", "b"]
    assert isinstance(cookies[0], Cookie)
