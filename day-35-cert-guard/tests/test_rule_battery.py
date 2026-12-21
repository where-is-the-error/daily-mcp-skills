"""규칙 배터리 — 120종 각각을 실제로 걸리게 하는 입력 하나 + 깨끗한 번들은 0건."""

from __future__ import annotations

import base64

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import ObjectIdentifier

from cert_guard import der as D
from cert_guard import rules as R
from cert_guard.audit import audit_bytes, audit_text
from cert_guard.pem import encode_pem
from cert_guard.x509 import parse_certificate
from conftest import (ANY_EKU, AT, CLIENT_AUTH, DV, EV, HOST, NETSCAPE_OID, POISON_OID,
                      SCT_OID, SERVER_AUTH, build_cert, ca_exts, cert_der, cert_pem, der_ext,
                      ec_key, fake_rsa_pub, ku, leaf_exts, make_name, raw_cert, utc)


def _audit_items(pki, items, **kw):
    return pki.audit(items, **kw)


def _leaf(pki, hostname=HOST, at=AT, roots="default", **leaf_kw):
    leaf = pki.issue_leaf(**leaf_kw)
    return pki.audit([leaf, pki.default_int], hostname=hostname, at=at, roots=roots)


def _ext(pki, hostname=HOST, **ext_kw):
    leaf = pki.issue_leaf(ext_kwargs=ext_kw)
    return pki.audit([leaf, pki.default_int], hostname=hostname)


def _single_raw(der_bytes, pki, **kw):
    return pki.audit([der_bytes], **kw)


def _raw_file(pki, data: bytes, **kw):
    return audit_bytes(data, name="raw.pem", hostname=kw.get("hostname", HOST),
                       at_time=kw.get("at_time", AT), roots=kw.get("roots", pki.roots),
                       roots_label="test-root.pem")


def _self_signed_leaf(pki):
    k = ec_key("P256")
    cert = build_cert(make_name("self.example.test"), make_name("self.example.test"), k,
                      k.public_key(), exts=leaf_exts(k.public_key(), k.public_key(),
                                                     san=("self.example.test",)))
    return cert


def _unrecognized(oid: str, value: bytes, critical: bool = False):
    return (x509.UnrecognizedExtension(ObjectIdentifier(oid), value), critical)


