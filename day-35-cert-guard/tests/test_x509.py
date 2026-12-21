"""X.509 인증서 읽기 — cryptography 가 만든 인증서와 필드를 맞대 본다."""

from __future__ import annotations

import hashlib

import pytest
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import serialization

from cert_guard import der as D
from cert_guard.x509 import CURVES, parse_certificate, same_name
from conftest import (AT, cert_der, der_alg, der_ext, der_name, ec_key, fake_rsa_pub, ku, leaf_exts,
                      make_name, raw_cert, utc)


def test_fields_match_cryptography(pki):
    c = parse_certificate(cert_der(pki.leaf_cert))
    ref = pki.leaf_cert
    assert c.version == ref.version.value + 1 == 3
    assert c.serial == ref.serial_number
    assert c.subject.cn == ref.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
    assert c.subject.o == "Test Org"
    assert c.issuer.cn == "Test Intermediate CA"
    assert c.not_before == ref.not_valid_before_utc
    assert c.not_after == ref.not_valid_after_utc
    assert c.sig_alg.oid == ref.signature_algorithm_oid.dotted_string
    assert c.sig_alg.kind == "ecdsa" and c.sig_alg.hash_name == "sha256"
    assert c.spki.key_type == "EC" and c.spki.curve_name == "prime256v1" and c.spki.bits == 256
    assert c.spki.alg_oid == "1.2.840.10045.2.1"
    assert c.fingerprint_sha256 == hashlib.sha256(cert_der(ref)).hexdigest()
    assert c.fingerprint_sha1 == hashlib.sha1(cert_der(ref)).hexdigest()
    assert c.fp256().startswith(c.fingerprint_sha256[:2].upper() + ":")
    san_ref = ref.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert c.dns_names == list(san_ref.get_values_for_type(x509.DNSName))
    ski_ref = ref.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest.hex()
    aki_ref = ref.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value.key_identifier.hex()
    assert c.ski == ski_ref and c.aki["key_id"] == aki_ref
    assert c.is_ca is False and c.self_issued is False
    assert c.has_san and c.subj_cn == "shop.example.test"
    assert c.short() == "#1 shop.example.test"


def test_extension_accessors(pki):
    c = parse_certificate(cert_der(pki.leaf_cert))
    bc = c.basic_constraints
    assert bc.ca is False and bc.path_len is None
    assert c.key_usage == ["digitalSignature"]
    assert c.eku == ["1.3.6.1.5.5.7.3.1"]
    aia = c.aia
    assert aia.ocsp == ["https://ocsp.example.test"]
    assert aia.ca_issuers == ["https://ca.example.test/int.pem"]
    assert c.crldp == ["https://crl.example.test/int.crl"]
    assert c.policies == ["2.23.140.1.2.1"]
    assert c.sct_count == 2
    assert c.tls_feature is None and c.name_constraints is None
    assert c.ext("SAN") is not None and c.ext("SAN").critical is False
    assert c.ext("NoSuchExt") is None and c.ext_value("NoSuchExt") is None


def test_ca_certificate(pki):
    c = parse_certificate(cert_der(pki.int_cert))
    assert c.is_ca is True and c.basic_constraints.path_len == 0
    assert "keyCertSign" in c.key_usage and "digitalSignature" not in c.key_usage
    assert c.self_issued is False
    root = parse_certificate(cert_der(pki.root_cert))
    assert root.self_issued and root.is_ca
    assert root.spki.curve_name == "secp384r1" and root.spki.bits == 384


def test_same_name_raw_and_canonical(pki):
    c = parse_certificate(cert_der(pki.leaf_cert))
    i = parse_certificate(cert_der(pki.int_cert))
    assert same_name(c.subject, c.subject) and not same_name(c.subject, i.subject)
    assert same_name(c.issuer, i.subject)
    assert c.subject.text() == "C=US, O=Test Org, CN=shop.example.test"
    assert [a.label for a in c.subject.attrs] == ["C", "O", "CN"]


def test_rsa_spkis_and_exponents():
    for bits, e in [(1024, 65537), (2048, 65537), (8192, 65537), (2048, 3)]:
        pub = fake_rsa_pub(bits, e)
        spki = pub.public_bytes(serialization.Encoding.DER,
                                serialization.PublicFormat.SubjectPublicKeyInfo)
        cert = raw_cert(spki_der=spki)
        c = parse_certificate(cert)
        assert c.spki.key_type == "RSA" and c.spki.bits == bits and c.spki.rsa_e == e
        assert c.spki.rsa_n.bit_length() == bits


def test_ec_curves_and_ed25519():
    for name, oid in [("P521", "secp521r1"), ("P384", "secp384r1"), ("K256", "secp256k1")]:
        key = ec_key(name)
        spki = key.public_key().public_bytes(serialization.Encoding.DER,
                                             serialization.PublicFormat.SubjectPublicKeyInfo)
        c = parse_certificate(raw_cert(spki_der=spki))
        assert c.spki.curve_name == oid and c.spki.bits == CURVES[c.spki.curve_oid][1]
    from cryptography.hazmat.primitives.asymmetric import ed25519
    ed = ed25519.Ed25519PrivateKey.generate().public_key()
    spki = ed.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    c = parse_certificate(raw_cert(spki_der=spki))
    assert c.spki.key_type == "Ed25519" and c.spki.bits == 256


