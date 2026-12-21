"""체인 분석 — 경로·역할·서명·끊김·제약·순환·저장소."""

from __future__ import annotations

import pytest
from cryptography import x509

from cert_guard.audit import audit_text
from cert_guard.chain import analyze_chain, load_roots, load_trust_store, trust_store_path
from cert_guard.pem import encode_pem
from cert_guard.x509 import parse_certificate
from conftest import (AT, build_cert, cert_der, cert_pem, ec_key, leaf_exts, make_name, utc)


def certs_of(*pems):
    return [parse_certificate(x["der"]) for x in pems]


def test_clean_chain_to_store_anchor(pki):
    certs = certs_of(pki.default_leaf, pki.default_int)
    chain = analyze_chain(certs, pki.roots)
    assert chain.leaf == 0 and chain.path == [0, 1]
    assert chain.roles == ["leaf", "intermediate"]
    assert chain.trusted and chain.anchor_kind == "store" and chain.missing is None
    assert len(chain.links) == 2
    assert all(link.signature_ok for link in chain.links)
    assert chain.links[0].source == "bundle" and chain.links[1].source == "store"
    assert chain.links[0].aki_match is True


def test_bundle_root_self_signed_anchor(pki):
    certs = certs_of(pki.default_leaf, pki.default_int, pki.default_root)
    chain = analyze_chain(certs, None)
    assert chain.path == [0, 1, 2]
    assert chain.roles == ["leaf", "intermediate", "root"]
    assert chain.anchor_kind == "bundle-self-signed" and chain.trusted is False
    assert chain.self_signed_indices == [2]


def test_incomplete_chain_missing_intermediate(pki):
    certs = certs_of(pki.default_leaf)
    chain = analyze_chain(certs, pki.roots)
    assert chain.leaf == 0 and chain.path == [0]
    assert chain.missing is not None
    assert "Test Intermediate CA" in chain.missing["issuer"]
    assert chain.missing["aki"] == pki.int_cert.extensions.get_extension_for_class(
        x509.SubjectKeyIdentifier).value.digest.hex()
    assert not chain.trusted


def test_duplicate_and_extra_certs(pki):
    certs = certs_of(pki.default_leaf, pki.default_int, pki.default_int)
    chain = analyze_chain(certs, pki.roots)
    assert chain.duplicates == [2] and chain.roles[2] == "duplicate"
    extra = certs_of(pki.default_leaf, pki.default_int)
    other = pki.issue_ca("Unrelated CA", issuer_key=pki.root_key, issuer_name=pki.root_name,
                         issuer_pub=pki.root_key.public_key())
    certs2 = [parse_certificate(x["der"]) for x in (pki.default_leaf, pki.default_int, other)]
    chain2 = analyze_chain(certs2, pki.roots)
    assert chain2.extra == [2] and chain2.roles[2] == "extra"


def test_leaf_not_first_and_multiple_leaves(pki):
    certs = certs_of(pki.default_int, pki.default_leaf)
    chain = analyze_chain(certs, pki.roots)
    assert chain.leaf == 1 and chain.path == [1, 0]
    leaf2 = pki.issue_leaf(cn="second.example.test")
    certs2 = [parse_certificate(x["der"]) for x in (pki.default_leaf, leaf2, pki.default_int)]
    chain2 = analyze_chain(certs2, pki.roots)
    assert chain2.leaf == 0 and chain2.multiple_leaves == [1]


def test_no_leaf_when_only_ca(pki):
    certs = certs_of(pki.default_int)
    chain = analyze_chain(certs, pki.roots)
    assert chain.leaf is None and chain.roles == ["ca"]


def test_self_signed_leaf(pki):
    key = ec_key("P256")
    exts = leaf_exts(key.public_key(), key.public_key(), ext_kwargs=None) if False else leaf_exts(
        key.public_key(), key.public_key(), san=("self.example.test",))
    cert = build_cert(make_name("self.example.test"), make_name("self.example.test"), key,
                      key.public_key(), exts=exts)
    c = parse_certificate(cert_der(cert))
    chain = analyze_chain([c], pki.roots)
    assert chain.leaf == 0 and chain.self_signed_indices == [0]
    assert chain.anchor_kind == "bundle-self-signed" and chain.trusted is False


def test_signature_tampered_detected(pki):
    leaf = pki.issue_leaf()
    parsed = parse_certificate(leaf["der"])
    tampered = bytearray(leaf["der"])
    # 마지막 서명 바이트를 바꾼다
    tampered[-1] ^= 0x01
    bad = parse_certificate(bytes(tampered))
    chain = analyze_chain([bad, parse_certificate(pki.int_cert_der)] if hasattr(pki, "int_cert_der")
                          else [bad, parse_certificate(cert_der(pki.int_cert))], pki.roots)
    assert chain.leaf == 0
    assert chain.links and chain.links[0].signature_ok is False
    assert 0 in chain.signature_invalid and chain.trusted is False


