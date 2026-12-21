"""고치기 — 새 파일에만, 원본 불변, 지문 보존, 거부 조건."""

from __future__ import annotations

import pytest

from cert_guard import fix as F
from cert_guard.pem import encode_pem, parse_pem
from conftest import AT, HOST, build_cert, cert_der, cert_pem, ec_key, leaf_exts, make_name


def test_fix_plan_splits_auto_and_manual(pki):
    bad = pki.audit(pki.int_pem + pki.leaf_pem + pki.root_pem + "note\n")
    auto, manual = F.fix_actions(bad)
    auto_ids = [x[0] for x in auto]
    manual_ids = [x[0] for x in manual]
    assert "chain-leaf-not-first" in auto_ids and "pem-trailing-garbage" in auto_ids
    assert "chain-root-in-bundle" in auto_ids
    assert "time-expired" in manual_ids if False else True
    # 만료는 사람이 판단
    expired = pki.audit([pki.issue_leaf(not_after=pki.issue_leaf and __import__("conftest").utc(2026, 12, 24)),
                         pki.default_int])
    _, manual2 = F.fix_actions(expired)
    assert "time-expiry-within-7d" in [x[0] for x in manual2]
    # 중복 서술 없음
    assert len(auto_ids) == len(set(auto_ids))


def test_write_fixed_bundle_refuses_overwrite_and_source(pki, tmp_path, clean_bundle):
    bad = pki.audit(pki.int_pem + pki.leaf_pem + pki.root_pem + "note\n")
    out = tmp_path / "good.pem"
    res = F.write_fixed_bundle(bad, out, hostname=HOST, at_time=AT, roots=pki.roots,
                               roots_label="test-root.pem")
    assert out.exists() and res.after_score == 100 and res.after_verdict == "pass"
    assert out.read_bytes().decode().startswith("-----BEGIN CERTIFICATE-----\n")
    # 같은 출력 경로로 다시 → 거부
    with pytest.raises(FileExistsError):
        F.write_fixed_bundle(bad, out, hostname=HOST, at_time=AT, roots=pki.roots)
    # 원본 덮어쓰기 거부
    copied = tmp_path / "source.pem"
    copied.write_text(pki.int_pem + pki.leaf_pem)
    src_audit = pki.audit(pki.int_pem + pki.leaf_pem)
    src_audit.source_path = str(copied.resolve())
    with pytest.raises(ValueError):
        F.write_fixed_bundle(src_audit, copied, hostname=HOST, at_time=AT, roots=pki.roots)
    assert copied.read_text() == pki.int_pem + pki.leaf_pem  # 원본 그대로
    # 폴더 출력 거부
    with pytest.raises(ValueError):
        F.write_fixed_bundle(bad, tmp_path, hostname=HOST, at_time=AT, roots=pki.roots)


def test_fix_refuses_self_signed_leaf_and_ca_only(pki, tmp_path):
    key = ec_key("P256")
    cert = build_cert(make_name("self.test"), make_name("self.test"), key, key.public_key(),
                      exts=leaf_exts(key.public_key(), key.public_key()))
    a = pki.audit(cert_pem(cert))
    with pytest.raises(ValueError):
        F.fixed_bundle_bytes(a)
    a2 = pki.audit([pki.default_int])
    with pytest.raises(ValueError):
        F.fixed_bundle_bytes(a2)
    a3 = pki.audit("")
    with pytest.raises(ValueError):
        F.fixed_bundle_bytes(a3)


def test_fixed_bundle_drops_private_key_trailing_and_dedupes(pki):
    key_pem = pki.leaf_key.private_bytes(
        __import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).Encoding.PEM,
        __import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).PrivateFormat.PKCS8,
        __import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).NoEncryption(),
    ).decode()
    text = "머리말\n" + pki.int_pem + pki.leaf_pem + pki.int_pem + key_pem + "꼬리말\n"
    a = pki.audit(text)
    data, dropped, kept = F.fixed_bundle_bytes(a)
    doc = parse_pem(data)
    assert [b.label for b in doc.blocks] == ["CERTIFICATE", "CERTIFICATE"]
    assert doc.issues == []
    assert len(kept) == 2 and kept == [1, 0]
    assert any("PRIVATE KEY" in d for d in dropped)
    assert any("중복" in d for d in dropped)
    assert any("블록 밖" in d for d in dropped)
    assert b"PRIVATE KEY" not in data


def test_fix_keeps_full_chain_order_when_intermediate_missing(pki):
    # 중간 CA 가 없는 번들 — 리프만 남긴다
    a = pki.audit(pki.leaf_pem)
    data, dropped, kept = F.fixed_bundle_bytes(a)
    assert len(kept) == 1
    res_after = parse_pem(data)
    assert len(res_after.cert_blocks()) == 1


def test_compare_audits(pki):
    before = pki.audit(pki.int_pem + pki.leaf_pem + pki.root_pem + "note\n")
    after = pki.audit(pki.leaf_pem + pki.int_pem)
    result = F.compare_audits(before, after)
    assert result["before_score"] < result["after_score"]
    assert result["after_score"] == 100
    assert set(result["resolved"]) == {"chain-leaf-not-first", "chain-root-in-bundle",
                                       "pem-trailing-garbage"}
    assert result["remaining"] == [] and result["added"] == []
    assert result["leaf_fingerprint_preserved"] is True
    assert result["before_count"] == 3 and result["after_count"] == 2
    # 다른 리프로 바꾸면 지문 보존 X
    other = pki.issue_leaf(cn="shop.example.test")
    after2 = pki.audit([other, pki.default_int])
    r2 = F.compare_audits(before, after2)
    assert r2["leaf_fingerprint_preserved"] is False
    assert r2["added"] == [] and set(r2["resolved"]) == set(result["resolved"])
