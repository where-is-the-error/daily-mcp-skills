"""X.509 인증서 읽기 — DER 하나에서 이름·유효기간·공개키·확장·지문을 꺼낸다.

ASN.1 라이브러리를 쓰지 않고 RFC 5280 구조를 그대로 따라 읽는다. 읽지 못한 값은
추측하지 않고 DerError 로 멈추거나 Cert.ext_errors 에 남긴다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime

from . import der as D
from .extensions import (AiaValue, BasicConstraints, ExtValue, NameConstraints, SanValue,
                         parse_extensions)

ATTR_OIDS: dict[str, str] = {
    "2.5.4.3": "CN",
    "2.5.4.6": "C",
    "2.5.4.7": "L",
    "2.5.4.8": "ST",
    "2.5.4.10": "O",
    "2.5.4.11": "OU",
    "2.5.4.5": "serialNumber",
    "2.5.4.9": "STREET",
    "2.5.4.12": "title",
    "2.5.4.15": "businessCategory",
    "2.5.4.17": "postalCode",
    "2.5.4.97": "organizationIdentifier",
    "1.2.840.113549.1.9.1": "emailAddress",
    "0.9.2342.19200300.100.1.25": "DC",
    "0.9.2342.19200300.100.1.1": "UID",
    "1.3.6.1.4.1.311.60.2.1.3": "jurisdictionC",
}

HASH_OIDS: dict[str, str] = {
    "1.3.14.3.2.26": "sha1",
    "2.16.840.1.101.3.4.2.1": "sha256",
    "2.16.840.1.101.3.4.2.2": "sha384",
    "2.16.840.1.101.3.4.2.3": "sha512",
    "2.16.840.1.101.3.4.2.4": "sha224",
    "1.2.840.113549.2.5": "md5",
}

# 서명 알고리즘 OID → (종류, 해시)
SIG_ALGS: dict[str, tuple[str, str | None]] = {
    "1.2.840.113549.1.1.4": ("rsa-pkcs1", "md5"),
    "1.2.840.113549.1.1.5": ("rsa-pkcs1", "sha1"),
    "1.2.840.113549.1.1.14": ("rsa-pkcs1", "sha224"),
    "1.2.840.113549.1.1.11": ("rsa-pkcs1", "sha256"),
    "1.2.840.113549.1.1.12": ("rsa-pkcs1", "sha384"),
    "1.2.840.113549.1.1.13": ("rsa-pkcs1", "sha512"),
    "1.2.840.113549.1.1.10": ("rsa-pss", None),
    "1.2.840.10045.4.1": ("ecdsa", "sha1"),
    "1.2.840.10045.4.3.1": ("ecdsa", "sha224"),
    "1.2.840.10045.4.3.2": ("ecdsa", "sha256"),
    "1.2.840.10045.4.3.3": ("ecdsa", "sha384"),
    "1.2.840.10045.4.3.4": ("ecdsa", "sha512"),
    "1.3.101.112": ("ed25519", None),
    "1.3.101.113": ("ed448", None),
    "1.2.840.10040.4.3": ("dsa", "sha1"),
    "2.16.840.1.101.3.4.3.1": ("dsa", "sha224"),
    "2.16.840.1.101.3.4.3.2": ("dsa", "sha256"),
}

SIG_ALG_NAMES: dict[str, str] = {
    "md5": "MD5-RSA", "sha1": "SHA1-RSA", "sha224": "SHA224-RSA",
    "sha256": "SHA256-RSA", "sha384": "SHA384-RSA", "sha512": "SHA512-RSA",
}

SPKI_ALGS: dict[str, str] = {
    "1.2.840.113549.1.1.1": "RSA",
    "1.2.840.113549.1.1.10": "RSA-PSS",
    "1.2.840.10045.2.1": "EC",
    "1.3.101.112": "Ed25519",
    "1.3.101.113": "Ed448",
    "1.2.840.10040.4.1": "DSA",
}

# 곡선 OID → (이름, 비트)
CURVES: dict[str, tuple[str, int]] = {
    "1.2.840.10045.3.1.1": ("secp192r1", 192),
    "1.3.132.0.33": ("secp224r1", 224),
    "1.2.840.10045.3.1.7": ("prime256v1", 256),
    "1.3.132.0.34": ("secp384r1", 384),
    "1.3.132.0.35": ("secp521r1", 521),
    "1.3.132.0.10": ("secp256k1", 256),
    "1.3.132.0.31": ("secp224k1", 224),
    "1.3.132.0.1": ("sect163k1", 163),
    "1.3.132.0.26": ("sect233k1", 233),
    "1.3.132.0.15": ("sect283k1", 283),
    "1.3.36.3.3.2.8.1.1.7": ("brainpoolP256r1", 256),
    "1.3.36.3.3.2.8.1.1.11": ("brainpoolP384r1", 384),
    "1.3.36.3.3.2.8.1.1.13": ("brainpoolP512r1", 512),
}

WEAK_CURVES = {"secp192r1", "secp224r1", "secp224k1", "secp256k1", "sect163k1",
               "sect233k1", "sect283k1"}


@dataclass
class NameAttr:
    oid: str
    label: str
    value: str


@dataclass
class Name:
    rdn: tuple[tuple[NameAttr, ...], ...]
    raw: bytes

    @property
    def attrs(self) -> list[NameAttr]:
        return [a for r in self.rdn for a in r]

    def get(self, label: str) -> list[str]:
        return [a.value for a in self.attrs if a.label == label or a.oid == label]

    def first(self, label: str) -> str | None:
        vals = self.get(label)
        return vals[0] if vals else None

    @property
    def cn(self) -> str | None:
        return self.first("CN")

    @property
    def o(self) -> str | None:
        return self.first("O")

    def text(self) -> str:
        parts = []
        for r in self.rdn:
            parts.append("+".join(f"{a.label}={a.value}" for a in r))
        return ", ".join(parts)

    def canonical(self) -> tuple:
        return tuple(sorted((a.label, a.value.strip().lower()) for a in self.attrs))


@dataclass
class AlgId:
    oid: str
    kind: str
    name: str
    hash_name: str | None = None
    pss: dict | None = None
    params_raw: bytes | None = None


@dataclass
class Spki:
    alg_oid: str
    alg_name: str
    key_type: str
    bits: int | None
    curve_oid: str | None = None
    curve_name: str | None = None
    rsa_n: int | None = None
    rsa_e: int | None = None
    ec_point: bytes | None = None
    raw_key: bytes = b""
    raw: bytes = b""
    dsa_p: int | None = None


@dataclass
class Cert:
    index: int
    der: bytes
    tbs_der: bytes
    version: int
    serial: int
    serial_bytes: bytes
    tbs_sig_alg: AlgId
    sig_alg: AlgId
    sig_bytes: bytes
    issuer: Name
    subject: Name
    not_before: datetime
    not_after: datetime
    not_before_raw: str
    not_after_raw: str
    spki: Spki
    extensions: list[ExtValue] = field(default_factory=list)
    ext_errors: list[str] = field(default_factory=list)
    ext_structure_ok: bool = True
    unique_ids_present: bool = False

    # ---- 지문 -------------------------------------------------------------
    @property
    def fingerprint_sha256(self) -> str:
        return hashlib.sha256(self.der).hexdigest()

    @property
    def fingerprint_sha1(self) -> str:
        return hashlib.sha1(self.der).hexdigest()

    def fp256(self) -> str:
        h = self.fingerprint_sha256.upper()
        return ":".join(h[i:i + 2] for i in range(0, len(h), 2))

    # ---- 확장 접근 --------------------------------------------------------
    def ext(self, name: str) -> ExtValue | None:
        for e in self.extensions:
            if e.name == name or e.oid == name:
                return e
        return None

    def ext_value(self, name: str):
        e = self.ext(name)
        return e.value if e is not None and e.error is None else None

    @property
    def san(self) -> SanValue | None:
        v = self.ext_value("SAN")
        return v if isinstance(v, SanValue) else None

    @property
    def basic_constraints(self) -> BasicConstraints | None:
        v = self.ext_value("BasicConstraints")
        return v if isinstance(v, BasicConstraints) else None

    @property
    def key_usage(self) -> list[str] | None:
        v = self.ext_value("KeyUsage")
        return v if isinstance(v, list) else None

    @property
    def eku(self) -> list[str] | None:
        v = self.ext_value("EKU")
        return v if isinstance(v, list) else None

    @property
    def ski(self) -> str | None:
        v = self.ext_value("SKI")
        return v if isinstance(v, str) else None

    @property
    def aki(self) -> dict | None:
        v = self.ext_value("AKI")
        return v if isinstance(v, dict) else None

    @property
    def aia(self) -> AiaValue | None:
        v = self.ext_value("AIA")
        return v if isinstance(v, AiaValue) else None

    @property
    def crldp(self) -> list[str] | None:
        v = self.ext_value("CRLDP")
        return v if isinstance(v, list) else None

    @property
    def name_constraints(self) -> NameConstraints | None:
        v = self.ext_value("NameConstraints")
        return v if isinstance(v, NameConstraints) else None

    @property
    def policies(self) -> list[str] | None:
        v = self.ext_value("CertificatePolicies")
        return v if isinstance(v, list) else None

    @property
    def tls_feature(self) -> list[int] | None:
        v = self.ext_value("TLSFeature")
        return v if isinstance(v, list) else None

    @property
    def sct_count(self) -> int | None:
        e = self.ext("SCT")
        if e is None:
            return None
        return e.value if isinstance(e.value, int) and e.error is None else None

    @property
    def is_ca(self) -> bool:
        bc = self.basic_constraints
        return bool(bc.ca) if bc is not None else False

    @property
    def self_issued(self) -> bool:
        return same_name(self.subject, self.issuer)

    @property
    def has_san(self) -> bool:
        return self.ext("SAN") is not None

    @property
    def dns_names(self) -> list[str]:
        s = self.san
        return list(s.dns) if s is not None else []

    @property
    def subj_cn(self) -> str | None:
        return self.subject.cn

    def short(self) -> str:
        cn = self.subject.cn or self.subject.text()
        return f"#{self.index + 1} {cn}"


def same_name(a: Name, b: Name) -> bool:
    return a.raw == b.raw or a.canonical() == b.canonical()


def _parse_name(data: bytes, tlv: D.TLV) -> Name:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "Name")
    rdns: list[tuple[NameAttr, ...]] = []
    for rdn in D.children(data, tlv):
        D.expect(rdn, D.UNIVERSAL, D.TAG_SET, "RDN")
        attrs: list[NameAttr] = []
        for atv in D.children(data, rdn):
            D.expect(atv, D.UNIVERSAL, D.TAG_SEQUENCE, "AttributeTypeAndValue")
            kids = D.children(data, atv)
            if len(kids) != 2:
                raise D.DerError("RDN 속성 항목이 2개가 아닙니다")
            oid, _ = D.decode_oid(data, kids[0])
            var = kids[1]
            if D.is_universal(var, D.TAG_OID):
                value = D.decode_oid(data, var)[0]
            elif var.tag_class == D.UNIVERSAL and var.number in D.STRING_TAGS:
                try:
                    value = D.decode_string(data, var)
                except (UnicodeDecodeError, D.DerError):
                    value = var.value(data).hex()
            else:
                value = "#" + var.value(data).hex()
            attrs.append(NameAttr(oid=oid, label=ATTR_OIDS.get(oid, oid), value=value))
        rdns.append(tuple(attrs))
    return Name(rdn=tuple(rdns), raw=data[tlv.start:tlv.end])


def _parse_pss_params(data: bytes, params: D.TLV | None) -> dict:
    out = {"hash": "sha1", "mgf_hash": "sha1", "salt_len": 20, "trailer": 1}
    if params is None:
        return out
    if not D.is_universal(params, D.TAG_SEQUENCE):
        raise D.DerError("RSASSA-PSS 파라미터가 SEQUENCE 가 아닙니다")
    for child in D.children(data, params):
        if child.tag_class != D.CONTEXT:
            continue
        inner = D.only_child(data, child)
        if child.number == 0:  # hashAlgorithm
            hk = D.children(data, inner)
            oid, _ = D.decode_oid(data, hk[0])
            out["hash"] = HASH_OIDS.get(oid, oid)
        elif child.number == 1:  # maskGenAlgorithm
            mk = D.children(data, inner)
            mgf_oid, _ = D.decode_oid(data, mk[0])
            if mgf_oid != "1.2.840.113549.1.1.8":
                raise D.DerError("알 수 없는 MGF 입니다")
            if len(mk) > 1:
                hk = D.children(data, mk[1])
                hoid, _ = D.decode_oid(data, hk[0])
                out["mgf_hash"] = HASH_OIDS.get(hoid, hoid)
        elif child.number == 2:
            out["salt_len"] = D.decode_integer(data, inner)
        elif child.number == 3:
            out["trailer"] = D.decode_integer(data, inner)
    return out


def _parse_alg(data: bytes, tlv: D.TLV) -> AlgId:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "AlgorithmIdentifier")
    kids = D.children(data, tlv)
    if not kids:
        raise D.DerError("AlgorithmIdentifier 가 비었습니다")
    oid, _ = D.decode_oid(data, kids[0])
    params = kids[1] if len(kids) > 1 else None
    params_raw = data[params.start:params.end] if params is not None else None
    if oid in SIG_ALGS:
        kind, hash_name = SIG_ALGS[oid]
        pss = None
        if kind == "rsa-pss":
            pss = _parse_pss_params(data, params)
            hash_name = pss["hash"]
            name = f"RSASSA-PSS({hash_name.upper()})"
        elif kind == "ecdsa":
            name = f"ECDSA-{hash_name.upper()}"
        elif kind == "ed25519":
            name = "Ed25519"
        elif kind == "ed448":
            name = "Ed448"
        elif kind == "dsa":
            name = f"DSA-{hash_name.upper()}"
        else:
            name = SIG_ALG_NAMES.get(hash_name or "", oid)
        return AlgId(oid=oid, kind=kind, name=name, hash_name=hash_name, pss=pss,
                     params_raw=params_raw)
    return AlgId(oid=oid, kind="unknown", name=oid, params_raw=params_raw)


def _parse_spki(data: bytes, tlv: D.TLV) -> Spki:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "SubjectPublicKeyInfo")
    kids = D.children(data, tlv)
    if len(kids) != 2:
        raise D.DerError("SubjectPublicKeyInfo 항목이 2개가 아닙니다")
    alg_kids = D.children(data, kids[0])
    alg_oid, _ = D.decode_oid(data, alg_kids[0])
    alg_name = SPKI_ALGS.get(alg_oid, alg_oid)
    key_bytes, unused = D.decode_bit_string(data, kids[1])
    if unused:
        raise D.DerError("공개키 BIT STRING 에 안 쓰는 비트가 있습니다")
    raw = data[tlv.start:tlv.end]
    if alg_name in ("RSA", "RSA-PSS"):
        k = D.read_tlv(key_bytes, 0, len(key_bytes))
        if k.end != len(key_bytes):
            raise D.DerError("RSA 공개키 뒤에 남는 바이트가 있습니다")
        nk = D.children(key_bytes, k)
        if len(nk) != 2:
            raise D.DerError("RSA 공개키가 (n, e) 가 아닙니다")
        n = D.decode_integer(key_bytes, nk[0])
        e = D.decode_integer(key_bytes, nk[1])
        if n <= 0 or e <= 0:
            raise D.DerError("RSA 공개키 값이 양수가 아닙니다")
        return Spki(alg_oid=alg_oid, alg_name=alg_name, key_type="RSA", bits=n.bit_length(),
                    rsa_n=n, rsa_e=e, raw_key=key_bytes, raw=raw)
    if alg_name == "EC":
        curve_oid = None
        if len(alg_kids) > 1 and D.is_universal(alg_kids[1], D.TAG_OID):
            curve_oid, _ = D.decode_oid(data, alg_kids[1])
        curve_name, bits = CURVES.get(curve_oid or "", (None, None))
        return Spki(alg_oid=alg_oid, alg_name=alg_name, key_type="EC", bits=bits,
                    curve_oid=curve_oid, curve_name=curve_name, ec_point=key_bytes,
                    raw_key=key_bytes, raw=raw)
    if alg_name == "Ed25519":
        return Spki(alg_oid=alg_oid, alg_name=alg_name, key_type="Ed25519", bits=256,
                    raw_key=key_bytes, raw=raw)
    if alg_name == "Ed448":
        return Spki(alg_oid=alg_oid, alg_name=alg_name, key_type="Ed448", bits=456,
                    raw_key=key_bytes, raw=raw)
    if alg_name == "DSA":
        p = None
        if len(alg_kids) > 1 and D.is_universal(alg_kids[1], D.TAG_SEQUENCE):
            pk = D.children(data, alg_kids[1])
            if pk:
                p = D.decode_integer(data, pk[0])
        return Spki(alg_oid=alg_oid, alg_name=alg_name, key_type="DSA",
                    bits=p.bit_length() if p else None, raw_key=key_bytes, raw=raw, dsa_p=p)
    return Spki(alg_oid=alg_oid, alg_name=alg_name, key_type="unknown", bits=None,
                raw_key=key_bytes, raw=raw)


def parse_certificate(der: bytes, index: int = 0) -> Cert:
    """DER 인증서 하나 → Cert. 읽지 못하면 DerError."""
    if not der:
        raise D.DerError("빈 인증서")
    outer = D.read_tlv(der, 0, len(der))
    D.expect(outer, D.UNIVERSAL, D.TAG_SEQUENCE, "Certificate")
    if outer.end != len(der):
        raise D.DerError(f"인증서 뒤에 {len(der) - outer.end}바이트가 남습니다")
    top = D.children(der, outer)
    if len(top) != 3:
        raise D.DerError("Certificate 는 tbsCertificate·signatureAlgorithm·signatureValue 3개입니다")
    tbs, sig_alg_tlv, sig_val = top
    D.expect(tbs, D.UNIVERSAL, D.TAG_SEQUENCE, "TBSCertificate")
    tbs_der = der[tbs.start:tbs.end]
    tbs_kids = D.children(der, tbs)
    pos = 0
    version = 1
    version_explicit = False
    if tbs_kids and D.is_context(tbs_kids[0], 0):
        version_explicit = True
        vk = D.only_child(der, tbs_kids[0])
        version = D.decode_integer(der, vk) + 1
        pos = 1
    need = 6
    if len(tbs_kids) - pos < need:
        raise D.DerError("TBSCertificate 항목이 모자랍니다")
    serial_tlv = tbs_kids[pos]
    serial = D.decode_integer(der, serial_tlv)
    serial_bytes = der[serial_tlv.value_start:serial_tlv.value_end]
    tbs_sig_alg = _parse_alg(der, tbs_kids[pos + 1])
    issuer = _parse_name(der, tbs_kids[pos + 2])
    validity_tlv = tbs_kids[pos + 3]
    D.expect(validity_tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "Validity")
    vkids = D.children(der, validity_tlv)
    if len(vkids) != 2:
        raise D.DerError("Validity 는 notBefore·notAfter 2개입니다")
    not_before = D.decode_time(der, vkids[0])
    not_after = D.decode_time(der, vkids[1])
    subject = _parse_name(der, tbs_kids[pos + 4])
    spki = _parse_spki(der, tbs_kids[pos + 5])
    pos += 6
    extensions: list[ExtValue] = []
    ext_errors: list[str] = []
    ext_structure_ok = True
    unique_ids = False
    for extra in tbs_kids[pos:]:
        if extra.tag_class == D.CONTEXT and extra.number in (1, 2):
            unique_ids = True
            continue
        if extra.tag_class == D.CONTEXT and extra.number == 3:
            inner_bytes = der[extra.value_start:extra.value_end]
            try:
                inner = D.read_tlv(inner_bytes, 0, len(inner_bytes))
                if inner.end != len(inner_bytes):
                    raise D.DerError("Extensions 뒤에 남는 바이트가 있습니다")
                extensions = parse_extensions(inner_bytes, inner)
                for ev in extensions:
                    if ev.error is not None:
                        ext_errors.append(f"{ev.name or ev.oid}: {ev.error}")
            except D.DerError as exc:
                ext_errors.append(str(exc))
                ext_structure_ok = False
            continue
        ext_structure_ok = False
        ext_errors.append(f"알 수 없는 TBSCertificate 항목(태그 0x{extra.tag:02x})")

    sig_alg = _parse_alg(der, sig_alg_tlv)
    sig_bytes, unused = D.decode_bit_string(der, sig_val)
    if unused:
        sig_errors = "서명 BIT STRING 에 안 쓰는 비트가 있습니다"
        ext_errors.append(sig_errors)
    return Cert(
        index=index, der=bytes(der), tbs_der=tbs_der, version=version if version_explicit else 1,
        serial=serial, serial_bytes=serial_bytes, tbs_sig_alg=tbs_sig_alg, sig_alg=sig_alg,
        sig_bytes=sig_bytes, issuer=issuer, subject=subject, not_before=not_before,
        not_after=not_after, not_before_raw=vkids[0].value(der).decode("ascii", "replace"),
        not_after_raw=vkids[1].value(der).decode("ascii", "replace"), spki=spki,
        extensions=extensions, ext_errors=ext_errors, ext_structure_ok=ext_structure_ok,
        unique_ids_present=unique_ids,
    )
