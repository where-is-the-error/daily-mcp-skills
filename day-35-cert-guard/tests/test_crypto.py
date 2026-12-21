"""서명 검증(RSA·ECDSA)과 호스트 이름 맞춤."""

from __future__ import annotations

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from cert_guard import der as D
from cert_guard.crypto import (CURVES_BY_NAME, as_ip, dnsname_problem, ec_point_decode,
                               ec_point_on_curve, match_hostname, normalize_host,
                               public_key_problem, verify_signature, wildcard_matches,
                               wildcard_problem)
from cert_guard.x509 import parse_certificate
from conftest import (AT, build_cert, cert_der, ec_key, fake_rsa_pub, ku, leaf_exts, make_name,
                      raw_cert, utc)


def _pair(issuer_key, key=None, *, hash_alg=hashes.SHA256(), rsa_padding=None, exts=None):
    key = key or ec_key("P256")
    builder = (x509.CertificateBuilder().subject_name(make_name("leaf"))
               .issuer_name(make_name("issuer")).public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(utc(2026, 12, 1)).not_valid_after(utc(2027, 3, 1)))
    for ext, critical in (exts or []):
        builder = builder.add_extension(ext, critical=critical)
    cert = builder.sign(issuer_key, hash_alg, rsa_padding=rsa_padding)
    issuer = build_cert(make_name("issuer"), make_name("issuer"), issuer_key, issuer_key.public_key(), exts=[])
    return parse_certificate(cert_der(cert)), parse_certificate(cert_der(issuer))


def test_ecdsa_sha256_sha384_sha512():
    for curve, key_cls in [("P256", ec.SECP256R1), ("P384", ec.SECP384R1), ("P521", ec.SECP521R1),
                           ("K256", ec.SECP256K1)]:
        issuer_key = ec_key(curve)
        for hash_alg, hash_name in [(hashes.SHA256(), "sha256"), (hashes.SHA384(), "sha384"),
                                    (hashes.SHA512(), "sha512")]:
            if curve == "K256" and hash_name == "sha512":
                continue
            leaf, issuer = _pair(issuer_key, hash_alg=hash_alg)
            ok, reason = verify_signature(leaf, issuer)
            assert ok is True, (curve, hash_name, reason)
            assert leaf.sig_alg.kind == "ecdsa" and leaf.sig_alg.hash_name == hash_name


def test_ecdsa_tampered_fails():
    issuer_key = ec_key("P256")
    leaf, issuer = _pair(issuer_key)
    leaf.sig_bytes = leaf.sig_bytes[:-1] + bytes([leaf.sig_bytes[-1] ^ 1])
    ok, reason = verify_signature(leaf, issuer)
    assert ok is False and "불일치" in reason
    # 다른 키로는 실패
    other = _pair(ec_key("P256"))[1]
    leaf2, _ = _pair(issuer_key)
    assert verify_signature(leaf2, other)[0] is False


def test_rsa_pkcs1_and_pss():
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for hash_alg, hash_name in [(hashes.SHA256(), "sha256"), (hashes.SHA384(), "sha384")]:
        leaf, issuer = _pair(rsa_key, hash_alg=hash_alg)
        assert leaf.sig_alg.kind == "rsa-pkcs1" and leaf.sig_alg.hash_name == hash_name
        ok, reason = verify_signature(leaf, issuer)
        assert ok is True, reason
    # PSS
    leaf, issuer = _pair(rsa_key, hash_alg=hashes.SHA256(),
                         rsa_padding=padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32))
    assert leaf.sig_alg.kind == "rsa-pss" and leaf.sig_alg.hash_name == "sha256"
    assert leaf.sig_alg.pss["salt_len"] == 32
    ok, reason = verify_signature(leaf, issuer)
    assert ok is True, reason
    leaf.sig_bytes = bytes([leaf.sig_bytes[0] ^ 0xFF]) + leaf.sig_bytes[1:]
    assert verify_signature(leaf, issuer)[0] is False


