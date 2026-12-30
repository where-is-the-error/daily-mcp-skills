"""해시 알고리즘 — CycloneDX·SPDX 가 쓰는 이름과 16진수 길이."""

from __future__ import annotations

import re

_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")

# CycloneDX hash-alg enum (1.2~1.6) + 1.7 추가
CDX_ALGS: dict[str, int] = {
    "MD5": 32,
    "SHA-1": 40,
    "SHA-256": 64,
    "SHA-384": 96,
    "SHA-512": 128,
    "SHA3-256": 64,
    "SHA3-384": 96,
    "SHA3-512": 128,
    "BLAKE2b-256": 64,
    "BLAKE2b-384": 96,
    "BLAKE2b-512": 128,
    "BLAKE3": 64,
}
CDX_ALGS_17 = {**CDX_ALGS, "Streebog-256": 64, "Streebog-512": 128}
CDX_WEAK = {"MD5", "SHA-1"}

# 표기 흔들림 → 정본
_NORM = {re.sub(r"[^a-z0-9]", "", k.lower()): k for k in CDX_ALGS_17}


def normalize_alg(name: str) -> str | None:
    if not isinstance(name, str):
        return None
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return _NORM.get(key)


def cdx_allowed(spec_version: str) -> dict[str, int]:
    return CDX_ALGS_17 if spec_version == "1.7" else CDX_ALGS


def hex_problem(content: str, expected_len: int) -> tuple[str, str]:
    """('empty' | 'nonhex' | 'length' | 'ok', 설명)."""
    if not isinstance(content, str) or content == "":
        return "empty", "해시 값이 비었다"
    if not _HEX_RE.match(content):
        return "nonhex", "16진수가 아닌 글자가 있다"
    if len(content) != expected_len:
        return "length", f"{len(content)}자 — 이 알고리즘은 {expected_len}자"
    return "ok", ""


# SPDX 2.3 checksum algorithm (SPDX ID string) — 이름·길이
SPDX_CHECKSUM_ALGS: dict[str, int | None] = {
    "SHA1": 40,
    "SHA224": 56,
    "SHA256": 64,
    "SHA384": 96,
    "SHA512": 128,
    "SHA3-256": 64,
    "SHA3-384": 96,
    "SHA3-512": 128,
    "BLAKE2b-256": 64,
    "BLAKE2b-384": 96,
    "BLAKE2b-512": 128,
    "BLAKE3": 64,
    "MD2": 32,
    "MD4": 32,
    "MD5": 32,
    "MD6": None,      # 가변
    "ADLER32": 8,
}
SPDX_WEAK = {"MD2", "MD4", "MD5", "SHA1"}
