"""감사 — 점수·판정·중복 방지·활성 인증서·JSON·시각 파싱."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from cert_guard import audit as A
from cert_guard import rules as R
from conftest import (AT, HOST, ca_exts, cert_pem, ec_key, leaf_exts, make_name, utc)


def test_clean_bundle_passes_with_zero_findings(pki, clean_bundle):
    a = pki.audit(clean_bundle)
    assert a.score == 100 and a.verdict == "pass" and a.findings == []
    assert a.counts() == {"block": 0, "warn": 0, "info": 0}
    assert a.codes() == [] and a.parse_errors == []


def test_score_and_verdict_arithmetic(pki):
    # 막음 하나 → 75 hold
    a = pki.audit([pki.issue_leaf(not_after=utc(2026, 12, 24)), pki.default_int])
    assert a.score == 100 - 25 * a.counts()["block"] - 8 * a.counts()["warn"]
    assert a.verdict == "hold" and a.counts()["block"] >= 1
    # 주의만 → warn
    a2 = pki.audit(pki.leaf_pem + pki.int_pem + "꼬리말\n")
    assert a2.verdict == "warn" and a2.score == 92 and a2.codes() == ["pem-trailing-garbage"]
    # 참고만 → pass, 점수 그대로
    a3 = pki.audit([pki.issue_leaf(o=None), pki.default_int])
    infos = a3.counts()
    assert infos["info"] >= 1 and infos["block"] == 0 and infos["warn"] == 0
    assert a3.score == 100 and a3.verdict == "pass"
    assert "policy-dv-cert" in a3.codes()
    # CN 이 SAN 에 없는 것은 주의(-8)
    a4 = pki.audit([pki.issue_leaf(cn="legacy.example.test",
                                   ext_kwargs={"san": ["shop.example.test"]}), pki.default_int])
    assert "host-cn-not-in-san" in a4.codes() and a4.score == 92 and a4.verdict == "warn"


def test_score_never_below_zero(pki):
    leaf = pki.issue_leaf(cn="other.test", not_before=utc(2025, 1, 1), not_after=utc(2025, 6, 1),
                          ext_kwargs={"san": None})
    a = pki.audit([leaf])  # 만료 + SAN 없음 + 불일치 + 중간 CA 없음 → 막음 4개
    assert a.counts()["block"] >= 4 and a.score == 0 and a.verdict == "hold"


def test_finding_dedupe_by_rule_and_cert(pki):
    leaf = pki.issue_leaf(ext_kwargs={"san": ["bad name.test", "other..test"]})
    a = pki.audit([leaf, pki.default_int])
    # 같은 규칙이 같은 인증서에서 두 번 나와도 항목은 하나
    bad = [f for f in a.findings if f.id == "host-dnsname-invalid"]
    assert len(bad) == 1 and bad[0].cert_index == 0
    a.add("host-dnsname-invalid", "dup", 0)
    assert len([f for f in a.findings if f.id == "host-dnsname-invalid"]) == 1
    # 다른 인증서면 따로 센다
    a.add("host-dnsname-invalid", "다른 인증서", 1)
    assert len([f for f in a.findings if f.id == "host-dnsname-invalid"]) == 2
    with pytest.raises(KeyError):
        a.add("no-such-rule", "x")


def test_active_cert_and_roles(pki):
    leaf = pki.issue_leaf()
    a = pki.audit([leaf, pki.default_int])
    assert a.active_cert().index == 0 and a.role_of(0) == "leaf"
    # CA 뿐인 번들 → 리프가 없고, 0번(자체 서명 아님)이 '서버 인증서 자리' 로 남는다
    raw_ca = pki.audit([pki.default_int])
    assert raw_ca.chain.leaf is None and raw_ca.role_of(0) == "ca"
    assert raw_ca.active_cert().index == 0 and "chain-no-leaf" in raw_ca.codes()
    # 자체 서명 인증서 하나 → 주체 없음
    self_key = ec_key("P256")
    from conftest import build_cert, cert_der
    from cert_guard.x509 import parse_certificate
    cert = build_cert(make_name("self.test"), make_name("self.test"), self_key,
                      self_key.public_key(), exts=leaf_exts(self_key.public_key(), self_key.public_key()))
    text = cert_pem(cert)
    a3 = pki.audit([text])
    assert a3.chain.leaf is not None  # 자체 서명이지만 CA:false 라 리프 후보로 잡힌다
    assert a3.active_cert() is not None


def test_parse_when():
    assert A.parse_when(None).tzinfo == timezone.utc
    assert A.parse_when("2026-12-21") == datetime(2026, 12, 21, tzinfo=timezone.utc)
    assert A.parse_when("2026-12-21T09:00:00Z") == datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
    assert A.parse_when("2026-12-21T09:00:00+09:00") == datetime(2026, 12, 21, 0, tzinfo=timezone.utc)
    naive = A.parse_when(datetime(2026, 12, 21, 3))
    assert naive.tzinfo == timezone.utc and naive.hour == 3
    with pytest.raises(ValueError):
        A.parse_when("어제")


def test_audit_file_errors_and_name(pki, tmp_path):
    with pytest.raises(FileNotFoundError):
        A.audit_file(tmp_path / "nope.pem")
    with pytest.raises(ValueError):
        A.audit_file(tmp_path)
    p = tmp_path / "x.pem"
    p.write_text(pki.leaf_pem)
    a = A.audit_file(p, hostname=HOST, at_time=AT, roots=pki.roots)
    assert a.name == "x.pem" and a.source_path == str(p.resolve())
    assert a.codes() == ["chain-missing-intermediate"]  # 중간 CA 없음
    a2 = A.audit_text("not pem")
    assert a2.name == "(문자열)" and "pem-no-certificate" in a2.codes()


def test_empty_input(pki):
    a = pki.audit("")
    assert a.codes() == ["pem-empty"] and a.score == 75 and a.verdict == "hold"
    assert a.certs == [] and a.chain is None and a.active_cert() is None


def test_unreadable_cert_block(pki):
    import base64
    bad = base64.b64encode(b"\x30\x05abc").decode()
    a = pki.audit(f"-----BEGIN CERTIFICATE-----\n{bad}\n-----END CERTIFICATE-----\n")
    assert "pem-unreadable-der" in a.codes() and a.certs == [] and a.parse_errors
    assert a.score == 75 and a.verdict == "hold"


def test_verdict_keys_are_stable(pki):
    seen = set()
    seen.add(pki.audit(clean_bundle := pki.leaf_pem + pki.int_pem).verdict)
    seen.add(pki.audit(pki.leaf_pem + pki.int_pem + "x").verdict)
    seen.add(pki.audit([pki.issue_leaf(not_after=utc(2026, 12, 24)), pki.default_int]).verdict)
    assert seen == {"pass", "warn", "hold"}


def test_roots_label_and_counts(pki, clean_bundle):
    a = pki.audit(clean_bundle)
    assert a.roots_label == "test-root.pem" and len(a.roots) == 1
    a2 = pki.audit(clean_bundle, roots=None)
    assert a2.roots is None and "trust-unchecked" in a2.codes()
    a3 = pki.audit(clean_bundle, roots="empty")
    assert "trust-no-roots" in a3.codes()


def test_by_group_and_codes(pki):
    a = pki.audit(pki.leaf_pem + pki.int_pem + "junk\n")
    assert [f.id for f in a.by_group("pem")] == ["pem-trailing-garbage"]
    assert a.by_group("chain") == []
    assert a.codes() == [f.id for f in a.findings]


def test_no_hostname_marks_not_checked(pki, clean_bundle):
    a = pki.audit(clean_bundle, hostname=None)
    assert "host-not-checked" in a.codes() and a.match is None and a.verdict == "pass"


def test_all_info_rules_do_not_block_pass(pki):
    # 참고만 있는 번들은 통과
    a = pki.audit([pki.issue_leaf(o=None), pki.default_int])
    assert "policy-dv-cert" in a.codes() and a.verdict == "pass" and a.score == 100