def test_rsa_pkcs1_sha1_verified_with_manual_signature():
    """cryptography 50 은 SHA-1 서명을 거부하므로, RSA 개인키 숫자로 직접 서명해 검증을 확인한다."""
    import hashlib
    from cert_guard.crypto import DIGEST_INFO
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    spki = rsa_key.public_key().public_bytes(serialization.Encoding.DER,
                                             serialization.PublicFormat.SubjectPublicKeyInfo)
    sha1_oid = "1.2.840.113549.1.1.5"
    draft = raw_cert(sig_oid=sha1_oid, spki_der=spki, sig_alg_params=b"\x05\x00")
    parsed = parse_certificate(draft)
    k = (rsa_key.key_size + 7) // 8
    prefix = DIGEST_INFO["sha1"]
    digest = hashlib.sha1(parsed.tbs_der).digest()
    em = b"\x00\x01" + b"\xff" * (k - 3 - len(prefix) - len(digest)) + b"\x00" + prefix + digest
    priv = rsa_key.private_numbers()
    s = pow(int.from_bytes(em, "big"), priv.d, priv.public_numbers.n)
    sig = s.to_bytes(k, "big")
    der = D.tlv_bytes(0x30, parsed.tbs_der + D.tlv_bytes(
        0x30, D.tlv_bytes(0x06, D.encode_oid(sha1_oid)) + b"\x05\x00") + D.tlv_bytes(0x03, b"\x00" + sig))
    leaf = parse_certificate(der)
    assert leaf.sig_alg.kind == "rsa-pkcs1" and leaf.sig_alg.hash_name == "sha1"
    issuer_cert = build_cert(make_name("issuer"), make_name("issuer"), rsa_key,
                             rsa_key.public_key(), exts=[])
    issuer = parse_certificate(cert_der(issuer_cert))
    ok, reason = verify_signature(leaf, issuer)
    assert ok is True, reason
    # 한 바이트만 바꾸면 실패
    bad_der = D.tlv_bytes(0x30, parsed.tbs_der + D.tlv_bytes(
        0x30, D.tlv_bytes(0x06, D.encode_oid(sha1_oid)) + b"\x05\x00")
        + D.tlv_bytes(0x03, b"\x00" + sig[:-1] + bytes([sig[-1] ^ 1])))
    assert verify_signature(parse_certificate(bad_der), issuer)[0] is False


def test_alg_mismatch_and_unsupported():
    issuer_key = ec_key("P256")
    leaf, issuer = _pair(issuer_key)
    leaf.tbs_sig_alg.oid = "1.2.840.113549.1.1.11"
    ok, reason = verify_signature(leaf, issuer)
    assert ok is False and "알고리즘" in reason
    # Ed25519 서명은 검증하지 않는다(None)
    from cert_guard.x509 import AlgId
    leaf.sig_alg = AlgId(oid="1.3.101.112", kind="ed25519", name="Ed25519")
    leaf.tbs_sig_alg = leaf.sig_alg
    assert verify_signature(leaf, issuer)[0] is None
    # issuer 키 종류 불일치
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf2, _ = _pair(issuer_key)
    rsa_issuer = parse_certificate(cert_der(build_cert(make_name("I"), make_name("I"), rsa_key,
                                                       rsa_key.public_key(), exts=[])))
    assert verify_signature(leaf2, rsa_issuer)[0] is False


def test_bad_signature_encoding():
    issuer_key = ec_key("P256")
    leaf, issuer = _pair(issuer_key)
    leaf.sig_bytes = b"\x30\x03\x02\x01\x01"  # SEQUENCE 지만 INTEGER 1개
    assert verify_signature(leaf, issuer)[0] is False
    leaf.sig_bytes = b""
    assert verify_signature(leaf, issuer)[0] is False


def test_ec_point_validation_and_off_curve():
    key = ec_key("P256")
    curve = CURVES_BY_NAME["prime256v1"]
    point = ec_point_decode(curve, key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    assert point and ec_point_on_curve(curve, *point)
    x, y = point
    assert not ec_point_on_curve(curve, x, y ^ 1)
    # 인증서 공개키를 곡선 밖 점으로 바꿔 끼운다
    spki = key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)
    # BIT STRING 안의 마지막 바이트를 뒤집는다: SPKI 끝 1바이트
    broken_spki = spki[:-1] + bytes([spki[-1] ^ 0x01])
    cert = parse_certificate(raw_cert(spki_der=broken_spki))
    assert public_key_problem(cert) == "off-curve"
    good = parse_certificate(raw_cert(spki_der=spki))
    assert public_key_problem(good) is None
    # 압축 점(0x02/0x03)은 인코딩을 읽지 못함으로
    compressed = key.public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.CompressedPoint)
    spki_compressed = D.tlv_bytes(
        0x30,
        D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.2.840.10045.2.1"))
                    + D.tlv_bytes(0x06, D.encode_oid("1.2.840.10045.3.1.7")))
        + D.tlv_bytes(0x03, b"\x00" + compressed))
    cert2 = parse_certificate(raw_cert(spki_der=spki_compressed))
    assert public_key_problem(cert2) == "point-encoding"