def build_cases(pki) -> dict:
    C: dict = {}

    # ------------------------------------------------------------ PEM (18)
    C["pem-empty"] = lambda: pki.audit("")
    C["pem-no-certificate"] = lambda: pki.audit("그냥 글입니다\n")
    C["pem-invalid-base64"] = lambda: pki.audit(
        "-----BEGIN CERTIFICATE-----\n@@@not-base64@@@\n-----END CERTIFICATE-----\n")
    C["pem-mismatched-label"] = lambda: pki.audit(
        "-----BEGIN CERTIFICATE-----\nMAA=\n-----END PRIVATE KEY-----\n")
    C["pem-unclosed-block"] = lambda: pki.audit("-----BEGIN CERTIFICATE-----\nMAA=\n")
    C["pem-empty-block"] = lambda: pki.audit(
        "-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n")
    key_pem = pki.leaf_key.private_bytes(serialization.Encoding.PEM,
                                         serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()).decode()
    C["private-key-in-bundle"] = lambda: pki.audit(pki.leaf_pem + pki.int_pem + key_pem)
    C["pem-unexpected-label"] = lambda: pki.audit(
        pki.leaf_pem + pki.int_pem + "-----BEGIN X509 CRL-----\nMAA=\n-----END X509 CRL-----\n")
    C["pem-trailing-garbage"] = lambda: pki.audit(pki.leaf_pem + pki.int_pem + "메모입니다\n")
    C["pem-leading-text"] = lambda: pki.audit("머리말\n" + pki.leaf_pem + pki.int_pem)
    C["pem-crlf"] = lambda: pki.audit((pki.leaf_pem + pki.int_pem).replace("\n", "\r\n"))
    C["pem-no-trailing-newline"] = lambda: pki.audit((pki.leaf_pem + pki.int_pem).rstrip("\n"))
    C["pem-duplicate-cert"] = lambda: pki.audit([pki.default_leaf, pki.default_int, pki.default_int])
    C["pem-too-many-certs"] = lambda: pki.audit(
        [pki.default_leaf, pki.default_int] + [pki.issue_ca(f"Extra CA {i}") for i in range(4)])
    C["pem-size-over-16k"] = lambda: pki.audit(pki.leaf_pem + pki.int_pem + "x" * 17000)
    C["pem-der-input"] = lambda: _raw_file(pki, pki.default_leaf["der"])
    C["pem-bom"] = lambda: _raw_file(pki, b"\xef\xbb\xbf" + (pki.leaf_pem + pki.int_pem).encode())
    bad_b64 = base64.b64encode(b"\x30\x05abc").decode()
    C["pem-unreadable-der"] = lambda: pki.audit(
        f"-----BEGIN CERTIFICATE-----\n{bad_b64}\n-----END CERTIFICATE-----\n")

    # ------------------------------------------------------------ 구조 (11)
    C["cert-version-v1"] = lambda: _single_raw(raw_cert(version=1), pki)
    C["cert-version-v2"] = lambda: _single_raw(raw_cert(version=2), pki)
    C["cert-version-unknown"] = lambda: _single_raw(raw_cert(version=5), pki)
    C["cert-serial-negative"] = lambda: _single_raw(raw_cert(serial=b"\xff\x01"), pki)
    C["cert-serial-zero"] = lambda: _single_raw(raw_cert(serial=b"\x00"), pki)
    C["cert-serial-over-20"] = lambda: _single_raw(raw_cert(serial=b"\x01" + b"\x00" * 20), pki)
    C["cert-sig-alg-mismatch"] = lambda: _single_raw(
        raw_cert(tbs_sig_oid="1.2.840.113549.1.1.11", sig_oid="1.2.840.10045.4.3.2"), pki)
    C["cert-structure-broken"] = lambda: _single_raw(
        raw_cert(extensions=[D.tlv_bytes(0x02, b"\x01")]), pki)
    C["cert-ext-value-unparsed"] = lambda: _ext(
        pki, san=None, extra=[_unrecognized("2.5.29.17", b"\x02\x01\x00")])
    C["cert-ext-duplicate"] = lambda: _single_raw(
        raw_cert(extensions=[der_ext("2.5.29.19", D.tlv_bytes(0x30, b"")),
                             der_ext("2.5.29.19", D.tlv_bytes(0x30, b""))]), pki)
    C["cert-unique-id-present"] = lambda: _single_raw(raw_cert(unique_id=True), pki)

    # ------------------------------------------------------------ 유효기간 (11)
    C["time-expired"] = lambda: _leaf(pki, not_before=utc(2026, 11, 1), not_after=utc(2026, 12, 1))
    C["time-not-yet-valid"] = lambda: _leaf(pki, not_before=utc(2026, 12, 25),
                                            not_after=utc(2027, 3, 1))
    C["time-validity-backwards"] = lambda: _single_raw(
        raw_cert(not_before=utc(2027, 1, 1), not_after=utc(2026, 12, 1)), pki)
    C["time-expiry-within-7d"] = lambda: _leaf(pki, not_before=utc(2026, 12, 1),
                                               not_after=utc(2026, 12, 24))
    C["time-expiry-within-30d"] = lambda: _leaf(pki, not_before=utc(2026, 12, 1),
                                                not_after=utc(2027, 1, 5, 23, 59, 59))
    C["time-lifetime-over-398"] = lambda: _leaf(pki, not_before=utc(2026, 12, 1),
                                                not_after=utc(2028, 6, 1))
    C["time-lifetime-over-825"] = lambda: _leaf(pki, not_before=utc(2026, 12, 1),
                                                not_after=utc(2029, 6, 1))
    C["time-lifetime-under-7d"] = lambda: _leaf(pki, not_before=utc(2026, 12, 19),
                                                not_after=utc(2026, 12, 23))
    C["time-notafter-midnight-z"] = lambda: _leaf(pki, not_before=utc(2026, 12, 1),
                                                  not_after=utc(2027, 1, 15))
    C["time-leaf-lifetime-le90"] = lambda: _leaf(pki, not_before=utc(2026, 12, 1),
                                                 not_after=utc(2027, 2, 1, 23, 59, 59))
    long_ca = pki.issue_ca("Ancient CA", not_before=utc(2026, 1, 1), not_after=utc(2061, 1, 1))
    C["time-ca-lifetime-over-30y"] = lambda: pki.audit(
        [pki.default_leaf, pki.default_int, long_ca])

    # ------------------------------------------------------------ 체인 (17)
    C["chain-leaf-not-first"] = lambda: pki.audit([pki.default_int, pki.default_leaf])
    C["chain-no-leaf"] = lambda: pki.audit([pki.default_int])
    second_leaf = pki.issue_leaf(cn="second.example.test")
    C["chain-multiple-leaves"] = lambda: pki.audit([pki.default_leaf, second_leaf, pki.default_int])
    C["chain-root-in-bundle"] = lambda: pki.audit(
        [pki.default_leaf, pki.default_int, pki.default_root])
    C["chain-missing-intermediate"] = lambda: pki.audit(pki.leaf_pem)

    def _tampered():
        der = bytearray(pki.default_leaf["der"])
        der[-1] ^= 0x01
        return pki.audit([bytes(der), pki.default_int])
    C["chain-signature-invalid"] = _tampered

    def _ed_uncheckable():
        ed_key = ed25519.Ed25519PrivateKey.generate()
        ca = build_cert(make_name("Ed CA"), pki.root_name, pki.root_key, ed_key.public_key(),
                        exts=[(x509.BasicConstraints(ca=True, path_length=None), True),
                              (ku(digital=False, cert_sign=True, crl_sign=True), True)])
        leaf_key = ec_key("P256")
        b = (x509.CertificateBuilder().subject_name(make_name("ed-leaf.example.test"))
             .issuer_name(make_name("Ed CA")).public_key(leaf_key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(utc(2026, 12, 1))
             .not_valid_after(utc(2027, 3, 1)))
        for ext, critical in leaf_exts(leaf_key.public_key(), ed_key.public_key()):
            b = b.add_extension(ext, critical=critical)
        leaf = b.sign(ed_key, None)
        return pki.audit([leaf, ca], hostname="ed-leaf.example.test", roots=[])
    C["chain-signature-uncheckable"] = _ed_uncheckable
    C["chain-self-signed-leaf"] = lambda: pki.audit(
        [_self_signed_leaf(pki)], hostname="self.example.test")

    def _loop():
        ka, kb = ec_key("P256"), ec_key("P256")
        ca_a = build_cert(make_name("Loop CA A"), make_name("Loop CA B"), kb, ka.public_key(),
                          exts=ca_exts(ka.public_key(), kb.public_key()))
        ca_b = build_cert(make_name("Loop CA B"), make_name("Loop CA A"), ka, kb.public_key(),
                          exts=ca_exts(kb.public_key(), ka.public_key()))
        leaf = pki.issue_leaf(issuer_key=ka, issuer_name=make_name("Loop CA A"),
                              issuer_pub=ka.public_key())
        return pki.audit([leaf, ca_a, ca_b], roots=[])
    C["chain-loop"] = _loop

    def _ca_chain(ca, cn):
        leaf = pki.issue_leaf(issuer_key=ca["key"], issuer_name=make_name(cn),
                              issuer_pub=ca["key"].public_key())
        return pki.audit([leaf, ca])
    C["chain-ca-basic-constraints-missing"] = lambda: _ca_chain(
        pki.issue_ca("No BC CA", bc=False), "No BC CA")
    C["chain-ca-false-on-intermediate"] = lambda: _ca_chain(
        pki.issue_ca("Not CA", ca=False), "Not CA")
    C["chain-ca-no-certsign"] = lambda: _ca_chain(
        pki.issue_ca("No CertSign CA", ku_ext=ku(digital=True)), "No CertSign CA")
    C["chain-ca-eku-restrict"] = lambda: _ca_chain(
        pki.issue_ca("Client Only CA", eku=[CLIENT_AUTH]), "Client Only CA")

    def _pathlen():
        top = pki.issue_ca("PathLen0 CA", path_len=0)
        lower = pki.issue_ca("Lower CA", issuer_key=top["key"], issuer_name=make_name("PathLen0 CA"),
                             issuer_pub=top["key"].public_key())
        leaf = pki.issue_leaf(issuer_key=lower["key"], issuer_name=make_name("Lower CA"),
                              issuer_pub=lower["key"].public_key())
        return pki.audit([leaf, lower, top])
    C["chain-pathlen-exceeded"] = _pathlen
    C["chain-aki-ski-mismatch"] = lambda: _leaf(pki, ext_kwargs={"aki": b"\x00" * 20})
    extra_ca = pki.issue_ca("Extra Unused CA")
    C["chain-extra-cert"] = lambda: pki.audit([pki.default_leaf, pki.default_int, extra_ca])

    def _depth():
        ca4 = pki.issue_ca("Depth CA4", path_len=5)
        ca3 = pki.issue_ca("Depth CA3", path_len=5, issuer_key=ca4["key"],
                           issuer_name=make_name("Depth CA4"), issuer_pub=ca4["key"].public_key())
        ca2 = pki.issue_ca("Depth CA2", path_len=5, issuer_key=ca3["key"],
                           issuer_name=make_name("Depth CA3"), issuer_pub=ca3["key"].public_key())
        ca1 = pki.issue_ca("Depth CA1", path_len=5, issuer_key=ca2["key"],
                           issuer_name=make_name("Depth CA2"), issuer_pub=ca2["key"].public_key())
        leaf = pki.issue_leaf(issuer_key=ca1["key"], issuer_name=make_name("Depth CA1"),
                              issuer_pub=ca1["key"].public_key())
        return pki.audit([leaf, ca1, ca2, ca3, ca4])
    C["chain-depth-over-4"] = _depth

    # ------------------------------------------------------------ 신뢰 경로 (8)
    C["trust-unchecked"] = lambda: pki.audit([pki.default_leaf, pki.default_int], roots=None)
    C["trust-no-roots"] = lambda: pki.audit([pki.default_leaf, pki.default_int], roots="empty")

    def _untrusted():
        fk = ec_key("P384")
        fn = make_name("Fake Root")
        fake_root = build_cert(fn, fn, fk, fk.public_key(), not_before=utc(2026, 1, 1),
                               not_after=utc(2040, 1, 1),
                               exts=[(x509.BasicConstraints(ca=True, path_length=None), True),
                                     (ku(digital=False, cert_sign=True, crl_sign=True), True)])
        ik = ec_key("P256")
        iname = make_name("Fake Intermediate")
        fake_int = build_cert(iname, fn, fk, ik.public_key(), not_before=utc(2026, 6, 1),
                              not_after=utc(2031, 6, 1),
                              exts=ca_exts(ik.public_key(), fk.public_key()))
        leaf = pki.issue_leaf(issuer_key=ik, issuer_name=iname, issuer_pub=ik.public_key())
        return pki.audit([leaf, fake_int, fake_root])
    C["trust-untrusted-root"] = _untrusted

    def _leaf_is_root():
        cert = _self_signed_leaf(pki)
        roots = [parse_certificate(cert_der(cert))]
        return pki.audit([cert], hostname="self.example.test", roots=roots)
    C["trust-leaf-is-root"] = _leaf_is_root
    C["trust-anchor-not-self-signed"] = lambda: pki.audit(
        [pki.default_leaf], roots=[parse_certificate(cert_der(pki.int_cert))])

    def _anchor_expired():
        er_key = ec_key("P384")
        er_name = make_name("Expired Root")
        er = build_cert(er_name, er_name, er_key, er_key.public_key(), not_before=utc(2015, 1, 1),
                        not_after=utc(2025, 1, 1),
                        exts=[(x509.BasicConstraints(ca=True, path_length=None), True),
                              (ku(digital=False, cert_sign=True, crl_sign=True), True)])
        ei_key = ec_key("P256")
        ei_name = make_name("Expired Root Int")
        ei = build_cert(ei_name, er_name, er_key, ei_key.public_key(), not_before=utc(2025, 1, 1),
                        not_after=utc(2031, 1, 1), exts=ca_exts(ei_key.public_key(), er_key.public_key()))
        leaf = pki.issue_leaf(issuer_key=ei_key, issuer_name=ei_name, issuer_pub=ei_key.public_key())
        return pki.audit([leaf, ei], roots=[parse_certificate(cert_der(er))])
    C["trust-anchor-expired"] = _anchor_expired

    def _nc_case(nc, host):
        con = pki.issue_ca("Constrained CA", nc=nc)
        leaf = pki.issue_leaf(cn=host, issuer_key=con["key"], issuer_name=make_name("Constrained CA"),
                              issuer_pub=con["key"].public_key(), ext_kwargs={"san": [host]})
        return pki.audit([leaf, con], hostname=host)
    C["trust-name-constraints-permitted"] = lambda: _nc_case(
        x509.NameConstraints(permitted_subtrees=[x509.DNSName(".example.test")],
                             excluded_subtrees=None), "shop.other.test")
    C["trust-name-constraints-excluded"] = lambda: _nc_case(
        x509.NameConstraints(permitted_subtrees=None,
                             excluded_subtrees=[x509.DNSName("blocked.example.test")]),
        "blocked.example.test")

    # ------------------------------------------------------------ 호스트 (14)
    C["host-not-checked"] = lambda: pki.audit([pki.default_leaf, pki.default_int], hostname=None)
    C["host-san-missing"] = lambda: _ext(pki, san=None)
    C["host-cn-fallback"] = lambda: _ext(pki, san=None)
    C["host-mismatch"] = lambda: _leaf(pki, cn="other.example.test",
                                       ext_kwargs={"san": ["other.example.test"]})
    C["host-wildcard-match"] = lambda: _leaf(
        pki, cn="*.example.test", hostname="a.example.test",
        ext_kwargs={"san": ["*.example.test"]})
    C["host-wildcard-partial"] = lambda: _leaf(
        pki, cn="f*.example.test", hostname="foo.example.test",
        ext_kwargs={"raw_dns": ["f*.example.test"]})
    C["host-wildcard-multi"] = lambda: _leaf(
        pki, cn="*.*.example.test", hostname="a.b.example.test",
        ext_kwargs={"raw_dns": ["*.*.example.test"]})
    C["host-wildcard-broad"] = lambda: _leaf(
        pki, cn="*.com", hostname="example.com", ext_kwargs={"raw_dns": ["*.com"]})
    C["host-dnsname-invalid"] = lambda: _leaf(
        pki, cn="bad name.test", hostname="bad name.test",
        ext_kwargs={"raw_dns": ["bad name.test"]})
    C["host-dnsname-non-ascii"] = lambda: _leaf(
        pki, cn="xn--mnchen-3ya.example.test", hostname="xn--mnchen-3ya.example.test",
        ext_kwargs={"raw_dns": ["münchen.example.test"]})
    C["host-san-duplicate"] = lambda: _leaf(
        pki, ext_kwargs={"raw_dns": ["shop.example.test", "shop.example.test"]})
    C["host-san-count-over-100"] = lambda: _leaf(
        pki, cn="h0.example.test", ext_kwargs={"san": [f"h{i}.example.test" for i in range(101)]})
    C["host-san-ip-present"] = lambda: _leaf(pki, ext_kwargs={"ips": ["192.0.2.1"]})
    C["host-cn-not-in-san"] = lambda: _leaf(pki, cn="legacy.example.test",
                                            ext_kwargs={"san": ["shop.example.test"]})

    # ------------------------------------------------------------ 키·서명 (15)
    C["key-rsa-too-small"] = lambda: _leaf(pki, pub=fake_rsa_pub(1024))
    C["key-rsa-2048"] = lambda: _leaf(pki, pub=fake_rsa_pub(2048))
    C["key-rsa-over-4096"] = lambda: _leaf(pki, pub=fake_rsa_pub(8192))
    C["key-rsa-small-exponent"] = lambda: _leaf(pki, pub=fake_rsa_pub(2048, 3))
    C["key-ec-weak-curve"] = lambda: _leaf(pki, key=ec_key("P224"))

    def _spki_point():
        k = ec_key("P256")
        return k.public_key().public_bytes(serialization.Encoding.DER,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    C["key-ec-off-curve"] = lambda: _single_raw(
        raw_cert(spki_der=_spki_point()[:-1] + bytes([_spki_point()[-1] ^ 1])), pki)

    def _unknown_curve():
        point = ec_key("P256").public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        spki = D.tlv_bytes(0x30, D.tlv_bytes(
            0x30, D.tlv_bytes(0x06, D.encode_oid("1.2.840.10045.2.1"))
            + D.tlv_bytes(0x06, D.encode_oid("1.2.3.4.5"))) + D.tlv_bytes(0x03, b"\x00" + point))
        return _single_raw(raw_cert(spki_der=spki), pki)
    C["key-ec-unknown-curve"] = _unknown_curve

    def _dsa():
        p = (1 << 1023) | 1
        q = (1 << 159) | 1
        params = D.tlv_bytes(0x30, D.tlv_bytes(0x02, p.to_bytes(128, "big"))
                             + D.tlv_bytes(0x02, q.to_bytes(20, "big"))
                             + D.tlv_bytes(0x02, b"\x02"))
        alg = D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.2.840.10040.4.1")) + params)
        y = D.tlv_bytes(0x02, b"\x03")
        spki = D.tlv_bytes(0x30, alg + D.tlv_bytes(0x03, b"\x00" + y))
        return _single_raw(raw_cert(spki_der=spki), pki)
    C["key-dsa"] = _dsa

    def _ed25519():
        pub = ed25519.Ed25519PrivateKey.generate().public_key()
        spki = pub.public_bytes(serialization.Encoding.DER,
                                serialization.PublicFormat.SubjectPublicKeyInfo)
        return _single_raw(raw_cert(spki_der=spki), pki)
    C["key-ed25519"] = _ed25519

    def _unknown_alg():
        alg = D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("1.2.3.4.5")))
        spki = D.tlv_bytes(0x30, alg + D.tlv_bytes(0x03, b"\x00\x04\x01"))
        return _single_raw(raw_cert(spki_der=spki), pki)
    C["key-unknown-alg"] = _unknown_alg
    C["key-sig-md5"] = lambda: _single_raw(raw_cert(sig_oid="1.2.840.113549.1.1.4"), pki)
    C["key-sig-sha1"] = lambda: _single_raw(raw_cert(sig_oid="1.2.840.113549.1.1.5"), pki)

    def _sha1_ca_extra():
        ca = raw_cert(sig_oid="1.2.840.113549.1.1.5", issuer_cn="Old CA", subject_cn="Old CA",
                      extensions=[der_ext("2.5.29.19", D.tlv_bytes(
                          0x30, D.tlv_bytes(0x01, b"\xff")), critical=True)])
        return pki.audit([pki.default_leaf, pki.default_int, ca])
    C["key-sig-sha1-ca"] = _sha1_ca_extra
    C["key-sig-sha224"] = lambda: _single_raw(raw_cert(sig_oid="1.2.840.113549.1.1.14"), pki)
    C["key-sig-uncheckable-alg"] = lambda: _single_raw(
        raw_cert(sig_oid="1.3.101.112", sig_alg_params=b""), pki)

    # ------------------------------------------------------------ 확장 (20)
    C["ext-basic-constraints-missing"] = lambda: _ext(pki, bc=None)
    C["ext-leaf-is-ca"] = lambda: _single_raw(
        raw_cert(extensions=[der_ext("2.5.29.19", D.tlv_bytes(
            0x30, D.tlv_bytes(0x01, b"\xff")), critical=True)]), pki)
    C["ext-leaf-pathlen"] = lambda: _single_raw(
        raw_cert(extensions=[der_ext("2.5.29.19", D.tlv_bytes(0x30, D.tlv_bytes(0x02, b"\x01")),
                                     critical=True)]), pki)
    C["ext-keyusage-missing"] = lambda: _ext(pki, ku_ext=None)
    C["ext-leaf-no-digsig"] = lambda: _ext(pki, ku_ext=ku(digital=False, encipher=True))
    C["ext-leaf-certsign"] = lambda: _ext(pki, ku_ext=ku(digital=True, cert_sign=True))
    C["ext-eku-missing"] = lambda: _ext(pki, eku=None)
    C["ext-eku-no-serverauth"] = lambda: _ext(pki, eku=[CLIENT_AUTH])
    C["ext-eku-any"] = lambda: _ext(pki, eku=[SERVER_AUTH, ANY_EKU])
    C["ext-aki-missing"] = lambda: _ext(pki, aki=None)
    C["ext-ski-missing"] = lambda: _ext(pki, ski=False)
    C["ext-aia-no-ca-issuers"] = lambda: _ext(pki, ca_issuers=None)
    C["ext-aia-http"] = lambda: _ext(pki, ocsp="http://ocsp.example.test")
    C["ext-no-revocation-info"] = lambda: _ext(pki, ocsp=None, ca_issuers=None, crl=None)

    def _nc_extra():
        nc = x509.NameConstraints(permitted_subtrees=[x509.DNSName(".example.test")],
                                  excluded_subtrees=None)
        con = pki.issue_ca("Constrained Extra", nc=nc)
        return pki.audit([pki.default_leaf, pki.default_int, con])
    C["ext-name-constraints"] = _nc_extra
    C["ext-unknown-critical"] = lambda: _ext(
        pki, extra=[_unrecognized("1.3.6.1.4.1.99999.1", b"\x05\x00", critical=True)])
    C["ext-ct-sct-missing"] = lambda: _ext(pki, sct=None)
    C["ext-ct-sct-one"] = lambda: _ext(pki, sct=1)
    C["ext-netscape-cert-type"] = lambda: _ext(
        pki, extra=[_unrecognized(NETSCAPE_OID.dotted_string, D.tlv_bytes(0x03, b"\x07\x80"))])
    C["ext-ct-poison"] = lambda: _ext(pki, extra=[_unrecognized(POISON_OID.dotted_string, b"\x05\x00")])

    # ------------------------------------------------------------ 정책 (6)
    C["policy-dv-cert"] = lambda: _leaf(pki, o=None)
    C["policy-ev-policy"] = lambda: _ext(pki, policies=[EV])
    C["policy-unknown-policy-oid"] = lambda: _ext(pki, policies=[ObjectIdentifier("1.2.3.4.5")])

    def _san_critical():
        san_der = D.tlv_bytes(0x30, D.tlv_bytes(0x82, b"shop.example.test"))
        return _ext(pki, san=None, extra=[_unrecognized("2.5.29.17", san_der, critical=True)])
    C["policy-san-critical"] = _san_critical
    C["policy-must-staple"] = lambda: _ext(pki, tls_feature=[x509.TLSFeatureType.status_request])
    C["policy-no-policies"] = lambda: _ext(pki, policies=None)

    return C


@pytest.fixture(scope="module")
def cases(pki):
    return build_cases(pki)


def test_every_rule_has_a_battery_case(cases):
    assert set(cases) == set(R.BY_ID), (
        f"케이스 없음: {sorted(set(R.BY_ID) - set(cases))} / "
        f"모르는 규칙: {sorted(set(cases) - set(R.BY_ID))}")


def test_clean_bundle_has_no_findings(pki):
    a = pki.audit(pki.leaf_pem + pki.int_pem)
    assert a.findings == [] and a.score == 100 and a.verdict == "pass"


@pytest.mark.parametrize("rule_id", list(R.BY_ID))
def test_rule_fires(cases, rule_id):
    audit = cases[rule_id]()
    codes = audit.codes()
    assert rule_id in codes, f"{rule_id} 가 걸리지 않았습니다 — 실제: {codes}"
    assert audit.score <= 100
    # 그 규칙의 심각도가 실제로 반영된다
    expected = audit.counts()[R.BY_ID[rule_id].severity]
    assert expected >= 1
