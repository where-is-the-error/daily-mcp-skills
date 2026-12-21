#!/usr/bin/env python3
"""예제 헤더 파일 생성기 — examples/ 안의 파일은 이 스크립트로 만든다.

    python3 tools/make_examples.py

날짜가 아니라 고정된 헤더 문자열이라, `--now 2026-12-22T00:00:00Z` 로 재면 언제 돌려도 같은 답이 나온다.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from headers_guard import audit as audit_mod  # noqa: E402

EX = ROOT / "examples"

BEFORE = """HTTP/1.1 200 OK
Content-Type: text/html
Server: nginx/1.18.0 (Ubuntu)
X-Powered-By: Express
Strict-Transport-Security: max-age=300
X-Frame-Options: ALLOW-FROM https://partner.example.com
Referrer-Policy: unsafe-url
Content-Security-Policy: default-src 'self' https:; script-src 'self' 'unsafe-inline' https: http:; style-src 'self' 'unsafe-inline'; frame-ancestors *
X-XSS-Protection: 1; mode=block
Expect-CT: max-age=0
Feature-Policy: camera 'none'
Access-Control-Allow-Origin: *
Access-Control-Allow-Credentials: true
Cache-Control: public, max-age=3600
Set-Cookie: session_id=abc123; Path=/; SameSite=Lax
"""

AFTER = """HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Strict-Transport-Security: max-age=31536000; includeSubDomains; preload
Content-Security-Policy: default-src 'none'; script-src 'nonce-r4nd0mN0nc3V4lu3' 'strict-dynamic'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests; report-uri /csp-report
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Embedder-Policy: require-corp
Cross-Origin-Resource-Policy: same-origin
Cache-Control: private, no-store
Set-Cookie: session_id=abc123; Path=/; Secure; HttpOnly; SameSite=Lax
"""

CASES = {
    "csp-unsafe-inline.txt": """HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.example.com; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'
""",
    "hsts-short.txt": """HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Strict-Transport-Security: max-age=86400; includeSubDomains
""",
    "cookie-host.txt": """HTTP/1.1 200 OK
Set-Cookie: __Host-sid=abc; Domain=.example.com; SameSite=None
Set-Cookie: __Secure-token=def; Path=/
Set-Cookie: tracking=1; Domain=.com; Max-Age=99999999; SameSite=Lax
""",
    "cors-reflect.txt": """HTTP/1.1 200 OK
Access-Control-Allow-Origin: https://app.example.com
Access-Control-Allow-Credentials: true
Access-Control-Allow-Methods: *
Access-Control-Allow-Headers: *
""",
    "report-only.txt": """HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Content-Security-Policy-Report-Only: default-src 'self'; script-src 'self'
""",
    "redirect-chain.txt": """HTTP/1.1 301 Moved Permanently
Location: https://shop.example.com/
X-Powered-By: Express

HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Strict-Transport-Security: max-age=31536000; includeSubDomains; preload
""",
    "csp-nonce-strict.txt": """HTTP/1.1 200 OK
Content-Security-Policy: default-src 'none'; script-src 'nonce-abc123' 'strict-dynamic' 'unsafe-inline' https:; style-src 'nonce-abc123'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests; report-uri /csp-report
""",
    "headers.json": """{
  "Content-Type": "text/html; charset=utf-8",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload",
  "Content-Security-Policy": "default-src 'none'; script-src 'nonce-abc123' 'strict-dynamic'; style-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests; report-uri /csp-report",
  "X-Frame-Options": "DENY",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
  "Cross-Origin-Opener-Policy": "same-origin",
  "Cross-Origin-Embedder-Policy": "require-corp",
  "Cross-Origin-Resource-Policy": "same-origin",
  "Cache-Control": "private, no-store",
  "Set-Cookie": ["session=xyz; Path=/; Secure; HttpOnly; SameSite=Lax"]
}
""",
}

CTX = dict(host="shop.example.com", scheme="https", origin="https://app.example.com",
           now="2026-12-22T00:00:00Z")


def main() -> int:
    (EX / "before").mkdir(parents=True, exist_ok=True)
    (EX / "after").mkdir(parents=True, exist_ok=True)
    (EX / "cases").mkdir(parents=True, exist_ok=True)
    (EX / "before/headers-bad.txt").write_text(BEFORE, encoding="utf-8")
    (EX / "after/headers-good.txt").write_text(AFTER, encoding="utf-8")
    for name, text in CASES.items():
        (EX / "cases" / name).write_text(text, encoding="utf-8")
    for rel in ("before/headers-bad.txt", "after/headers-good.txt"):
        audit = audit_mod.audit_file(EX / rel, **CTX)
        print(f"{rel}: {audit.score}/100 · {audit.verdict} · {audit.counts()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
