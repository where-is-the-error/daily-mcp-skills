"""보고서 — 헤더·요약·영역별 글·JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cert_guard import fix as fix_mod
from cert_guard import report
from conftest import AT, HOST


@pytest.fixture
def bad(pki):
    from cryptography.hazmat.primitives import serialization
    key_pem = pki.leaf_key.private_bytes(serialization.Encoding.PEM,
                                         serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()).decode()
    return pki.audit(pki.int_pem + pki.leaf_pem + pki.root_pem + key_pem + "note\n", hostname=HOST)


@pytest.fixture
def good(pki, clean_bundle):
    return pki.audit(clean_bundle, hostname=HOST)


def test_header_and_summary(bad, good, pki):
    h = report.header(bad)
    assert h.startswith("test.pem · ") and "인증서 3개" in h
    assert f"호스트 {HOST}" in h and "2026-12-21T00:00:00Z" in h
    assert "신뢰 저장소 test-root.pem 1개" in h
    s = report.summary(bad)
    assert "판정 보류" in s and "막음 2" in s and "주의 1" in s and s.startswith("점수 ")
    assert "판정 통과" in report.summary(good) and "100/100" in report.summary(good)
    empty = pki.audit("")
    assert "인증서 0개" in report.header(empty)


def test_group_table_and_findings(bad, good):
    table = report.group_table(bad)
    assert "PEM·번들" in table and "체인" in table and table.count("\n") == 9
    text = report.findings(bad, limit=10)
    assert "[private-key-in-bundle]" in text and "[chain-leaf-not-first]" in text
    assert "측정 " in text and "할 일 " in text
    limited = report.findings(bad, limit=1)
    assert "건 더" in limited
    assert report.findings(good) == "걸린 것이 없습니다."
    only_block = report.findings(bad, severity="block")
    assert "private-key-in-bundle" in only_block and "pem-trailing-garbage" not in only_block
    pem_only = report.findings(bad, groups=["pem"])
    assert "[체인]" not in pem_only and "[PEM·번들]" not in pem_only


def test_pem_chain_trust_text(bad, good, pki):
    pem = report.pem_text(bad)
    assert "CERTIFICATE 3" in pem and "PRIVATE KEY 1" in pem
    assert "DER 해석 3/3 성공" in pem
    chain = report.chain_text(bad)
    assert "경로: #2 → #1 → #3" in chain and "서명 일치" in chain and "AKI 일치" in chain
    assert "루트" in chain and "신뢰: O" in chain
    cmp_ = report.chain_text(good)
    assert "→ [저장소]" in cmp_ and "신뢰: O" in cmp_
    assert "끊김" in report.chain_text(pki.audit(pki.leaf_pem))
    assert "리프(CA:false) 인증서를 찾지 못했습니다" in report.chain_text(pki.audit([pki.default_int]))
    assert "인증서가 없어" in report.chain_text(pki.audit(""))
    trust = report.trust_text(bad)
    assert "앵커 지문" in trust and "앵커 유효기간" in trust and "NameConstraints: 없음" in trust
    assert "신뢰 저장소 없음" in report.trust_text(pki.audit(pki.leaf_pem, roots=None))


def test_host_expiry_key_ext_text(bad, good, pki):
    host = report.host_text(good)
    assert "정확 일치" in host and "shop.example.test" in host and "SAN dNSName 1" in host
    assert "호스트 이름이 주어지지 않았습니다" in report.host_text(pki.audit(good.raw.decode(), hostname=None))
    exp = report.expiry_text(good)
    assert "71.0일 남음" in exp and "유효기간 91.0일" in exp
    assert "만료" in report.expiry_text(pki.audit([pki.issue_leaf(
        not_before=__import__("conftest").utc(2026, 11, 1),
        not_after=__import__("conftest").utc(2026, 12, 1))]))
    assert "인증서가 없습니다." in report.expiry_text(pki.audit(""))
    key = report.key_text(good)
    assert "EC prime256v1 · 256비트" in key and "서명 확인 #1" in key
    ext = report.ext_text(good)
    assert "BasicConstraints CA:false" in ext and "EKU serverAuth" in ext
    assert "SCT 2" in ext and "Policies 2.23.140.1.2.1(DV)" in ext
    assert "인증서가 없습니다." in report.ext_text(pki.audit(""))


def test_cert_detail(good, pki):
    detail = report.cert_detail(good, 1)
    assert "shop.example.test" in detail and "지문 SHA-256" in detail and "v3" in detail
    assert "공개키 EC 256비트" in detail
    ca = report.cert_detail(good, 2)
    assert "Test Intermediate CA" in ca and "[중간]" in ca and "확장" in ca
    with pytest.raises(ValueError):
        report.cert_detail(good, 0)
    with pytest.raises(ValueError):
        report.cert_detail(good, 99)


def test_fix_actions_and_result_text(bad, pki, tmp_path):
    plan = report.fix_actions_text(bad)
    assert "[자동]" in plan and "[사람]" in plan and "[chain-leaf-not-first]" in plan
    res = fix_mod.write_fixed_bundle(bad, tmp_path / "out.pem", hostname=HOST, at_time=AT,
                                     roots=pki.roots, roots_label="test-root.pem")
    text = report.fix_result_text(res)
    assert "점수 42 → 100" in text
    assert "판정 보류 → 통과" in text and "체인 지문 보존: O" in text
    assert "버린 것:" in text and "루트" in text
    plain = pki.audit(pki.leaf_pem + pki.int_pem)
    assert "(없음)" in report.fix_actions_text(plain)


def test_compare_text(bad, good):
    result = fix_mod.compare_audits(bad, good)
    text = report.compare_text(result)
    assert "before" in text and "after 100/100 통과" in text
    assert "리프 지문 보존: O" in text


def test_to_json(bad, good):
    data = json.loads(report.to_json(bad))
    assert data["score"] == bad.score and data["verdict"] == "hold"
    assert data["hostname"] == HOST and data["at_time"] == "2026-12-21T00:00:00Z"
    assert data["roots_count"] == 1 and data["roots_label"] == "test-root.pem"
    assert len(data["certs"]) == 3
    assert data["certs"][0]["role"] == "intermediate" and data["certs"][1]["role"] == "leaf"
    assert data["certs"][1]["san_dns"] == ["shop.example.test"]
    assert data["chain"]["leaf"] == 2 and data["chain"]["trusted"] is True
    assert data["chain"]["path"] == [2, 1, 3]
    assert data["match"] == {"hostname": HOST, "matched": True, "kind": "exact", "used": HOST}
    ids = {f["id"] for f in data["findings"]}
    assert "private-key-in-bundle" in ids
    assert "한계:" in data["limits"]
    clean = json.loads(report.to_json(good))
    assert clean["findings"] == [] and clean["score"] == 100 and clean["chain"]["path"] == [1, 2]


def test_overview_text():
    text = report.overview_text()
    assert "cert-guard" in text and "규칙 120종" in text and "툴 20개" in text
    assert "한계" in text and "OCSP" in text
