"""감사 — 맥락(호스트·스킴·Origin·시각)과 점수·판정, 파일·URL 입력."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from conftest import AT, HOST, ORIGIN, SCHEME, codes, make_audit, make_headers

from headers_guard import audit as audit_mod
from headers_guard.audit import AuditError, audit_file, audit_text, fetch_headers, normalize_context

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "examples/before/headers-bad.txt"
AFTER = ROOT / "examples/after/headers-good.txt"


def test_after_example_is_clean_100():
    a = audit_file(AFTER, host=HOST, scheme=SCHEME, origin=ORIGIN, now=AT)
    assert a.score == 100 and a.verdict == "pass"
    assert a.findings == []
    assert a.counts() == {"block": 0, "warn": 0, "info": 0}


def test_before_example_scores_zero_hold():
    a = audit_file(BEFORE, host=HOST, scheme=SCHEME, origin=ORIGIN, now=AT)
    assert a.score == 0 and a.verdict == "hold"
    c = codes(a)
    for rid in ("csp-unsafe-inline-script", "csp-wildcard-script", "cookie-missing-secure",
                "cookie-session-missing-httponly", "cors-wildcard-with-credentials",
                "hsts-max-age-short", "frame-ancestors-star", "frame-xfo-allow-from",
                "mime-nosniff-missing", "referrer-unsafe-url", "disc-server-version",
                "disc-x-powered-by", "legacy-xss-protection-on", "legacy-feature-policy",
                "cache-public-with-cookie", "csp-http-script", "csp-unsafe-inline-style",
                "csp-object-src-missing", "csp-base-uri-missing", "csp-form-action-missing",
                "permission-missing", "coop-missing", "coep-missing", "corp-missing"):
        assert rid in c, rid
    assert "disc-server-present" not in c  # 버전이 있으면 version 규칙만
    assert a.counts()["block"] >= 5


def test_empty_input_is_no_headers_hold():
    a = audit_text("")
    assert a.score == 75 and a.verdict == "hold"
    assert codes(a) == {"parse-no-headers"}


def test_malformed_input_counts_lines():
    a = audit_text("HTTP/1.1 200 OK\nContent-Type: text/html; charset=utf-8\nnot a header\n", name="x")
    assert "parse-malformed-line" in codes(a)
    assert a.hs.notes["malformed"] == 1


def test_json_input_goes_through_audit():
    text = json.dumps({"Content-Type": "text/html; charset=utf-8",
                       "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload"})
    a = audit_text(text, host=HOST, scheme="https")
    assert a.hs.source_format == "json"
    assert "hsts-missing" not in codes(a)
    assert "csp-missing" in codes(a)


def test_context_host_only_affects_cookie_domain():
    headers = {"overrides": {"Set-Cookie": "a=1; Domain=other.example.com; Path=/; Secure; HttpOnly; SameSite=Lax"}}
    a = make_audit(**headers)
    assert "cookie-domain-mismatch" in codes(a)
    b = make_audit(ctx={"host": "www.other.example.com"}, **headers)
    assert "cookie-domain-mismatch" not in codes(b)


def test_context_scheme_http_flags_hsts_over_http():
    a = make_audit(ctx={"scheme": "http"})
    assert "hsts-over-http" in codes(a)
    assert "hsts-over-http" not in codes(make_audit())


def test_context_origin_reflection_and_vary():
    add = [("Access-Control-Allow-Origin", ORIGIN)]
    a = make_audit(add=add)
    assert "cors-reflected-origin" in codes(a) and "cors-missing-vary-origin" in codes(a)
    b = make_audit(add=add + [("Vary", "Origin")])
    assert "cors-reflected-origin" in codes(b)
    assert "cors-missing-vary-origin" not in codes(b)
    c = make_audit(add=add, ctx={"origin": None})
    assert "cors-reflected-origin" not in codes(c)


def test_context_now_controls_cookie_expiry_and_lifetime():
    cookie = "a=1; Path=/; Secure; HttpOnly; SameSite=Lax; Expires=Tue, 22 Dec 2026 00:05:00 GMT"
    a = make_audit(overrides={"Set-Cookie": cookie})
    assert "cookie-expired" not in codes(a)
    b = make_audit(overrides={"Set-Cookie": cookie}, ctx={"now": "2026-12-22T00:10:00Z"})
    assert "cookie-expired" in codes(b)
    long_lived = make_audit(overrides={"Set-Cookie": "a=1; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=40000000"})
    assert "cookie-lifetime-over-400d" in codes(long_lived)


def test_findings_dedupe_same_rule_same_message_but_not_different_names():
    a = make_audit(overrides={"Set-Cookie": ["a=1; Path=/", "b=2; Path=/"]})
    secure_msgs = [f.message for f in a.findings if f.id == "cookie-missing-secure"]
    assert sorted(secure_msgs) == ["a", "b"]


def test_normalize_context():
    assert normalize_context("https://Shop.Example.com/path?x=1", "", "") == ("shop.example.com", "https", None)
    assert normalize_context("shop.example.com:8443", "HTTPS", "https://app.example.com/") == (
        "shop.example.com", "https", "https://app.example.com")
    assert normalize_context("", "", "") == (None, None, None)
    with pytest.raises(ValueError):
        normalize_context("", "ftp", "")
    with pytest.raises(ValueError):
        normalize_context("", "", "not-an-origin")


def test_parse_when_formats():
    assert audit_mod.parse_when("2026-12-22").isoformat() == "2026-12-22T00:00:00+00:00"
    assert audit_mod.parse_when("2026-12-22T09:00:00Z").isoformat() == "2026-12-22T09:00:00+00:00"
    with pytest.raises(ValueError):
        audit_mod.parse_when("yesterday")


def test_audit_file_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        audit_file(tmp_path / "nope.txt")
    with pytest.raises(AuditError):
        audit_file(tmp_path)
    gbk = tmp_path / "gbk.txt"
    gbk.write_bytes("X-A: 1\nX-B: café\n".encode("latin-1"))
    a = audit_file(gbk)
    assert a.hs.first("x-b") == "café"


def test_fetch_headers_with_mock_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(301, headers={"Location": "https://final.example.test/"})
        return httpx.Response(200, headers=[
            ("Strict-Transport-Security", "max-age=31536000; includeSubDomains; preload"),
            ("Set-Cookie", "a=1; Secure; HttpOnly; SameSite=Lax"),
            ("Set-Cookie", "b=2; Secure; HttpOnly; SameSite=Lax"),
        ])

    transport = httpx.MockTransport(handler)
    a = fetch_headers("https://start.example.test/start", transport=transport, now=AT)
    assert a.http_status == 200
    assert a.redirects == 1
    assert a.source_url == "https://final.example.test/"
    assert a.context.host == "final.example.test" and a.context.scheme == "https"
    assert len(a.cookies) == 2
    assert "hsts-missing" not in codes(a)


def test_fetch_headers_blocks_private_and_bad_scheme():
    with pytest.raises(AuditError):
        fetch_headers("http://127.0.0.1/")
    with pytest.raises(AuditError):
        fetch_headers("http://localhost/")
    with pytest.raises(AuditError):
        fetch_headers("ftp://example.com/")
    with pytest.raises(AuditError):
        fetch_headers("https:///nohost")


def test_fetch_headers_allows_private_with_flag_and_transport():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers={"Content-Type": "text/html"}))
    a = fetch_headers("http://127.0.0.1:8080/", allow_private=True, transport=transport, now=AT)
    assert a.http_status == 200 and a.context.host == "127.0.0.1" and a.context.scheme == "http"
    assert "hsts-over-http" not in codes(a)  # HSTS 없음 → over-http 규칙은 헤더가 있을 때만
