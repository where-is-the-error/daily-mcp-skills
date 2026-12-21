"""테스트 공용 — 사설 PKI(루트→중간→리프)와 원시 DER 인증서 조립기.

표준 인증서는 `cryptography` 로 만들고(테스트 전용 의존성), 버전·serial·서명 불일치·
중복 확장처럼 라이브러리가 거부하는 모양은 DER 를 직접 조립한다.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, ObjectIdentifier

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cert_guard import der as D  # noqa: E402
from cert_guard import audit as audit_mod  # noqa: E402
from cert_guard.chain import load_roots  # noqa: E402
from cert_guard.pem import encode_pem  # noqa: E402

AT = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)
HOST = "shop.example.test"
SERVER_AUTH = ExtendedKeyUsageOID.SERVER_AUTH
CLIENT_AUTH = ExtendedKeyUsageOID.CLIENT_AUTH
ANY_EKU = ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE
SCT_OID = ObjectIdentifier("1.3.6.1.4.1.11129.2.4.2")
POISON_OID = ObjectIdentifier("1.3.6.1.4.1.11129.2.4.3")
NETSCAPE_OID = ObjectIdentifier("2.16.840.1.113730.1.1")
DV = ObjectIdentifier("2.23.140.1.2.1")
EV = ObjectIdentifier("2.23.140.1.1")


def utc(y, m, d, hh=0, mm=0, ss=0) -> datetime:
    return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc)


def make_name(cn: str, o: str | None = "Test Org", c: str = "US") -> x509.Name:
    attrs = [x509.NameAttribute(NameOID.COUNTRY_NAME, c)]
    if o:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, o))
    attrs.append(x509.NameAttribute(NameOID.COMMON_NAME, cn))
    return x509.Name(attrs)


def ec_key(curve: str = "P256"):
    table = {"P256": ec.SECP256R1(), "P384": ec.SECP384R1(), "P521": ec.SECP521R1(),
             "P224": ec.SECP224R1(), "P192": ec.SECP192R1(), "K256": ec.SECP256K1()}
    return ec.generate_private_key(table[curve])


def fake_rsa_pub(bits: int = 2048, e: int = 65537):
    n = (1 << (bits - 1)) | (1 << (bits - 2)) | 1
    return rsa.RSAPublicNumbers(e, n).public_key()


def ku(digital=True, encipher=False, cert_sign=False, crl_sign=False):
    return x509.KeyUsage(digital_signature=digital, content_commitment=False,
                         key_encipherment=encipher, data_encipherment=False, key_agreement=False,
                         key_cert_sign=cert_sign, crl_sign=crl_sign, encipher_only=False,
                         decipher_only=False)


def sct_extension(count: int = 2) -> x509.UnrecognizedExtension:
    entries = b""
    for i in range(count):
        sct = b"\x00" + bytes([0x40 + i]) * 32 + (1735689600000 + i).to_bytes(8, "big") \
            + b"\x00\x00" + b"\x04\x03" + b"\x00\x00"
        entries += len(sct).to_bytes(2, "big") + sct
    payload = len(entries).to_bytes(2, "big") + entries
    return x509.UnrecognizedExtension(SCT_OID, D.tlv_bytes(0x04, payload))


def raw_san(dns: list[str], ips: list[str] = ()) -> x509.UnrecognizedExtension:
    """cryptography 가 거부하는 이상한 dNSName 도 넣을 수 있게 SAN DER 를 직접 조립한다."""
    import ipaddress
    body = b""
    for name in dns:
        value = name.encode("utf-8", "surrogateescape") if not name.isascii() else name.encode("ascii")
        body += D.tlv_bytes(0x82, value)
    for ip in ips:
        body += D.tlv_bytes(0x87, ipaddress.ip_address(ip).packed)
    return x509.UnrecognizedExtension(ObjectIdentifier("2.5.29.17"), D.tlv_bytes(0x30, body))


def leaf_exts(leaf_pub, issuer_pub, *, san=("shop.example.test",), ips=(), raw_dns=None,
              bc=x509.BasicConstraints(ca=False, path_length=None), ku_ext="default",
              eku=(SERVER_AUTH,), ski=True, aki="issuer", ocsp="https://ocsp.example.test",
              ca_issuers="https://ca.example.test/int.pem", crl="https://crl.example.test/int.crl",
              sct=2, policies=(DV,), tls_feature=None, extra=()) -> list[tuple]:
    exts: list[tuple] = []
    if bc is not None:
        exts.append((bc, True))
    if ku_ext == "default":
        exts.append((ku(digital=True), True))
    elif ku_ext is not None:
        exts.append((ku_ext, True))
    if eku is not None:
        exts.append((x509.ExtendedKeyUsage(list(eku)), False))
    if raw_dns is not None:
        exts.append((raw_san(list(raw_dns), list(ips)), False))
    elif san is not None or ips:
        names = [x509.DNSName(n) for n in (san or ())] + [x509.IPAddress(__import__("ipaddress").ip_address(i)) for i in ips]
        exts.append((x509.SubjectAlternativeName(names), False))
    if ski:
        exts.append((x509.SubjectKeyIdentifier.from_public_key(leaf_pub), False))
    if aki == "issuer":
        exts.append((x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_pub), False))
    elif aki is not None:
        exts.append((x509.AuthorityKeyIdentifier(key_identifier=aki, authority_cert_issuer=None,
                                                 authority_cert_serial_number=None), False))
    if ocsp is not None or ca_issuers is not None:
        descs = []
        if ocsp is not None:
            descs.append(x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.OCSP,
                                                x509.UniformResourceIdentifier(ocsp)))
        if ca_issuers is not None:
            descs.append(x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                                                x509.UniformResourceIdentifier(ca_issuers)))
        exts.append((x509.AuthorityInformationAccess(descs), False))
    if crl is not None:
        exts.append((x509.CRLDistributionPoints([
            x509.DistributionPoint(full_name=[x509.UniformResourceIdentifier(crl)],
                                   relative_name=None, reasons=None, crl_issuer=None)]), False))
    if policies is not None:
        exts.append((x509.CertificatePolicies([x509.PolicyInformation(ObjectIdentifier(p) if isinstance(p, str) else p, None) for p in policies]), False))
    if tls_feature is not None:
        exts.append((x509.TLSFeature(tls_feature), False))
    if sct:
        exts.append((sct_extension(sct), False))
    exts.extend(extra)
    return exts


def ca_exts(ca_pub, issuer_pub=None, *, ca=True, path_len=None, ku_ext="ca", eku=None,
            nc=None, bc=True, ski=True, aki=True, aia=True, extra=()) -> list[tuple]:
    exts: list[tuple] = []
    if bc:
        exts.append((x509.BasicConstraints(ca=ca, path_length=path_len), True))
    if ku_ext == "ca":
        exts.append((ku(digital=False, cert_sign=True, crl_sign=True), True))
    elif ku_ext is not None:
        exts.append((ku_ext, True))
    if eku is not None:
        exts.append((x509.ExtendedKeyUsage(list(eku)), False))
    if nc is not None:
        exts.append((nc, True))
    if ski:
        exts.append((x509.SubjectKeyIdentifier.from_public_key(ca_pub), False))
    if aki and issuer_pub is not None:
        exts.append((x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_pub), False))
    if aia and issuer_pub is not None:
        exts.append((x509.AuthorityInformationAccess([
            x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.OCSP,
                                   x509.UniformResourceIdentifier("https://ocsp.example.test")),
            x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                                   x509.UniformResourceIdentifier("https://ca.example.test/root.pem"))]), False))
    exts.extend(extra)
    return exts


def build_cert(subject: x509.Name, issuer_name: x509.Name, issuer_key, pub, *, not_before=utc(2026, 12, 1),
               not_after=utc(2027, 3, 1, 23, 59, 59), serial: int | None = None,
               exts: list[tuple] | None = None, hash_alg=hashes.SHA256(),
               raw_tbs_hook=None) -> x509.Certificate:
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer_name)
               .public_key(pub).serial_number(serial if serial is not None else x509.random_serial_number())
               .not_valid_before(not_before).not_valid_after(not_after))
    for ext, critical in (exts or []):
        builder = builder.add_extension(ext, critical=critical)
    return builder.sign(issuer_key, hash_alg)


def cert_pem(cert: x509.Certificate) -> str:
    return encode_pem(cert.public_bytes(serialization.Encoding.DER))


def cert_der(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.DER)


# ------------------------------------------------------------------ 원시 DER
def der_name(cn: str) -> bytes:
    atv = D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid("2.5.4.3")) + D.tlv_bytes(0x0C, cn.encode("utf-8")))
    return D.tlv_bytes(0x30, D.tlv_bytes(0x31, atv))


def der_alg(oid: str, params: bytes = b"\x05\x00") -> bytes:
    return D.tlv_bytes(0x30, D.tlv_bytes(0x06, D.encode_oid(oid)) + params)


def der_time(moment: datetime, generalized: bool = False) -> bytes:
    if generalized or moment.year >= 2050:
        text = moment.strftime("%Y%m%d%H%M%SZ")
        return D.tlv_bytes(0x18, text.encode("ascii"))
    text = moment.strftime("%y%m%d%H%M%SZ")
    return D.tlv_bytes(0x17, text.encode("ascii"))


def der_ext(oid: str, value: bytes, critical: bool = False) -> bytes:
    body = D.tlv_bytes(0x06, D.encode_oid(oid))
    if critical:
        body += D.tlv_bytes(0x01, b"\xff")
    body += D.tlv_bytes(0x04, value)
    return D.tlv_bytes(0x30, body)


DEFAULT_SHA256_RSA = "1.2.840.113549.1.1.11"
DEFAULT_ECDSA_SHA256 = "1.2.840.10045.4.3.2"


def raw_cert(*, version: int = 3, serial: bytes = b"\x01\x02\x03", sig_oid: str = DEFAULT_ECDSA_SHA256,
             tbs_sig_oid: str | None = None, issuer_cn: str = "Raw Issuer", subject_cn: str = "Raw Subject",
             not_before: datetime = utc(2026, 12, 1), not_after: datetime = utc(2027, 3, 1, 23, 59, 59),
             spki_der: bytes | None = None, extensions: list[bytes] | None = None,
             unique_id: bool = False, signer=None, sig_bytes: bytes | None = None,
             not_before_generalized: bool = False, sig_alg_params: bytes = b"\x05\x00") -> bytes:
    """TBS 를 손으로 조립한 인증서. signer 가 있으면 그 키로 실제 서명한다."""
    if spki_der is None:
        spki_der = _DEFAULT_SPKI
    tbs_sig_oid = tbs_sig_oid or sig_oid
    alg_params = b"\x05\x00" if tbs_sig_oid == DEFAULT_SHA256_RSA else b""
    tbs = b""
    if version != 1:
        tbs += D.tlv_bytes(0xA0, D.tlv_bytes(0x02, bytes([version - 1])))
    tbs += D.tlv_bytes(0x02, serial)
    tbs += der_alg(tbs_sig_oid, alg_params)
    tbs += der_name(issuer_cn)
    tbs += D.tlv_bytes(0x30, der_time(not_before, not_before_generalized) + der_time(not_after))
    tbs += der_name(subject_cn)
    tbs += spki_der
    if unique_id:
        tbs += D.tlv_bytes(0x81, b"\x00\xaa")
    if extensions is not None:
        tbs += D.tlv_bytes(0xA3, D.tlv_bytes(0x30, b"".join(extensions)))
    tbs_der = D.tlv_bytes(0x30, tbs)
    if sig_bytes is None:
        if signer is None:
            sig_bytes = b"\x11" * 32
        elif isinstance(signer, ec.EllipticCurvePrivateKey):
            sig_bytes = signer.sign(tbs_der, ec.ECDSA(hashes.SHA256()))
        else:
            sig_bytes = signer.sign(tbs_der, __import__("cryptography.hazmat.primitives.asymmetric.padding", fromlist=["x"]).PKCS1v15(), hashes.SHA256())
    outer = tbs_der + der_alg(sig_oid, sig_alg_params) + D.tlv_bytes(0x03, b"\x00" + sig_bytes)
    return D.tlv_bytes(0x30, outer)


_DEFAULT_SPKI = ec_key("P256").public_key().public_bytes(
    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


@dataclass
class Pki:
    root_key: object
    root_name: x509.Name
    root_cert: x509.Certificate
    root_pem: str
    int_key: object
    int_name: x509.Name
    int_cert: x509.Certificate
    int_pem: str
    roots: list = field(default_factory=list)
    leaf_key: object = None
    leaf_cert: x509.Certificate = None
    leaf_pem: str = ""
    counter: int = 0

    def next_serial(self) -> int:
        self.counter += 1
        return 0x3000_0000_0000_0000 + self.counter

    def issue_leaf(self, *, cn: str = "shop.example.test", o: str | None = "Test Org",
                   issuer_key=None, issuer_name=None, issuer_pub=None, subject: x509.Name | None = None,
                   key=None, pub=None, not_before=utc(2026, 12, 1), not_after=utc(2027, 3, 1, 23, 59, 59),
                   exts=None, hash_alg=hashes.SHA256(), ext_kwargs: dict | None = None,
                   serial: int | None = None) -> dict:
        issuer_key = issuer_key or self.int_key
        issuer_name = issuer_name or self.int_name
        issuer_pub = issuer_pub or issuer_key.public_key()
        key = key or ec_key("P256")
        pub = pub or key.public_key()
        if exts is None:
            exts = leaf_exts(pub, issuer_pub, **(ext_kwargs or {}))
        cert = build_cert(subject or make_name(cn, o), issuer_name, issuer_key, pub,
                          not_before=not_before, not_after=not_after,
                          serial=serial if serial is not None else self.next_serial(),
                          exts=exts, hash_alg=hash_alg)
        der = cert_der(cert)
        return {"cert": cert, "key": key, "der": der, "pem": encode_pem(der)}

    def issue_ca(self, cn: str = "Test Intermediate 2", *, issuer_key=None, issuer_name=None,
                 issuer_pub=None, key=None, ca=True, path_len=None, ku_ext="ca", eku=None, nc=None,
                 bc=True, ski=True, aki=True, aia=True, not_before=utc(2026, 6, 1),
                 not_after=utc(2031, 6, 1), extra=(), hash_alg=hashes.SHA256(), serial=None) -> dict:
        issuer_key = issuer_key or self.root_key
        issuer_name = issuer_name or self.root_name
        issuer_pub = issuer_pub or issuer_key.public_key()
        key = key or ec_key("P256")
        exts = ca_exts(key.public_key(), issuer_pub, ca=ca, path_len=path_len, ku_ext=ku_ext,
                       eku=eku, nc=nc, bc=bc, ski=ski, aki=aki, aia=aia, extra=list(extra))
        cert = build_cert(make_name(cn), issuer_name, issuer_key, key.public_key(),
                          not_before=not_before, not_after=not_after,
                          serial=serial if serial is not None else self.next_serial(),
                          exts=exts, hash_alg=hash_alg)
        der = cert_der(cert)
        return {"cert": cert, "key": key, "der": der, "pem": encode_pem(der)}

    def audit(self, certs, *, hostname: str | None = HOST, at: datetime | str = AT,
              roots="default", **kwargs):
        if isinstance(certs, str):
            text = certs
        else:
            items = list(certs)
            parts = []
            for x in items:
                if isinstance(x, dict):
                    parts.append(x["pem"])
                elif isinstance(x, x509.Certificate):
                    parts.append(cert_pem(x))
                elif isinstance(x, (bytes, bytearray)):
                    parts.append(encode_pem(bytes(x)))
                else:
                    parts.append(x)
            text = "".join(parts)
        if roots == "default":
            roots_list, label = self.roots, "test-root.pem"
        elif roots is None:
            roots_list, label = None, None
        elif roots == "empty":
            roots_list, label = [], "empty"
        else:
            roots_list, label = roots, "custom.pem"
        return audit_mod.audit_text(text, name="test.pem", hostname=hostname, at_time=at,
                                    roots=roots_list, roots_label=label, **kwargs)


@pytest.fixture(scope="session")
def pki() -> Pki:
    root_key = ec_key("P384")
    root_name = make_name("Test Root CA")
    root_cert = build_cert(root_name, root_name, root_key, root_key.public_key(),
                           not_before=utc(2026, 1, 1), not_after=utc(2046, 1, 1),
                           serial=0x1001, exts=[
                               (x509.BasicConstraints(ca=True, path_length=None), True),
                               (ku(digital=False, cert_sign=True, crl_sign=True), True),
                               (x509.SubjectKeyIdentifier.from_public_key(root_key.public_key()), False),
                           ])
    int_key = ec_key("P256")
    int_name = make_name("Test Intermediate CA")
    int_cert = build_cert(int_name, root_name, root_key, int_key.public_key(),
                          not_before=utc(2026, 6, 1), not_after=utc(2031, 6, 1),
                          serial=0x1002, exts=ca_exts(int_key.public_key(), root_key.public_key(),
                                                      ca=True, path_len=0))
    root_pem = cert_pem(root_cert)
    p = Pki(root_key=root_key, root_name=root_name, root_cert=root_cert, root_pem=root_pem,
            int_key=int_key, int_name=int_name, int_cert=int_cert, int_pem=cert_pem(int_cert))
    p.roots = load_roots(root_pem)
    leaf = p.issue_leaf(cn="shop.example.test", o="Test Org")
    p.leaf_key, p.leaf_cert, p.leaf_pem = leaf["key"], leaf["cert"], leaf["pem"]
    p.default_leaf = leaf  # type: ignore[attr-defined]
    p.default_int = {"pem": p.int_pem, "der": cert_der(int_cert), "cert": int_cert, "key": int_key}  # type: ignore[attr-defined]
    p.default_root = {"pem": root_pem, "der": cert_der(root_cert), "cert": root_cert, "key": root_key}  # type: ignore[attr-defined]
    return p


@pytest.fixture(scope="session")
def clean_bundle(pki) -> str:
    return pki.leaf_pem + pki.int_pem
