"""examples/ 커밋본 — before 26/100 보류 → after 100/100 통과, 케이스별 규칙."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from cert_guard import audit as audit_mod
from cert_guard import fix as fix_mod
from cert_guard.chain import load_roots

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
AT = "2026-12-21T00:00:00Z"
HOST = "shop.example.test"


@pytest.fixture(scope="module")
def roots():
    return load_roots((EX / "pki/test-root.pem").read_bytes())


def check(name: str, hostname: str | None = HOST, roots=None):
    return audit_mod.audit_file(EX / name, hostname=hostname, at_time=AT, roots=roots,
                                roots_label="test-root.pem" if roots else None)


def test_before_bundle(roots):
    a = check("before/bundle-bad.pem", roots=roots)
    assert a.score == 34 and a.verdict == "hold"
    c = a.counts()
    assert (c["block"], c["warn"], c["info"]) == (2, 2, 1)
    assert a.codes() == ["pem-trailing-garbage", "private-key-in-bundle", "pem-duplicate-cert",
                         "chain-leaf-not-first", "chain-root-in-bundle"]
    assert len(a.certs) == 4
    assert a.chain.leaf == 1 and a.chain.roles == ["intermediate", "leaf", "root", "duplicate"]
    assert a.chain.trusted and a.chain.anchor_kind == "store"


def test_after_bundle_is_clean(roots):
    a = check("after/bundle-good.pem", roots=roots)
    assert a.score == 100 and a.verdict == "pass" and a.findings == []
    assert [i + 1 for i in a.chain.path] == [1, 2]
    assert a.chain.roles == ["leaf", "intermediate"]
    assert a.match.matched and a.match.kind == "exact"


def test_fix_reproduces_after_bytes(roots, tmp_path):
    before = check("before/bundle-bad.pem", roots=roots)
    data, dropped, kept = fix_mod.fixed_bundle_bytes(before)
    assert data == (EX / "after/bundle-good.pem").read_bytes()
    assert kept == [1, 0]
    assert any("루트" in d for d in dropped)
    assert any("PRIVATE KEY" in d for d in dropped)
    assert any("중복" in d for d in dropped)
    res = fix_mod.write_fixed_bundle(before, tmp_path / "out.pem", hostname=HOST, at_time=AT,
                                     roots=roots, roots_label="test-root.pem")
    assert (res.before_score, res.after_score) == (34, 100)
    assert (res.before_verdict, res.after_verdict) == ("hold", "pass")
    assert len(res.resolved) == 5 and res.remaining == [] and res.added == []
    assert res.preserved is True and res.kept == 2


def test_case_expired(roots):
    a = check("cases/expired.pem", hostname="expired.example.test", roots=roots)
    assert a.codes() == ["time-expired"] and a.score == 75 and a.verdict == "hold"


def test_case_wrong_host(roots):
    a = check("cases/wrong-host.pem", hostname="shop.example.test", roots=roots)
    assert a.codes() == ["host-mismatch"] and a.verdict == "hold"


def test_case_self_signed(roots):
    a = check("cases/self-signed.pem", hostname="self-signed.example.test", roots=roots)
    assert set(a.codes()) >= {"chain-self-signed-leaf", "trust-untrusted-root"}
    assert a.verdict == "hold"


def test_case_incomplete_chain(roots):
    a = check("cases/incomplete-chain.pem", roots=roots)
    assert a.codes() == ["chain-missing-intermediate"] and a.verdict == "hold"


def test_case_wildcard(roots):
    a = check("cases/wildcard.pem", hostname="a.example.test", roots=roots)
    assert a.codes() == ["host-wildcard-match"] and a.verdict == "pass" and a.score == 100
    assert a.match.kind == "wildcard" and a.match.used == "*.example.test"


def test_case_rsa2048(roots):
    a = check("cases/rsa2048.pem", hostname="rsa.example.test", roots=roots)
    assert a.codes() == ["key-rsa-2048"] and a.verdict == "pass"


def test_examples_without_trust(roots):
    a = audit_mod.audit_file(EX / "after/bundle-good.pem", hostname=HOST, at_time=AT)
    assert "trust-unchecked" in a.codes()
    # 저장소 없이는 루트에서 끝나는지 알 수 없어 '발급자 못 찾음' 이 함께 뜬다
    assert "chain-missing-intermediate" in a.codes()
    assert a.verdict == "hold" and a.score == 67


def test_examples_as_of_later_date_still_parse(roots):
    later = check("after/bundle-good.pem", roots=roots)  # 2026-12-21 기준
    assert later.match.matched
    a = audit_mod.audit_file(EX / "after/bundle-good.pem", hostname=HOST, at_time="2027-04-01T00:00:00Z",
                             roots=roots)
    assert "time-expired" in a.codes()
