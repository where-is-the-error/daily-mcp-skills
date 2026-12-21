"""프레임·Referrer·Permissions·교차출처·CORS·MIME·노출·폐기·캐시 파싱."""

from __future__ import annotations

from headers_guard.http_hdrs import parse_headers_text
from headers_guard.policy_headers import (DEPRECATED_FEATURES, analyze_facts, is_cors_origin_valid,
                                           parse_permissions)


def facts_of(text: str):
    return analyze_facts(parse_headers_text(text))


def test_xfo_values_and_conflict():
    f = facts_of("X-Frame-Options: DENY\nX-Frame-Options: SAMEORIGIN\n")
    assert f.xfo_kinds == ["deny", "sameorigin"] and f.xfo_conflict is True
    g = facts_of("X-Frame-Options: ALLOW-FROM https://a.test\n")
    assert g.xfo_kinds == ["allow-from"] and g.xfo_allow_from == ["https://a.test"]
    h = facts_of("X-Frame-Options: bogus\n")
    assert h.xfo_kinds == ["invalid"] and h.xfo_invalid == ["bogus"]


def test_referrer_effective_last_recognized_and_invalid():
    f = facts_of("Referrer-Policy: unsafe-url, strict-origin-when-cross-origin\n")
    assert f.referrer_effective == "strict-origin-when-cross-origin"
    assert f.referrer_multiple is True and f.referrer_invalid == []
    g = facts_of("Referrer-Policy: nope\nReferrer-Policy: no-referrer\n")
    assert g.referrer_effective == "no-referrer"
    assert g.referrer_invalid == ["nope"] and g.referrer_multiple is True
    assert facts_of("Referrer-Policy:   ").referrer_effective is None


def test_permissions_parse_valid_and_wildcard():
    feats, wildcard, malformed, deprecated, dups, _, empty = parse_permissions(
        ["camera=(), microphone=(self), geolocation=* , usb=(\"https://a.test\")"])
    assert empty is False
    assert set(feats) == {"camera", "microphone", "geolocation", "usb"}
    assert wildcard == ["geolocation"]
    assert malformed == []
    assert set(DEPRECATED_FEATURES) >= {"interest-cohort"}
    assert dups == []


def test_permissions_malformed_deprecated_duplicate_empty():
    feats, wildcard, malformed, deprecated, dups, _, empty = parse_permissions(
        ["camera=self, microphone=(), interest-cohort=(), camera=(), camera=()"])
    assert "camera=self" in malformed  # 괄호 없음
    assert deprecated == ["interest-cohort"]
    assert dups == ["camera"]
    assert feats["camera"] == "()"
    assert empty is False
    *_, empty2 = parse_permissions(["   "])
    assert empty2 is True


def test_cross_origin_states():
    f = facts_of("Cross-Origin-Opener-Policy: same-origin\n"
                 "Cross-Origin-Embedder-Policy: require-corp\n"
                 "Cross-Origin-Resource-Policy: same-site\n")
    assert f.coop_state == "valid" and f.coep_state == "valid" and f.corp_state == "valid"
    g = facts_of("Cross-Origin-Opener-Policy: unsafe-none\n"
                 "Cross-Origin-Embedder-Policy: boring\n"
                 "Cross-Origin-Resource-Policy: weird\n")
    assert g.coop_state == "unsafe-none"
    assert g.coep_state == "invalid" and g.coep_invalid == ["boring"]
    assert g.corp_state == "invalid" and g.corp_invalid == ["weird"]
    h = facts_of("Content-Type: text/html\n")
    assert h.coop_state == "missing" and h.coep_state == "missing" and h.corp_state == "missing"


def test_cors_facts():
    f = facts_of("Access-Control-Allow-Origin: *\nAccess-Control-Allow-Origin: https://a.test\n"
                 "Access-Control-Allow-Credentials: True\nAccess-Control-Allow-Methods: GET, *\n"
                 "Access-Control-Allow-Headers: *\nVary: Accept-Encoding, Origin\n")
    assert f.cors_multiple is True
    assert f.acac_present and f.acac_true
    assert f.acam_values == ["GET, *"] and f.acah_values == ["*"]
    assert f.vary_tokens == ["accept-encoding", "origin"]
    g = facts_of("Access-Control-Allow-Origin: not-an-origin\n")
    assert g.cors_invalid_origin == ["not-an-origin"]
    assert is_cors_origin_valid("*") and is_cors_origin_valid("null")
    assert is_cors_origin_valid("https://a.test:8443") and not is_cors_origin_valid("a.test")


def test_mime_facts():
    f = facts_of("X-Content-Type-Options: nosniff\nContent-Type: text/html; charset=UTF-8\n")
    assert f.xcto_state == "nosniff"
    assert f.content_type_media == "text/html" and f.content_type_charset == "utf-8"
    g = facts_of("X-Content-Type-Options: sniff\nContent-Type: application/json\n")
    assert g.xcto_state == "invalid" and g.content_type_charset is None
    h = facts_of("X-Content-Type-Options: nosniff\n")
    assert h.content_type is None


def test_disclosure_and_legacy_facts():
    f = facts_of("Server: nginx/1.18.0\nServer: edge\nX-Powered-By: Express\n"
                 "X-AspNet-Version: 4.0\nX-AspNetMvc-Version: 5.2\nX-Generator: CMS\n"
                 "Via: 1.1 proxy\nX-Debug: 1\nX-XSS-Protection: 1; mode=block\n"
                 "Expect-CT: max-age=0\nPublic-Key-Pins: pin-sha256=\"x\"\nFeature-Policy: camera 'none'\n")
    assert f.server_values == ["nginx/1.18.0", "edge"]
    assert f.server_versioned == ["nginx/1.18.0"]
    assert f.x_powered_by == ["Express"]
    assert f.aspnet_versions == ["4.0", "5.2"]
    assert f.x_generator == ["CMS"] and f.x_debug == ["1"]
    assert f.xss_protection_values == ["1; mode=block"]
    assert f.expect_ct == ["max-age=0"] and f.pkp and f.feature_policy


def test_cache_control_facts():
    f = facts_of("Cache-Control: public, max-age=3600, s-maxage=60\nPragma: no-cache\n")
    assert f.cache_directives == {"public": None, "max-age": "3600", "s-maxage": "60"}
    assert f.pragma_values == ["no-cache"]
    g = facts_of("Cache-Control: private, no-store\n")
    assert "private" in g.cache_directives and "no-store" in g.cache_directives
