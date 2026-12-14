"""공통 픽스처 — 예제 묶음과 손으로 만든 작은 존."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from send_guard import bundle as B, dns as DNS, message as M, rules  # noqa: E402

EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before"
AFTER = EXAMPLES / "after"


def zone(records: dict[str, dict[str, list[str] | str]]) -> DNS.FixtureResolver:
    return DNS.FixtureResolver(records)


def key_of(bundle_dir: Path, selector: str) -> str:
    payload = json.loads((bundle_dir / "domain.json").read_text(encoding="utf-8"))
    return payload["records"][f"{selector}._domainkey.{payload['domain']}"]["TXT"][0]


@pytest.fixture(scope="session")
def before_bundle() -> B.Bundle:
    return B.load(BEFORE)


@pytest.fixture(scope="session")
def after_bundle() -> B.Bundle:
    return B.load(AFTER)


@pytest.fixture(scope="session")
def before_audit(before_bundle) -> B.Audit:
    return B.audit(before_bundle)


@pytest.fixture(scope="session")
def after_audit(after_bundle) -> B.Audit:
    return B.audit(after_bundle)


@pytest.fixture(scope="session")
def ruleset():
    return rules


@pytest.fixture()
def simple_zone():
    return zone({
        "shop.example": {"TXT": ["v=spf1 ip4:203.0.113.0/24 -all"],
                         "A": ["203.0.113.10"],
                         "MX": ["10 mx.shop.example"]},
        "mx.shop.example": {"A": ["203.0.113.20"]},
        "_dmarc.shop.example": {"TXT": ["v=DMARC1; p=reject; rua=mailto:dmarc@shop.example"]},
    })


def _encode(value: str) -> str:
    """비ASCII 헤더는 RFC 2047 로 — 실제 메일처럼."""
    if value.isascii():
        return value
    from email.header import Header

    return Header(value, "utf-8").encode()


def make_message(body: str, headers: dict[str, str] | None = None) -> M.ParsedMessage:
    base = {
        "From": "Shop <hello@shop.example>",
        "To": "Kim <kim@example.com>",
        "Subject": "주문 확인",
        "Date": "Mon, 14 Dec 2026 10:00:00 +0900",
        "Message-ID": "<1@shop.example>",
        "Return-Path": "<bounce@shop.example>",
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=utf-8",
    }
    base.update(headers or {})
    head = "\n".join(f"{key}: {_encode(value)}" for key, value in base.items()
                      if value is not None)
    return M.loads((head + "\n\n" + body).encode("utf-8"), name="<test>")


def rules_in(report) -> list[str]:
    return [finding.rule for finding in report.findings]
