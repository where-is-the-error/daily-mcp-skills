"""규칙 배터리 — 116종 각각을 실제로 걸리게 하는 헤더 한 벌, 그리고 깨끗한 기준은 0건.

기준선(CLEAN_HEADERS)은 100/100 · 통과 · 걸리는 규칙 0 이다. 각 사례는 기준선에서 헤더 하나를
바꾸거나 더해 대상 규칙이 실제로 걸리는지 본다.
"""

from __future__ import annotations

import pytest
from conftest import CLEAN_CSP, make_audit, codes

from headers_guard import rules


def _csp(value: str) -> dict:
    return {"overrides": {"Content-Security-Policy": value}}


def _csp_replaced(old: str, new: str) -> dict:
    return {"overrides": {"Content-Security-Policy": CLEAN_CSP.replace(old, new)}}


def _add(name: str, value: str) -> dict:
    return {"add": [(name, value)]}


def _override(name: str, value) -> dict:
    return {"overrides": {name: value}}


def _remove(name: str) -> dict:
    return {"remove": [name]}


COOKIE_OK = "Path=/; Secure; HttpOnly; SameSite=Lax"
COOKIE_NOHOST = "a=1; " + COOKIE_OK
CORS_ORIGIN = "https://app.example.com"

RULE_CASES: dict[str, dict] = {
    # ---------------------------------------------------------------- parse
    "parse-no-headers": {"raw": ""},
    "parse-malformed-line": {"raw": "HTTP/1.1 200 OK\nX-A: 1\nthis line is not a header\n"},
    "parse-obs-fold": {"raw": "HTTP/1.1 200 OK\nX-A: one\n  two\n"},
    "parse-multiple-blocks": {"raw": "HTTP/1.1 301 Moved\nLocation: /x\n\nHTTP/1.1 200 OK\nX-A: 1\n"},

    # ---------------------------------------------------------------- csp
    "csp-missing": _remove("Content-Security-Policy"),
    "csp-report-only-only": {"remove": ["Content-Security-Policy"],
                             "add": [("Content-Security-Policy-Report-Only",
                                      "default-src 'none'; script-src 'self'")]},
    "csp-obsolete-x-header": _add("X-Content-Security-Policy", "default-src 'self'"),
    "csp-malformed-policy": _csp(" ; "),
    "csp-script-unrestricted": _csp("img-src 'self'; style-src 'self'"),
    "csp-unsafe-inline-script": _csp("default-src 'none'; script-src 'self' 'unsafe-inline'"),
    "csp-unsafe-inline-ignored": _csp("default-src 'none'; script-src 'nonce-abc' 'unsafe-inline'"),
    "csp-unsafe-eval": _csp("default-src 'none'; script-src 'self' 'unsafe-eval'"),
    "csp-wildcard-script": _csp("default-src 'none'; script-src https:"),
    "csp-data-script": _csp("default-src 'none'; script-src data:"),
    "csp-wildcard-subdomain-script": _csp("default-src 'none'; script-src *.example.com"),
    "csp-http-script": _csp("default-src 'none'; script-src http://cdn.example.com"),
    "csp-strict-dynamic-without-nonce": _csp("default-src 'none'; script-src 'strict-dynamic' https:"),
    "csp-unsafe-inline-style": _csp("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'"),
    "csp-object-src-missing": _csp("default-src 'self'; script-src 'self'"),
    "csp-base-uri-missing": _csp("default-src 'none'; script-src 'self'; object-src 'none'"),
    "csp-base-uri-wildcard": _csp("default-src 'none'; script-src 'self'; object-src 'none'; base-uri *"),
    "csp-form-action-missing": _csp("default-src 'none'; script-src 'self'; object-src 'none'; base-uri 'none'"),
    "csp-form-action-wildcard": _csp("default-src 'none'; script-src 'self'; object-src 'none'; "
                                     "base-uri 'none'; form-action *"),
    "csp-upgrade-insecure-missing": _csp("default-src 'none'; script-src 'self'; object-src 'none'; "
                                         "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
                                         "report-uri /r"),
    "csp-report-missing": _csp(CLEAN_CSP.replace("; report-uri /csp-report", "")),
    "csp-none-with-others": _csp("default-src 'none' 'self'; script-src 'self'"),
    "csp-duplicate-directive": _csp("default-src 'none'; script-src 'self'; script-src 'self'"),
    "csp-unknown-directive": _csp("default-src 'none'; script-src 'self'; frobnicate 'self'"),
    "csp-deprecated-directive": _csp("default-src 'none'; script-src 'self'; block-all-mixed-content"),
    "csp-unquoted-keyword": _csp("default-src 'none'; script-src self"),
    "csp-unknown-keyword": _csp("default-src 'none'; script-src 'unsafe-inlin'"),
    "csp-empty-part": _csp("default-src 'none';; script-src 'self'"),

    # ---------------------------------------------------------------- hsts
    "hsts-missing": _remove("Strict-Transport-Security"),
    "hsts-max-age-zero": _override("Strict-Transport-Security", "max-age=0; includeSubDomains; preload"),
    "hsts-max-age-missing": _override("Strict-Transport-Security", "includeSubDomains; preload"),
    "hsts-max-age-invalid": _override("Strict-Transport-Security", "max-age=abc; includeSubDomains; preload"),
    "hsts-max-age-short": _override("Strict-Transport-Security", "max-age=86400; includeSubDomains; preload"),
    "hsts-max-age-under-year": _override("Strict-Transport-Security", "max-age=15552000; includeSubDomains; preload"),
    "hsts-include-subdomains-missing": _override("Strict-Transport-Security", "max-age=31536000; preload"),
    "hsts-preload-missing": _override("Strict-Transport-Security", "max-age=31536000; includeSubDomains"),
    "hsts-duplicate": _override("Strict-Transport-Security",
                                ["max-age=31536000; includeSubDomains; preload",
                                 "max-age=31536000; includeSubDomains; preload"]),
    "hsts-unknown-directive": _override("Strict-Transport-Security",
                                        "max-age=31536000; includeSubDomains; preload; foo=1"),
    "hsts-over-http": {"ctx": {"scheme": "http"}},

    # ---------------------------------------------------------------- cookie
    "cookie-missing-secure": _override("Set-Cookie", "session_id=abc; Path=/; HttpOnly; SameSite=Lax"),
    "cookie-missing-httponly": _override("Set-Cookie", "theme=dark; Path=/; Secure; SameSite=Lax"),
    "cookie-session-missing-httponly": _override("Set-Cookie", "session_id=abc; Path=/; Secure; SameSite=Lax"),
    "cookie-samesite-missing": _override("Set-Cookie", "session_id=abc; Path=/; Secure; HttpOnly"),
    "cookie-samesite-invalid": _override("Set-Cookie", "session_id=abc; Path=/; Secure; HttpOnly; SameSite=Weird"),
    "cookie-samesite-none-without-secure": _override("Set-Cookie", "sid=abc; Path=/; HttpOnly; SameSite=None"),
    "cookie-samesite-none": _override("Set-Cookie", "sid=abc; Path=/; Secure; HttpOnly; SameSite=None"),
    "cookie-prefix-secure-missing": _override("Set-Cookie", "__Secure-sid=abc; Path=/; HttpOnly; SameSite=Lax"),
    "cookie-prefix-host-violation": _override("Set-Cookie", "__Host-sid=abc; Domain=example.com; " + COOKIE_OK),
    "cookie-domain-public-suffix": _override("Set-Cookie", COOKIE_NOHOST.replace("Path=/", "Domain=.com; Path=/")),
    "cookie-domain-mismatch": _override("Set-Cookie", COOKIE_NOHOST.replace("Path=/", "Domain=other.com; Path=/")),
    "cookie-domain-leading-dot": _override("Set-Cookie", COOKIE_NOHOST.replace("Path=/", "Domain=.example.com; Path=/")),
    "cookie-lifetime-over-400d": _override("Set-Cookie", COOKIE_NOHOST + "; Max-Age=40000000"),
    "cookie-expired": _override("Set-Cookie", COOKIE_NOHOST + "; Max-Age=0"),
    "cookie-duplicate-name": _override("Set-Cookie", [COOKIE_NOHOST, "a=2; Path=/x; Secure; HttpOnly; SameSite=Lax"]),
    "cookie-invalid-name": _override("Set-Cookie", "bad name=1; " + COOKIE_OK),
    "cookie-invalid-pair": _override("Set-Cookie", "justname; Secure; HttpOnly; SameSite=Lax"),
    "cookie-too-large": _override("Set-Cookie", "a=" + "x" * 4100 + "; " + COOKIE_OK),
    "cookie-partitioned-without-secure": _override("Set-Cookie", "a=1; Path=/; HttpOnly; SameSite=Lax; Partitioned"),

    # ---------------------------------------------------------------- frame
    "frame-no-protection": {"remove": ["X-Frame-Options"],
                            "overrides": {"Content-Security-Policy": CLEAN_CSP.replace(
                                "frame-ancestors 'none'; ", "")}},
    "frame-ancestors-star": _csp_replaced("frame-ancestors 'none'", "frame-ancestors *"),
    "frame-ancestors-http": _csp_replaced("frame-ancestors 'none'", "frame-ancestors http:"),
    "frame-ancestors-invalid": _csp_replaced("frame-ancestors 'none'", "frame-ancestors self"),
    "frame-xfo-invalid": _override("X-Frame-Options", "bogus"),
    "frame-xfo-allow-from": _override("X-Frame-Options", "ALLOW-FROM https://partner.test"),
    "frame-xfo-duplicate-conflict": _override("X-Frame-Options", ["DENY", "SAMEORIGIN"]),
    "frame-xfo-conflict-csp": _override("X-Frame-Options", "SAMEORIGIN"),
    "frame-xfo-missing": _remove("X-Frame-Options"),

    # ---------------------------------------------------------------- mime
    "mime-nosniff-missing": _remove("X-Content-Type-Options"),
    "mime-nosniff-invalid": _override("X-Content-Type-Options", "sniff"),
    "mime-content-type-missing": _remove("Content-Type"),
    "mime-charset-missing": _override("Content-Type", "text/html"),

    # ---------------------------------------------------------------- referrer
    "referrer-missing": _remove("Referrer-Policy"),
    "referrer-unsafe-url": _override("Referrer-Policy", "unsafe-url"),
    "referrer-no-referrer-when-downgrade": _override("Referrer-Policy", "no-referrer-when-downgrade"),
    "referrer-origin-when-cross-origin": _override("Referrer-Policy", "origin-when-cross-origin"),
    "referrer-invalid-token": _override("Referrer-Policy", "bogus"),
    "referrer-multiple-values": _override("Referrer-Policy", "unsafe-url, strict-origin-when-cross-origin"),

    # ---------------------------------------------------------------- permission
    "permission-missing": _remove("Permissions-Policy"),
    "permission-wildcard": _override("Permissions-Policy", "camera=*, microphone=()"),
    "permission-malformed": _override("Permissions-Policy", "camera=self"),
    "permission-deprecated-feature": _override("Permissions-Policy", "interest-cohort=()"),
    "permission-duplicate-feature": _override("Permissions-Policy", "camera=(), camera=()"),

    # ---------------------------------------------------------------- crossorigin
    "coop-missing": _remove("Cross-Origin-Opener-Policy"),
    "coop-invalid": _override("Cross-Origin-Opener-Policy", "bad-value"),
    "coop-unsafe-none": _override("Cross-Origin-Opener-Policy", "unsafe-none"),
    "coep-missing": _remove("Cross-Origin-Embedder-Policy"),
    "coep-invalid": _override("Cross-Origin-Embedder-Policy", "bad"),
    "corp-missing": _remove("Cross-Origin-Resource-Policy"),
    "corp-invalid": _override("Cross-Origin-Resource-Policy", "bad"),
    "isolation-incomplete": _remove("Cross-Origin-Embedder-Policy"),

    # ---------------------------------------------------------------- cors
    "cors-wildcard-origin": _add("Access-Control-Allow-Origin", "*"),
    "cors-wildcard-with-credentials": {"add": [("Access-Control-Allow-Origin", "*"),
                                               ("Access-Control-Allow-Credentials", "true")]},
    "cors-null-origin": _add("Access-Control-Allow-Origin", "null"),
    "cors-invalid-origin": _add("Access-Control-Allow-Origin", "not-an-origin"),
    "cors-multiple-acao": _add("Access-Control-Allow-Origin", ["https://a.test", "https://b.test"]),
    "cors-missing-vary-origin": _add("Access-Control-Allow-Origin", CORS_ORIGIN),
    "cors-reflected-origin": _add("Access-Control-Allow-Origin", CORS_ORIGIN),
    "cors-wildcard-methods-credentials": {"add": [("Access-Control-Allow-Credentials", "true"),
                                                  ("Access-Control-Allow-Methods", "*")]},
    "cors-wildcard-headers-credentials": {"add": [("Access-Control-Allow-Credentials", "true"),
                                                  ("Access-Control-Allow-Headers", "*")]},

    # ---------------------------------------------------------------- disclosure
    "disc-server-version": _add("Server", "nginx/1.18.0"),
    "disc-server-present": _add("Server", "cloudflare"),
    "disc-x-powered-by": _add("X-Powered-By", "Express"),
    "disc-aspnet-version": _add("X-AspNet-Version", "4.0"),
    "disc-generator": _add("X-Generator", "Hugo"),
    "disc-x-debug": _add("X-Debug", "1"),

    # ---------------------------------------------------------------- legacy
    "legacy-xss-protection-on": _add("X-XSS-Protection", "1; mode=block"),
    "legacy-xss-protection-off": _add("X-XSS-Protection", "0"),
    "legacy-expect-ct": _add("Expect-CT", "max-age=0"),
    "legacy-pkp": _add("Public-Key-Pins", "pin-sha256=\"abc\""),
    "legacy-feature-policy": _add("Feature-Policy", "camera 'none'"),

    # ---------------------------------------------------------------- cache
    "cache-cookie-without-private": _override("Cache-Control", "max-age=60"),
    "cache-public-with-cookie": _override("Cache-Control", "public, max-age=60"),
}


def test_battery_covers_every_rule():
    assert set(RULE_CASES) == {r.id for r in rules.RULES}
    assert len(RULE_CASES) == 116


def test_clean_baseline_has_no_findings():
    audit = make_audit()
    assert audit.findings == []
    assert audit.score == 100 and audit.verdict == "pass"


@pytest.mark.parametrize("rule_id", sorted(RULE_CASES))
def test_rule_fires(rule_id):
    audit = make_audit(**RULE_CASES[rule_id])
    assert rule_id in codes(audit), f"{rule_id} 미발생 — 실제 {sorted(codes(audit))}"


def test_clean_baseline_still_clean_with_example_context():
    audit = make_audit(ctx={"origin": None})
    assert audit.findings == []
