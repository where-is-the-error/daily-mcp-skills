"""확장 해석 — SAN·BC·KU·EKU·AKI/SKI·AIA·CRLDP·NC·정책·TLSFeature·SCT."""

from __future__ import annotations

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from cert_guard import der as D
from cert_guard.extensions import (AiaValue, BasicConstraints, ExtValue, NameConstraints, SanValue,
                                   parse_extensions)
from cert_guard.x509 import parse_certificate
from conftest import (ANY_EKU, CLIENT_AUTH, NETSCAPE_OID, POISON_OID, SCT_OID, SERVER_AUTH, ca_exts,
                      cert_der, der_ext, ec_key, ku, leaf_exts, raw_cert)


def ext_of(cert, name):
    e = cert.ext(name)
    assert e is not None, name
    return e.value


def test_san_all_general_name_kinds():
    key = ec_key("P256")
    spki = key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)
    san_body = D.tlv_bytes(
        0x30,
        D.tlv_bytes(0x82, b"a.test") + D.tlv_bytes(0x82, b"b.test")
        + D.tlv_bytes(0x87, b"\xc0\x00\x02\x01") + D.tlv_bytes(0x87, bytes(16))
        + D.tlv_bytes(0x86, b"https://x.test/") + D.tlv_bytes(0x81, b"a@b.test")
        + D.tlv_bytes(0xA4, b"\x30\x00") + D.tlv_bytes(0x87, b"\x01\x02"))
    cert = parse_certificate(raw_cert(spki_der=spki, extensions=[der_ext("2.5.29.17", san_body)]))
    san = cert.san
    assert san.dns == ["a.test", "b.test"]
    assert san.ips[0] == "192.0.2.1" and san.ips[1] == "::"
    assert any(v.startswith("?") for v in san.ips[2:])  # 2바이트 IP 는 '?'
    assert san.uris == ["https://x.test/"] and san.emails == ["a@b.test"]
    assert 4 in san.other_kinds and -1 not in san.other_kinds


def test_san_misplaced_child_is_noted():
    raw_exts = [der_ext("2.5.29.17", D.tlv_bytes(0x30, D.tlv_bytes(0x02, b"\x01")))]
    c = parse_certificate(raw_cert(extensions=raw_exts))
    san = c.ext("SAN").value
    assert san.dns == [] and -1 in san.other_kinds


def test_basic_constraints_variants():
    for value, ca, path in [
        (D.tlv_bytes(0x30, b""), False, None),
        (D.tlv_bytes(0x30, D.tlv_bytes(0x01, b"\xff")), True, None),
        (D.tlv_bytes(0x30, D.tlv_bytes(0x01, b"\xff") + D.tlv_bytes(0x02, b"\x00")), True, 0),
        (D.tlv_bytes(0x30, D.tlv_bytes(0x02, b"\x02")), False, 2),
    ]:
        c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.19", value, critical=True)]))
        bc = c.basic_constraints
        assert (bc.ca, bc.path_len) == (ca, path)
    bad = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.19", D.tlv_bytes(0x30, D.tlv_bytes(0x04, b"x")))]))
    assert bad.ext("BasicConstraints").error


def test_key_usage_bits_and_unused():
    for bits_bytes, unused, expect in [
        (b"\x80", 7, ["digitalSignature"]),
        (b"\xa0", 5, ["digitalSignature", "keyEncipherment"]),
        (b"\x86", 1, ["digitalSignature", "keyCertSign", "cRLSign"]),
        (b"\x01\x00", 7, ["encipherOnly"]),
        (b"\x00\x80", 7, ["decipherOnly"]),
    ]:
        value = D.tlv_bytes(0x03, bytes([unused]) + bits_bytes)
        c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.15", value, critical=True)]))
        assert c.key_usage == expect
    # 9비트를 넘는 비트는 잘라 낸다
    value = D.tlv_bytes(0x03, b"\x00\xff\x80")
    c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.15", value)]))
    assert len(c.key_usage) == 9


def test_eku_and_any():
    seq = D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.3.6.1.5.5.7.3.1"))
                      + D.tlv_bytes(0x06, D.encode_oid("2.5.29.37.0")))
    c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.37", seq)]))
    assert c.eku == ["1.3.6.1.5.5.7.3.1", "2.5.29.37.0"]


def test_ski_aki_and_aia_crldp(pki):
    leaf = parse_certificate(cert_der(pki.leaf_cert))
    assert leaf.ski == pki.leaf_cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest.hex()
    aki_dict = leaf.aki
    assert aki_dict["key_id"] == pki.int_cert.extensions.get_extension_for_class(
        x509.SubjectKeyIdentifier).value.digest.hex()
    assert aki_dict["serial"] is None
    assert isinstance(leaf.aia, AiaValue)
    assert isinstance(leaf.crldp, list) and leaf.crldp[0].startswith("https://")
    auth_key = D.tlv_bytes(0x30, D.tlv_bytes(0x80, b"\xaa\xbb") + D.tlv_bytes(0x82, b"\x05"))
    c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.35", auth_key)]))
    assert c.aki == {"key_id": "aabb", "issuer_names": None, "serial": 5}


