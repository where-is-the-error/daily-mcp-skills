"""테스트 공용 — 깨끗한 기준 헤더 한 벌과 그것을 비틀어 쓰는 도우미."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from headers_guard import audit as audit_mod  # noqa: E402

AT = "2026-12-22T00:00:00Z"
HOST = "shop.example.com"
SCHEME = "https"
ORIGIN = "https://app.example.com"

CLEAN_CSP = (
    "default-src 'none'; script-src 'nonce-r4nd0mN0nc3V4lu3' 'strict-dynamic'; "
    "style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
    "upgrade-insecure-requests; report-uri /csp-report"
)

CLEAN_HEADERS: list[tuple[str, str]] = [
    ("Content-Type", "text/html; charset=utf-8"),
    ("Strict-Transport-Security", "max-age=31536000; includeSubDomains; preload"),
    ("Content-Security-Policy", CLEAN_CSP),
    ("X-Frame-Options", "DENY"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Embedder-Policy", "require-corp"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Cache-Control", "private, no-store"),
    ("Set-Cookie", "session_id=abc123; Path=/; Secure; HttpOnly; SameSite=Lax"),
]
CLEAN_NAMES = {name.lower() for name, _ in CLEAN_HEADERS}


def make_headers(overrides: dict | None = None, add: list[tuple[str, str]] | None = None,
                 remove: list[str] | None = None, status: str | None = "HTTP/1.1 200 OK") -> str:
    """CLEAN_HEADERS 에서 overrides(같은 이름 바꾸기, 목록은 여러 줄, None 은 제거)를 적용한다."""
    overrides = overrides or {}
    override_map = {k.lower(): (k, v) for k, v in overrides.items()}
    remove_set = {r.lower() for r in (remove or [])}
    items: list[tuple[str, str]] = []
    emitted: set[str] = set()
    for name, value in CLEAN_HEADERS:
        key = name.lower()
        if key in remove_set:
            if key in override_map and key not in emitted:
                emitted.add(key)
                ov = override_map[key][1]
                if isinstance(ov, list):
                    items += [(name, v) for v in ov]
                elif ov is not None:
                    items.append((name, ov))
            continue
        if key in override_map:
            emitted.add(key)
            ov = override_map[key][1]
            if isinstance(ov, list):
                items += [(name, v) for v in ov]
            elif ov is not None:
                items.append((name, ov))
        else:
            items.append((name, value))
    for key, (orig, ov) in override_map.items():
        if key in CLEAN_NAMES or key in emitted or key in remove_set:
            continue
        if ov is None:
            continue
        if isinstance(ov, list):
            items += [(orig, v) for v in ov]
        else:
            items.append((orig, ov))
    for name, value in (add or []):
        if isinstance(value, list):
            items += [(name, v) for v in value]
        else:
            items.append((name, value))
    lines = ([status] if status else []) + [f"{name}: {value}" for name, value in items]
    return "\n".join(lines) + "\n"


def make_audit(overrides: dict | None = None, add=None, remove=None,
               ctx: dict | None = None, raw: str | None = None) -> audit_mod.Audit:
    text = raw if raw is not None else make_headers(overrides, add, remove)
    context = {"host": HOST, "scheme": SCHEME, "origin": ORIGIN, "now": AT}
    context.update(ctx or {})
    return audit_mod.audit_text(text, name="test-headers", **context)


def codes(audit: audit_mod.Audit) -> set[str]:
    return {f.id for f in audit.findings}


@pytest.fixture(scope="session")
def ctx() -> dict:
    return {"host": HOST, "scheme": SCHEME, "origin": ORIGIN, "now": AT}


@pytest.fixture
def clean_audit() -> audit_mod.Audit:
    return make_audit()