def test_unknown_spki_algorithm():
    alg = D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.2.3.4.5")))
    spki = D.tlv_bytes(0x30, alg + D.tlv_bytes(0x03, b"\x00\x04\x01"))
    c = parse_certificate(raw_cert(spki_der=spki))
    assert c.spki.key_type == "unknown" and c.spki.bits is None


def test_versions_serial_unique_id():
    v1 = parse_certificate(raw_cert(version=1, extensions=None))
    assert v1.version == 1 and v1.extensions == []
    v2 = parse_certificate(raw_cert(version=2, unique_id=True))
    assert v2.version == 2 and v2.unique_ids_present
    v5 = parse_certificate(raw_cert(version=5))
    assert v5.version == 5
    neg = parse_certificate(raw_cert(serial=b"\xff\x01"))
    assert neg.serial == -255
    big = parse_certificate(raw_cert(serial=b"\x01" + b"\x00" * 20))
    assert len(big.serial_bytes) == 21


def test_generalized_time_and_time_strings():
    c = parse_certificate(raw_cert(not_before=utc(2049, 12, 31), not_after=utc(2050, 1, 2)))
    assert c.not_before.year == 2049 and c.not_after.year == 2050
    assert c.not_before_raw.endswith("Z")


def test_sig_algorithm_mismatch_detected():
    c = parse_certificate(raw_cert(tbs_sig_oid="1.2.840.113549.1.1.11",
                                   sig_oid="1.2.840.10045.4.3.2"))
    assert c.sig_alg.oid != c.tbs_sig_alg.oid


def test_parse_errors():
    good = raw_cert()
    with pytest.raises(D.DerError):
        parse_certificate(good + b"\x00")  # 뒤에 남는 바이트
    with pytest.raises(D.DerError):
        parse_certificate(b"")
    with pytest.raises(D.DerError):
        parse_certificate(b"\x30\x03\x02\x01\x01")
    with pytest.raises(D.DerError):
        parse_certificate(b"\x30\x80\x00\x00")
    # 알 수 없는 TBS 항목 → 구조 깨짐으로 표시
    alg = der_alg("1.2.840.10045.4.3.2", b"")
    tbs = (D.tlv_bytes(0xA0, D.tlv_bytes(0x02, b"\x02")) + D.tlv_bytes(0x02, b"\x01") + alg
           + der_name("I") + D.tlv_bytes(0x30, D.tlv_bytes(0x17, b"261201000000Z") + D.tlv_bytes(0x17, b"270301000000Z"))
           + der_name("S") + __import__("conftest")._DEFAULT_SPKI + D.tlv_bytes(0x84, b"\x00"))
    broken = D.tlv_bytes(0x30, D.tlv_bytes(0x30, tbs) + alg + D.tlv_bytes(0x03, b"\x00" + b"\x11" * 8))
    c = parse_certificate(broken)
    assert c.ext_structure_ok is False and c.ext_errors


def test_unparsed_extension_value_kept_as_error():
    bad_san = der_ext("2.5.29.17", b"\x02\x01\x00")
    c = parse_certificate(raw_cert(extensions=[bad_san]))
    ev = c.ext("SAN")
    assert ev is not None and ev.error and ev.value is None
    assert c.ext_structure_ok is True and c.ext_errors


def test_pss_algorithm_identifier_parse():
    # RSASSA-PSS 파라미터가 있는 서명 알고리즘
    hash_alg = der_alg("2.16.840.1.101.3.4.2.1")  # sha256
    mgf = der_alg("1.2.840.113549.1.1.8", hash_alg)
    params = D.tlv_bytes(0x30, D.tlv_bytes(0xA0, hash_alg) + D.tlv_bytes(0xA1, mgf)
                         + D.tlv_bytes(0xA2, D.tlv_bytes(0x02, b"\x20")))
    pss_alg = D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.2.840.113549.1.1.10")) + params)
    spki = fake_rsa_pub(2048).public_bytes(serialization.Encoding.DER,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    tbs = (D.tlv_bytes(0xA0, D.tlv_bytes(0x02, b"\x02")) + D.tlv_bytes(0x02, b"\x07") + pss_alg
           + der_name("PSS Issuer")
           + D.tlv_bytes(0x30, D.tlv_bytes(0x17, b"261201000000Z") + D.tlv_bytes(0x17, b"270301000000Z"))
           + der_name("PSS Subject") + spki)
    der = D.tlv_bytes(0x30, D.tlv_bytes(0x30, tbs) + pss_alg + D.tlv_bytes(0x03, b"\x00" + b"\x01" * 256))
    c = parse_certificate(der)
    assert c.sig_alg.kind == "rsa-pss" and c.sig_alg.hash_name == "sha256"
    assert c.sig_alg.pss == {"hash": "sha256", "mgf_hash": "sha256", "salt_len": 32, "trailer": 1}