def test_name_constraints_and_policies():
    nc = D.tlv_bytes(0x30,
                     D.tlv_bytes(0xA0, D.tlv_bytes(0x30, D.tlv_bytes(0x82, b".example.test")))
                     + D.tlv_bytes(0xA1, D.tlv_bytes(0x30, D.tlv_bytes(0x82, b"bad.example.test"))))
    pol = D.tlv_bytes(0x30, D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("2.23.140.1.2.1")))
                      + D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("2.23.140.1.1"))
                                    + D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.3.6.1.5.5.7.2.1")))))
    c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.30", nc, critical=True),
                                               der_ext("2.5.29.32", pol)]))
    nc_val = c.name_constraints
    assert isinstance(nc_val, NameConstraints)
    assert nc_val.permitted_dns == [".example.test"] and nc_val.excluded_dns == ["bad.example.test"]
    assert c.policies == ["2.23.140.1.2.1", "2.23.140.1.1"]


def test_tls_feature_and_sct_and_poison_and_netscape():
    tf = D.tlv_bytes(0x30, D.tlv_bytes(0x02, b"\x05"))
    c = parse_certificate(raw_cert(extensions=[der_ext("1.3.6.1.5.5.7.1.24", tf),
                                               der_ext("1.3.6.1.4.1.11129.2.4.3", b"\x05\x00"),
                                               der_ext("2.16.840.1.113730.1.1", D.tlv_bytes(0x03, b"\x07\x80"))]))
    assert c.tls_feature == [5]
    assert c.sct_count is None and c.ext("CTPoison") is not None
    assert c.ext("NetscapeCertType").value == ["sslClient"]


def test_sct_counts(pki):
    from conftest import sct_extension
    for count in (1, 2, 3):
        pub = pki.root_key.public_key() if False else ec_key("P256").public_key()
        c_cert = parse_certificate(raw_cert(extensions=[der_ext(SCT_OID.dotted_string, sct_extension(count).value)]))
        assert c_cert.sct_count == count
    # 깨진 SCT — 잘린 길이
    broken = der_ext(SCT_OID.dotted_string, D.tlv_bytes(0x04, b"\x00\x05\x00"))
    c = parse_certificate(raw_cert(extensions=[broken]))
    assert c.sct_count is None and c.ext("SCT").error


def test_extensions_sequence_builder_and_errors():
    ext1 = der_ext("2.5.29.14", D.tlv_bytes(0x04, b"\x01\x02"))
    ext2 = der_ext("2.5.29.19", D.tlv_bytes(0x30, b""), critical=True)
    seq = D.read_tlv(D.tlv_bytes(0x30, ext1 + ext2))
    parsed = parse_extensions(D.tlv_bytes(0x30, ext1 + ext2), seq)
    assert [e.name for e in parsed] == ["SKI", "BasicConstraints"]
    assert parsed[0].critical is False and parsed[1].critical is True
    assert parsed[0].known and parsed[1].known
    unknown = parse_extensions(D.tlv_bytes(0x30, der_ext("1.2.3.4.5.6", b"\x05\x00", critical=True)),
                               D.read_tlv(D.tlv_bytes(0x30, der_ext("1.2.3.4.5.6", b"\x05\x00", critical=True))))
    assert unknown[0].known is False and unknown[0].critical and unknown[0].name is None


def test_duplicate_extension_kept_twice():
    ext = der_ext("2.5.29.19", D.tlv_bytes(0x30, D.tlv_bytes(0x01, b"\xff")))
    c = parse_certificate(raw_cert(extensions=[ext, ext]))
    assert len(c.extensions) == 2 and [e.name for e in c.extensions] == ["BasicConstraints"] * 2


def test_extension_trailing_bytes_error():
    value = D.tlv_bytes(0x30, b"") + b"\x00"
    c = parse_certificate(raw_cert(extensions=[der_ext("2.5.29.19", value)]))
    assert c.ext("BasicConstraints").error


def test_name_constraints_from_cryptography(pki):
    """cryptography 가 만든 NameConstraints DER 을 그대로 읽는다."""
    nc = x509.NameConstraints(
        permitted_subtrees=[x509.DNSName(".example.test")],
        excluded_subtrees=[x509.DNSName("bad.example.test")])
    ca = pki.issue_ca("Constrained CA", issuer_key=pki.int_key, issuer_name=pki.int_name,
                      issuer_pub=pki.int_key.public_key(), nc=nc)
    parsed = parse_certificate(ca["der"])
    assert parsed.name_constraints.permitted_dns == [".example.test"]
    assert parsed.name_constraints.excluded_dns == ["bad.example.test"]
    assert parsed.ext("NameConstraints").critical is True
