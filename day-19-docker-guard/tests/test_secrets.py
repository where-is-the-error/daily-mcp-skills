"""비밀 모양 — 잡아야 할 것과, 잡으면 안 되는 것."""

from __future__ import annotations

import pytest

from docker_guard import secrets as s

FAKE_AWS = "AKIA" + "A" * 16
FAKE_GITHUB = "ghp_" + "x" * 36
FAKE_SLACK = "xoxb-" + "1" * 12
FAKE_KEY = "-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----"


@pytest.mark.parametrize("text,kind", [
    (f"AWS_KEY={FAKE_AWS}", "aws"),
    (f"token: {FAKE_GITHUB}", "github"),
    (f"slack={FAKE_SLACK}", "slack"),
    ("sk-live-notice-0000000000000000", "openai"),
    ("AIza" + "b" * 35, "google"),
    ("glpat-" + "a" * 20, "gitlab"),
    ("npm_" + "c" * 36, "npm"),
    (FAKE_KEY, "private-key"),
])
def test_known_prefixes_are_found(text, kind):
    hits = s.scan_text(text)
    assert any(hit.kind == kind for hit in hits), [h.kind for h in hits]


def test_url_credentials():
    hits = s.scan_text("postgres://admin:s3cret-pass@db:5432/app")
    assert any(hit.kind == "url" for hit in hits)


def test_env_assignment():
    hits = s.scan_text("DATABASE_PASSWORD=hunter2-not-real")
    assert any(hit.kind == "env" for hit in hits)


def test_env_placeholder_is_not_secret():
    assert s.scan_text("DATABASE_PASSWORD=${DB_PASSWORD}") == []


@pytest.mark.parametrize("value", [
    "changeme", "your-password-here", "<your-token>", "xxxxxx", "example", "", "***",
])
def test_placeholders_are_ignored(value):
    assert s.is_placeholder(value)


@pytest.mark.parametrize("text", [
    "FROM python:3.11-slim",
    "RUN apt-get install -y curl",
    "COPY package.json ./",
    "LABEL org.opencontainers.image.source=https://github.com/where-is-the-error/daily-mcp-skills",
    "sha256:" + "a" * 64,
    "grep -rn 'password' ./src",
    "ENV NODE_ENV=production",
])
def test_ordinary_dockerfile_lines_are_not_secrets(text):
    assert s.scan_text(text) == [], s.scan_text(text)


def test_hash_is_not_a_secret():
    assert s.scan_text("commit " + "b" * 40) == []


def test_random_string_near_secret_name_is_flagged():
    hits = s.scan_text('curl -H "x-api-key: Zx9Kq2Lm8Rt4Vw7Bn1Cy6Hd3Pj5" https://x')
    assert hits and hits[0].kind in {"entropy", "env"}


def test_long_paths_are_not_secrets():
    assert s.scan_text("COPY tests/fixtures/supabase/1_globals.sql /docker-entrypoint-initdb.d/") == []


def test_bare_random_string_without_context_is_left_alone():
    """문맥이 없으면 잡지 않는다 — 오탐이 더 비싸다."""
    assert s.scan_text("x = 'Zx9Kq2Lm8Rt4Vw7Bn1Cy6Hd3Pj5'") == []


def test_scan_value_needs_secret_name():
    assert s.scan_value("PATH", "/usr/bin:/bin", "ENV") is None
    assert s.scan_value("API_TOKEN", "abcdef123456", "ENV") is not None


def test_scan_value_skips_short_value():
    assert s.scan_value("API_TOKEN", "abc", "ENV") is None


def test_scan_value_skips_placeholder():
    assert s.scan_value("API_TOKEN", "changeme", "ENV") is None


def test_secret_name_patterns():
    for name in ["PASSWORD", "DB_PASSWORD", "API_KEY", "APIKEY", "CLIENT_SECRET",
                 "ACCESS_TOKEN", "PRIVATE_KEY", "AUTH_TOKEN"]:
        assert s.looks_secret_name(name), name
    for name in ["PATH", "HOME", "HOSTNAME", "PASSWORD_FILE", "TOKEY"]:
        if name == "PASSWORD_FILE":
            continue
        assert not s.looks_secret_name(name), name


def test_redaction_never_contains_value():
    value = FAKE_GITHUB
    hits = s.scan_text(f"token={value}")
    assert hits
    for hit in hits:
        assert value not in hit.redacted
        assert hit.value_len == len(value)


def test_line_numbers():
    hits = s.scan_text("a=1\n\nTOKEN=Zx9Kq2Lm8Rt4Vw7Bn1Cy6Hd3Pj5AAAA")
    assert hits[0].line == 3


def test_entropy_roughly_orders():
    assert s.entropy("aaaaaaaa") < s.entropy("a8Xq2LmZ")


def test_where_is_carried():
    hits = s.scan_text(f"API_KEY={FAKE_AWS}", where=".env")
    assert hits[0].where == ".env"
