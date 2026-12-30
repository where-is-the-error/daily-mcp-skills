"""해시 알고리즘 — 정본 이름·길이·약한 해시."""

from __future__ import annotations

import pytest

from sbom_guard.hashes import (CDX_ALGS, CDX_ALGS_17, cdx_allowed, hex_problem, normalize_alg)


@pytest.mark.parametrize("raw,canon", [
    ("SHA-256", "SHA-256"), ("sha256", "SHA-256"), ("SHA256", "SHA-256"), ("sha-256", "SHA-256"),
    ("SHA-1", "SHA-1"), ("sha1", "SHA-1"), ("SHA-384", "SHA-384"),
    ("blake2b-256", "BLAKE2b-256"), ("BLAKE3", "BLAKE3"), ("streebog-256", "Streebog-256"),
])
def test_normalize(raw, canon):
    assert normalize_alg(raw) == canon


def test_unknown_normalize():
    assert normalize_alg("SHA-999") is None
    assert normalize_alg("") is None


def test_version_specific_algs():
    assert "Streebog-256" not in cdx_allowed("1.6")
    assert "Streebog-256" in cdx_allowed("1.7")
    assert CDX_ALGS_17["Streebog-512"] == 128
    assert CDX_ALGS["BLAKE3"] == 64


def test_hex_problem():
    assert hex_problem("a" * 64, 64)[0] == "ok"
    assert hex_problem("", 64)[0] == "empty"
    assert hex_problem("z" * 64, 64)[0] == "nonhex"
    assert hex_problem("a" * 6, 64)[0] == "length"
    assert hex_problem("A" * 64, 64)[0] == "ok"   # 대문자는 길이 문제가 아니다(별도 참고 규칙)
