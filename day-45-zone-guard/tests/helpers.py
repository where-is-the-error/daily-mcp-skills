"""테스트 도우미 — 기준 존(BASE)과 짧은 생성기."""

from __future__ import annotations

import base64
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from zone_guard.lint import lint_zone
from zone_guard.zone import load_text

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
NOW = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc)

BASE = """$ORIGIN example.com.
$TTL 3600
@       IN SOA ns1.example.com. hostmaster.example.com. ( 2026123001 7200 900 1209600 600 )
@       IN NS  ns1.example.com.
@       IN NS  ns2.example.com.
ns1     IN A   203.0.113.10
ns2     IN A   203.0.113.11
"""

# DNSSEC 픽스처
DS_DIGEST = "ab" * 32            # SHA-256 (64 hex)
DS_KNOWN = f"12345 13 2 {DS_DIGEST}"
ED25519_KEY = "11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo="
RRSIG_B64 = "AAAA"
RRSIG_GOOD_TIME = ("20270101000000", "20261220000000")   # now 2026-12-31 기준 유효


def small_rsa_key() -> str:
    """512비트 RSA 공개키(RFC 3110 형식) base64 — dnskey-rsa-small 용."""
    raw = bytes([3]) + b"\x01\x00\x01" + b"\xab" * 64
    return base64.b64encode(raw).decode()


def zone_with(extra: str = "", base: str = BASE, origin: str | None = None):
    return load_text(base + extra, origin=origin)


def soa_zone(*, serial=2026123001, refresh=7200, retry=900, expire=1209600, minimum=600,
             mname="ns1.example.com.", rname="hostmaster.example.com.", ttl=3600,
             extra: str = "", ns_lines: str | None = None, addrs: str | None = None):
    if ns_lines is None:
        ns_lines = "@       IN NS  ns1.example.com.\n@       IN NS  ns2.example.com.\n"
    if addrs is None:
        addrs = "ns1     IN A   203.0.113.10\nns2     IN A   203.0.113.11\n"
    return (f"$ORIGIN example.com.\n$TTL {ttl}\n"
            f"@       IN SOA {mname} {rname} ( {serial} {refresh} {retry} {expire} {minimum} )\n"
            f"{ns_lines}{addrs}{extra}")


def rrsig_line(owner: str = "www", covered: str = "A", alg: str = "13", labels: int = 2,
               orig_ttl: int = 3600, exp: str = RRSIG_GOOD_TIME[0], inc: str = RRSIG_GOOD_TIME[1],
               tag: int = 12345, signer: str = "example.com.", sig: str = RRSIG_B64,
               ttl: int = 3600) -> str:
    return (f"{owner} {ttl} IN RRSIG {covered} {alg} {labels} {orig_ttl} {exp} {inc} "
            f"{tag} {signer} {sig}\n")


def rules_of(findings) -> set[str]:
    return {f.rule for f in findings}


def counts_of(findings) -> Counter:
    return Counter(f.severity for f in findings)


def lint(zone, now=NOW):
    return lint_zone(zone, now=now)