# ------------------------------------------------------------------ 호스트 이름
def test_wildcard_matching_table():
    cases = [
        ("*.example.com", "a.example.com", True),
        ("*.example.com", "a.b.example.com", False),
        ("*.example.com", "example.com", False),
        ("*.example.com", "notexample.com", False),
        ("*.example.com", "A.Example.COM", True),
        ("f*.example.com", "foo.example.com", False),
        ("*.*.example.com", "a.b.example.com", False),
        ("*.com", "example.com", False),
    ]
    for pattern, host, expected in cases:
        assert wildcard_matches(pattern.lower(), host.lower()) is expected, (pattern, host)


def test_wildcard_problem_table():
    assert wildcard_problem("*.example.com") is None
    assert wildcard_problem("example.com") is None
    assert wildcard_problem("f*.example.com") == "partial"
    assert wildcard_problem("*example.com") == "partial"
    assert wildcard_problem("*.*.example.com") == "multi"
    assert wildcard_problem("*.com") == "broad"
    assert wildcard_problem("*.") == "broad"
    assert wildcard_problem("a*.*.example.com") == "multi"


def test_dnsname_problem_table():
    assert dnsname_problem("shop.example.com") is None
    assert dnsname_problem("*.example.com") is None
    assert dnsname_problem("") == "empty"
    assert dnsname_problem("münchen.example.com") == "non-ascii"
    assert dnsname_problem("example.com.") == "trailing-dot"
    assert dnsname_problem("example..com") == "empty-label"
    assert dnsname_problem("bad name.com") == "space"
    assert dnsname_problem("-bad.com") == "bad-char"
    assert dnsname_problem("a" * 64 + ".com") == "label-length"
    assert dnsname_problem(".".join(["a" * 60] * 5)) == "too-long"


def test_normalize_and_ip():
    assert normalize_host(" Shop.Example.COM. ") == "shop.example.com"
    assert normalize_host("münchen.example.test") == "xn--mnchen-3ya.example.test"
    assert str(as_ip("192.0.2.1")) == "192.0.2.1"
    assert as_ip("example.com") is None


def _cert_with_san(pki, **kwargs):
    leaf = pki.issue_leaf(ext_kwargs={"san": None, **kwargs})
    return parse_certificate(leaf["der"])


def test_match_hostname_exact_wildcard_ip_cn(pki):
    cert = _cert_with_san(pki, san=["shop.example.test", "www.example.test", "*.example.test"])
    m = match_hostname(cert, "shop.example.test")
    assert m.matched and m.kind == "exact" and m.used == "shop.example.test"
    m = match_hostname(cert, "api.example.test")
    assert m.matched and m.kind == "wildcard" and m.used == "*.example.test"
    m = match_hostname(cert, "example.test")
    assert not m.matched and m.kind == "none"
    m = match_hostname(cert, "a.b.example.test")
    assert not m.matched
    # IP SAN
    cert_ip = _cert_with_san(pki, san=None, ips=["192.0.2.10"])
    m = match_hostname(cert_ip, "192.0.2.10")
    assert m.matched and m.kind == "ip"
    assert not match_hostname(cert_ip, "192.0.2.11").matched
    # SAN 이 없으면 CN 으로 (구형)
    cert_cn = parse_certificate(pki.issue_leaf(cn="cn-only.example.test",
                                               ext_kwargs={"san": None})["der"])
    m = match_hostname(cert_cn, "cn-only.example.test")
    assert m.matched and m.kind == "cn-fallback"
    # SAN 이 있으면 CN 은 무시한다
    cert_san = _cert_with_san(pki, san=["other.example.test"])
    m = match_hostname(cert_san, "shop.example.test")
    assert not m.matched and m.dns_san_count == 1


def test_match_hostname_unicode_punycode(pki):
    cert = _cert_with_san(pki, raw_dns=["xn--mnchen-3ya.example.test"])
    assert match_hostname(cert, "münchen.example.test").matched is True
    cert_bad = _cert_with_san(pki, raw_dns=["münchen.example.test"])
    assert match_hostname(cert_bad, "xn--mnchen-3ya.example.test").matched is False
    assert match_hostname(cert_bad, "münchen.example.test").matched is False


def test_match_hostname_empty(pki):
    cert = parse_certificate(pki.issue_leaf()["der"])
    m = match_hostname(cert, "")
    assert not m.matched and m.kind == "none"