def test_ed25519_signature_uncheckable(pki):
    from cryptography.hazmat.primitives.asymmetric import ed25519
    ed_key = ed25519.Ed25519PrivateKey.generate()
    # Ed25519 로 서명한 CA 를 만들고 (cryptography 가 만듦) 그 아래 리프를 발급한다.
    ca_cert = build_cert(make_name("Ed CA"), pki.root_name, pki.root_key, ed_key.public_key(), exts=[])
    ca = parse_certificate(cert_der(ca_cert))
    assert ca.spki.key_type == "Ed25519"
    # Ed25519 CA 가 서명한 인증서 (cryptography 는 Ed25519 로 서명 가능)
    from cryptography import x509 as cx
    from cryptography.hazmat.primitives import hashes
    leaf_key = ec_key("P256")
    exts = leaf_exts(leaf_key.public_key(), ed_key.public_key())
    b = (cx.CertificateBuilder().subject_name(make_name("ed-leaf.example.test"))
         .issuer_name(make_name("Ed CA")).public_key(leaf_key.public_key())
         .serial_number(cx.random_serial_number()).not_valid_before(utc(2026, 12, 1))
         .not_valid_after(utc(2027, 3, 1)))
    for ext, critical in exts:
        b = b.add_extension(ext, critical=critical)
    leaf = parse_certificate(cert_der(b.sign(ed_key, None)))
    chain = analyze_chain([leaf, ca], [])
    assert chain.links and chain.links[0].signature_ok is None
    assert 0 in chain.uncheckable


def test_aki_ski_mismatch(pki):
    leaf = pki.issue_leaf(ext_kwargs={"aki": b"\x00" * 20})
    chain = analyze_chain([parse_certificate(leaf["der"]), parse_certificate(cert_der(pki.int_cert))], pki.roots)
    assert chain.links[0].aki_match is False


def test_ca_constraint_cases(pki):
    # CA:false 중간
    bad_int = pki.issue_ca("No CA", ca=False)
    leaf = pki.issue_leaf(issuer_key=bad_int["key"], issuer_name=make_name("No CA"),
                          issuer_pub=bad_int["key"].public_key())
    chain = analyze_chain([parse_certificate(leaf["der"]), parse_certificate(bad_int["der"])], [])
    kinds = [c["kind"] for c in chain.constraints]
    assert "ca-false" in kinds
    # keyCertSign 없는 중간
    from conftest import ku
    nocs = pki.issue_ca("No CertSign", ku_ext=ku(digital=True))
    leaf2 = pki.issue_leaf(issuer_key=nocs["key"], issuer_name=make_name("No CertSign"),
                           issuer_pub=nocs["key"].public_key())
    chain2 = analyze_chain([parse_certificate(leaf2["der"]), parse_certificate(nocs["der"])], [])
    assert "no-certsign" in [c["kind"] for c in chain2.constraints]
    # EKU 가 serverAuth 를 막는 중간
    from conftest import CLIENT_AUTH
    eku_int = pki.issue_ca("Client Only CA", eku=[CLIENT_AUTH])
    leaf3 = pki.issue_leaf(issuer_key=eku_int["key"], issuer_name=make_name("Client Only CA"),
                           issuer_pub=eku_int["key"].public_key())
    chain3 = analyze_chain([parse_certificate(leaf3["der"]), parse_certificate(eku_int["der"])], [])
    assert "ca-eku" in [c["kind"] for c in chain3.constraints]
    # BC 없는 중간
    nobc = pki.issue_ca("No BC", bc=False)
    leaf4 = pki.issue_leaf(issuer_key=nobc["key"], issuer_name=make_name("No BC"),
                           issuer_pub=nobc["key"].public_key())
    chain4 = analyze_chain([parse_certificate(leaf4["der"]), parse_certificate(nobc["der"])], [])
    assert "bc-missing" in [c["kind"] for c in chain4.constraints]


def test_pathlen_exceeded(pki):
    top = pki.issue_ca("PathLen0 CA", path_len=0)
    lower = pki.issue_ca("Lower CA", issuer_key=top["key"], issuer_name=make_name("PathLen0 CA"),
                         issuer_pub=top["key"].public_key())
    leaf = pki.issue_leaf(issuer_key=lower["key"], issuer_name=make_name("Lower CA"),
                          issuer_pub=lower["key"].public_key())
    certs = [parse_certificate(x["der"]) for x in (leaf, lower, top)]
    chain = analyze_chain(certs, pki.roots)
    pathlen = [c for c in chain.constraints if c["kind"] == "pathlen"]
    assert pathlen and pathlen[0]["path_len"] == 0 and pathlen[0]["below"] == 1


def test_load_roots_and_trust_store(pki, tmp_path):
    roots = load_roots(pki.root_pem)
    assert len(roots) == 1 and roots[0].is_ca
    # DER 하나도 읽는다
    assert len(load_roots(cert_der(pki.root_cert))) == 1
    # 파일 경로
    path = tmp_path / "roots.pem"
    path.write_text(pki.root_pem)
    roots2, label = load_trust_store(str(path))
    assert len(roots2) == 1 and label == "roots.pem"
    with pytest.raises(FileNotFoundError):
        trust_store_path(str(tmp_path / "nope.pem"))
    with pytest.raises(ValueError):
        trust_store_path("system") if False else load_roots("not a pem")
    with pytest.raises(ValueError):
        load_roots(b"-----BEGIN CERTIFICATE-----\nMAA=\n-----END CERTIFICATE-----\n")


def test_certifi_or_system_store_if_available(pki):
    roots = None
    try:
        roots, label = load_trust_store("certifi")
    except ValueError:
        roots, label = load_trust_store("system")
    assert roots and len(roots) > 10
    # 사설 루트는 공개 저장소에 없다
    chain = analyze_chain([parse_certificate(pki.default_leaf["der"]),
                           parse_certificate(cert_der(pki.int_cert))], roots)
    assert chain.trusted is False
    assert chain.missing is not None and "Test Root CA" in chain.missing["issuer"]
