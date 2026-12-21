#!/usr/bin/env python3
"""예제 인증서·번들 생성기 — examples/ 안의 파일은 이 스크립트로 만든다.

    python3 tools/make_examples.py

테스트용 사설 PKI(루트 → 중간 → 리프)를 `cryptography` 로 만들고, 일부러 어긋난
케이스(만료·호스트 불일치·자체 서명·중간 누락·와일드카드·RSA 2048)를 함께 쓴다.
날짜는 고정(2026-12)이라 `--at 2026-12-21T00:00:00Z` 로 재면 언제 돌려도 같은 답이 나온다.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, ObjectIdentifier

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cert_guard import der as D  # noqa: E402
from cert_guard.pem import encode_pem  # noqa: E402

EX = ROOT / "examples"
UTC = timezone.utc

SCT_OID = ObjectIdentifier("1.3.6.1.4.1.11129.2.4.2")
DV_POLICY = ObjectIdentifier("2.23.140.1.2.1")


def dt(y, m, d, hh=0, mm=0, ss=0) -> datetime:
    return datetime(y, m, d, hh, mm, ss, tzinfo=UTC)


def name(cn: str, o: str | None = "Cert Guard Test", c: str = "KR") -> x509.Name:
    attrs = [x509.NameAttribute(NameOID.COUNTRY_NAME, c)]
    if o:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, o))
    attrs.append(x509.NameAttribute(NameOID.COMMON_NAME, cn))
    return x509.Name(attrs)


def sct_extension(count: int = 2) -> x509.UnrecognizedExtension:
    entries = b""
    for i in range(count):
        sct = b"\x00" + bytes([0x30 + i]) * 32 + (1735689600000 + i).to_bytes(8, "big") \
            + b"\x00\x00" + b"\x04\x03" + b"\x00\x00"
        entries += len(sct).to_bytes(2, "big") + sct
    payload = len(entries).to_bytes(2, "big") + entries
    return x509.UnrecognizedExtension(SCT_OID, D.tlv_bytes(0x04, payload))


def key_id(pub) -> bytes:
    return x509.SubjectKeyIdentifier.from_public_key(pub).digest


def build_signed(subject: x509.Name, issuer_name: x509.Name, issuer_key, pub, serial: int,
                 not_before: datetime, not_after: datetime, extensions: list[tuple], *,
                 sig_hash=hashes.SHA256()) -> x509.Certificate:
    builder = (x509.CertificateBuilder()
               .subject_name(subject).issuer_name(issuer_name).public_key(pub)
               .serial_number(serial).not_valid_before(not_before).not_valid_after(not_after))
    for ext, critical in extensions:
        builder = builder.add_extension(ext, critical=critical)
    return builder.sign(issuer_key, sig_hash)


def leaf_extensions(san: list[str], leaf_pub, issuer_pub, *,
                    ocsp: str = "https://ocsp.example.test", ca_issuers: str = "https://ca.example.test/int.pem",
                    crl: str = "https://crl.example.test/int.crl", sct: int = 2,
                    policies: bool = True) -> list[tuple]:
    exts: list[tuple] = [
        (x509.BasicConstraints(ca=False, path_length=None), True),
        (x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                       data_encipherment=False, key_agreement=False, key_cert_sign=False,
                       crl_sign=False, encipher_only=False, decipher_only=False), True),
        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False),
        (x509.SubjectAlternativeName([x509.DNSName(n) for n in san]), False),
        (x509.SubjectKeyIdentifier.from_public_key(leaf_pub), False),
        (x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_pub), False),
        (x509.AuthorityInformationAccess([
            x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.OCSP,
                                   x509.UniformResourceIdentifier(ocsp)),
            x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                                   x509.UniformResourceIdentifier(ca_issuers)),
        ]), False),
        (x509.CRLDistributionPoints([
            x509.DistributionPoint(full_name=[x509.UniformResourceIdentifier(crl)],
                                   relative_name=None, reasons=None, crl_issuer=None)
        ]), False),
    ]
    if policies:
        exts.append((x509.CertificatePolicies([x509.PolicyInformation(DV_POLICY, None)]), False))
    if sct:
        exts.append((sct_extension(sct), False))
    return exts


def main() -> int:
    for sub in ("before", "after", "cases", "pki"):
        (EX / sub).mkdir(parents=True, exist_ok=True)

    # ---- 루트 ------------------------------------------------------------
    root_key = ec.generate_private_key(ec.SECP384R1())
    root_serial = 0x1000_0000_0000_0001
    root_exts = [
        (x509.BasicConstraints(ca=True, path_length=None), True),
        (x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                       data_encipherment=False, key_agreement=False, key_cert_sign=True,
                       crl_sign=True, encipher_only=False, decipher_only=False), True),
        (x509.SubjectKeyIdentifier.from_public_key(root_key.public_key()), False),
    ]
    root_cert = build_signed(name("Cert Guard Test Root CA"), name("Cert Guard Test Root CA"),
                             root_key, root_key.public_key(), root_serial,
                             dt(2026, 1, 1), dt(2046, 1, 1), root_exts)
    root_pem = encode_pem(root_cert.public_bytes(serialization.Encoding.DER))

    # ---- 중간 CA ---------------------------------------------------------
    int_key = ec.generate_private_key(ec.SECP256R1())
    int_exts = [
        (x509.BasicConstraints(ca=True, path_length=0), True),
        (x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                       data_encipherment=False, key_agreement=False, key_cert_sign=True,
                       crl_sign=True, encipher_only=False, decipher_only=False), True),
        (x509.SubjectKeyIdentifier.from_public_key(int_key.public_key()), False),
        (x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), False),
        (x509.AuthorityInformationAccess([
            x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.OCSP,
                                   x509.UniformResourceIdentifier("https://ocsp.example.test")),
            x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                                   x509.UniformResourceIdentifier("https://ca.example.test/root.pem")),
        ]), False),
        (x509.CRLDistributionPoints([
            x509.DistributionPoint(full_name=[x509.UniformResourceIdentifier("https://crl.example.test/root.crl")],
                                   relative_name=None, reasons=None, crl_issuer=None)
        ]), False),
    ]
    int_cert = build_signed(name("Cert Guard Test Intermediate CA"), name("Cert Guard Test Root CA"),
                            root_key, int_key.public_key(), 0x1000_0000_0000_0002,
                            dt(2026, 6, 1), dt(2031, 6, 1), int_exts)
    int_pem = encode_pem(int_cert.public_bytes(serialization.Encoding.DER))

    # ---- 리프 ------------------------------------------------------------
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    int_name = name("Cert Guard Test Intermediate CA")
    int_pub = int_key.public_key()
    san = ["shop.example.test", "www.shop.example.test"]
    leaf_cert = build_signed(name("shop.example.test"), int_name, int_key, leaf_key.public_key(),
                             0x1000_0000_0000_0003, dt(2026, 12, 1), dt(2027, 3, 1, 23, 59, 59),
                             leaf_extensions(san, leaf_key.public_key(), int_pub))
    leaf_pem = encode_pem(leaf_cert.public_bytes(serialization.Encoding.DER))
    leaf_key_pem = leaf_key.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()).decode("ascii")

    # before: 순서 어긋남(중간 먼저) · 루트 포함 · 중복 · 개인키 · 뒤 글자
    bad = (int_pem + leaf_pem + root_pem + int_pem + leaf_key_pem
           + "\n# 2027-03-01 까지 유효합니다. 이 파일의 개인키는 절대 공개하지 마세요.\n")
    (EX / "before" / "bundle-bad.pem").write_text(bad, encoding="utf-8")
    (EX / "after" / "bundle-good.pem").write_text(leaf_pem + int_pem, encoding="utf-8")
    (EX / "pki" / "test-root.pem").write_text(root_pem, encoding="utf-8")

    # ---- 케이스 ----------------------------------------------------------
    # 1) 만료된 리프
    expired = build_signed(name("expired.example.test"), int_name, int_key, leaf_key.public_key(),
                           0x2000_0000_0000_0001, dt(2025, 1, 1), dt(2025, 12, 31, 23, 59, 59),
                           leaf_extensions(["expired.example.test"], leaf_key.public_key(), int_pub))
    (EX / "cases" / "expired.pem").write_text(
        encode_pem(expired.public_bytes(serialization.Encoding.DER)) + int_pem, encoding="utf-8")

    # 2) 호스트 불일치
    wrong_key = ec.generate_private_key(ec.SECP256R1())
    wrong = build_signed(name("other.example.test"), int_name, int_key,
                         wrong_key.public_key(), 0x2000_0000_0000_0002,
                         dt(2026, 12, 1), dt(2027, 3, 1, 23, 59, 59),
                         leaf_extensions(["other.example.test"], wrong_key.public_key(), int_pub))
    (EX / "cases" / "wrong-host.pem").write_text(
        encode_pem(wrong.public_bytes(serialization.Encoding.DER)) + int_pem, encoding="utf-8")

    # 3) 자체 서명 리프
    self_key = ec.generate_private_key(ec.SECP256R1())
    self_exts = leaf_extensions(["self-signed.example.test"], self_key.public_key(),
                                self_key.public_key(), sct=0)
    self_cert = build_signed(name("self-signed.example.test"), name("self-signed.example.test"),
                             self_key, self_key.public_key(), 0x2000_0000_0000_0003,
                             dt(2026, 12, 1), dt(2027, 3, 1, 23, 59, 59), self_exts)
    (EX / "cases" / "self-signed.pem").write_text(
        encode_pem(self_cert.public_bytes(serialization.Encoding.DER)), encoding="utf-8")

    # 4) 중간 CA 누락 (리프만)
    (EX / "cases" / "incomplete-chain.pem").write_text(leaf_pem, encoding="utf-8")

    # 5) 와일드카드 — host a.example.test 로 맞는다
    wild_key = ec.generate_private_key(ec.SECP256R1())
    wild = build_signed(name("*.example.test"), int_name, int_key, wild_key.public_key(),
                        0x2000_0000_0000_0005, dt(2026, 12, 1), dt(2027, 3, 1, 23, 59, 59),
                        leaf_extensions(["*.example.test"], wild_key.public_key(), int_pub))
    (EX / "cases" / "wildcard.pem").write_text(
        encode_pem(wild.public_bytes(serialization.Encoding.DER)) + int_pem, encoding="utf-8")

    # 6) RSA 2048 리프
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_exts = leaf_extensions(["rsa.example.test"], rsa_key.public_key(), int_pub)
    rsa_exts[1] = (x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True,
                                 data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                 crl_sign=False, encipher_only=False, decipher_only=False), True)
    rsa_leaf = build_signed(name("rsa.example.test"), int_name, int_key, rsa_key.public_key(),
                            0x2000_0000_0000_0006, dt(2026, 12, 1), dt(2027, 3, 1, 23, 59, 59),
                            rsa_exts)
    (EX / "cases" / "rsa2048.pem").write_text(
        encode_pem(rsa_leaf.public_bytes(serialization.Encoding.DER)) + int_pem, encoding="utf-8")

    print("examples written:")
    for p in sorted(EX.rglob("*.pem")):
        print(f"  {p.relative_to(ROOT)} ({p.stat().st_size:,}B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
