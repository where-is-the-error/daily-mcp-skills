"""X.509 확장(extensions) 해석 — SAN·BasicConstraints·KeyUsage·EKU·AKI/SKI·AIA·CRL·SCT 등.

확장 하나하나를 직접 DER 에서 읽는다. 모르는 확장은 이름 없이 남기고, critical 인데
해석하지 못한 확장은 그 사실이 규칙으로 걸리게 한다.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

from . import der as D

EXT_OIDS: dict[str, str] = {
    "2.5.29.9": "SubjectDirectoryAttributes",
    "2.5.29.14": "SKI",
    "2.5.29.15": "KeyUsage",
    "2.5.29.16": "PrivateKeyUsagePeriod",
    "2.5.29.17": "SAN",
    "2.5.29.18": "IAN",
    "2.5.29.19": "BasicConstraints",
    "2.5.29.30": "NameConstraints",
    "2.5.29.31": "CRLDP",
    "2.5.29.32": "CertificatePolicies",
    "2.5.29.33": "PolicyMappings",
    "2.5.29.35": "AKI",
    "2.5.29.36": "PolicyConstraints",
    "2.5.29.37": "EKU",
    "2.5.29.46": "FreshestCRL",
    "2.5.29.54": "InhibitAnyPolicy",
    "1.3.6.1.5.5.7.1.1": "AIA",
    "1.3.6.1.5.5.7.1.11": "SubjectInfoAccess",
    "1.3.6.1.5.5.7.1.24": "TLSFeature",
    "1.3.6.1.4.1.11129.2.4.2": "SCT",
    "1.3.6.1.4.1.11129.2.4.3": "CTPoison",
    "2.16.840.1.113730.1.1": "NetscapeCertType",
}

KU_BITS = ["digitalSignature", "nonRepudiation", "keyEncipherment", "dataEncipherment",
           "keyAgreement", "keyCertSign", "cRLSign", "encipherOnly", "decipherOnly"]
KU_KO = {
    "digitalSignature": "디지털 서명", "nonRepudiation": "부인 방지", "keyEncipherment": "키 암호화",
    "dataEncipherment": "데이터 암호화", "keyAgreement": "키 합의", "keyCertSign": "인증서 서명",
    "cRLSign": "CRL 서명", "encipherOnly": "encipherOnly", "decipherOnly": "decipherOnly",
}

EKU_OIDS: dict[str, str] = {
    "1.3.6.1.5.5.7.3.1": "serverAuth",
    "1.3.6.1.5.5.7.3.2": "clientAuth",
    "1.3.6.1.5.5.7.3.3": "codeSigning",
    "1.3.6.1.5.5.7.3.4": "emailProtection",
    "1.3.6.1.5.5.7.3.8": "timeStamping",
    "1.3.6.1.5.5.7.3.9": "OCSPSigning",
    "2.5.29.37.0": "anyExtendedKeyUsage",
}

ACCESS_METHODS: dict[str, str] = {
    "1.3.6.1.5.5.7.48.1": "OCSP",
    "1.3.6.1.5.5.7.48.2": "caIssuers",
}

POLICY_NAMES: dict[str, str] = {
    "2.23.140.1.1": "EV",
    "2.23.140.1.2.1": "DV",
    "2.23.140.1.2.2": "OV",
    "2.23.140.1.2.3": "IV",
    "2.5.29.32.0": "anyPolicy",
}


@dataclass
class ExtValue:
    """확장 하나의 값."""
    oid: str
    name: str | None
    critical: bool
    raw: bytes
    value: object = None
    error: str | None = None
    known: bool = False


@dataclass
class SanValue:
    dns: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)
    uris: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    other_kinds: list[int] = field(default_factory=list)


@dataclass
class BasicConstraints:
    ca: bool = False
    path_len: int | None = None


@dataclass
class NameConstraints:
    permitted_dns: list[str] = field(default_factory=list)
    excluded_dns: list[str] = field(default_factory=list)
    permitted_any: int = 0
    excluded_any: int = 0


@dataclass
class AiaValue:
    ocsp: list[str] = field(default_factory=list)
    ca_issuers: list[str] = field(default_factory=list)
    other: list[str] = field(default_factory=list)


def _inner(raw: bytes) -> D.TLV:
    """extnValue(OCTET STRING) 안의 DER TLV 를 읽는다."""
    tlv = D.read_tlv(raw, 0, len(raw))
    if tlv.end != len(raw):
        raise D.DerError("확장 값 뒤에 남는 바이트가 있습니다")
    return tlv


def _parse_san(data: bytes, tlv: D.TLV) -> SanValue:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "SAN")
    out = SanValue()
    for gn in D.children(data, tlv):
        if gn.tag_class != D.CONTEXT:
            out.other_kinds.append(-1)
            continue
        if gn.number == 2:
            out.dns.append(gn.value(data).decode("ascii", errors="replace"))
        elif gn.number == 7:
            raw = gn.value(data)
            if len(raw) in (4, 16):
                out.ips.append(str(ipaddress.ip_address(raw)))
            else:
                out.ips.append("?" + raw.hex())
        elif gn.number == 6:
            out.uris.append(gn.value(data).decode("ascii", errors="replace"))
        elif gn.number == 1:
            out.emails.append(gn.value(data).decode("ascii", errors="replace"))
        else:
            out.other_kinds.append(gn.number)
    return out


def _parse_basic_constraints(data: bytes, tlv: D.TLV) -> BasicConstraints:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "BasicConstraints")
    bc = BasicConstraints()
    kids = D.children(data, tlv)
    pos = 0
    if pos < len(kids) and D.is_universal(kids[pos], D.TAG_BOOLEAN):
        bc.ca = D.decode_boolean(data, kids[pos])
        pos += 1
    if pos < len(kids) and D.is_universal(kids[pos], D.TAG_INTEGER):
        bc.path_len = D.decode_integer(data, kids[pos])
        pos += 1
    if pos != len(kids):
        raise D.DerError("BasicConstraints 에 모르는 항목이 있습니다")
    return bc


def _parse_key_usage(data: bytes, tlv: D.TLV) -> list[str]:
    bits, unused = D.decode_bit_string(data, tlv)
    total = len(bits) * 8 - unused
    names = []
    for i in range(min(total, len(KU_BITS))):
        if bits[i // 8] & (0x80 >> (i % 8)):
            names.append(KU_BITS[i])
    return names


def _parse_eku(data: bytes, tlv: D.TLV) -> list[str]:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "EKU")
    out = []
    for child in D.children(data, tlv):
        oid, _ = D.decode_oid(data, child)
        out.append(oid)
    return out


def _parse_ski(data: bytes, tlv: D.TLV) -> str:
    return D.decode_octet_string(data, tlv).hex()


def _parse_aki(data: bytes, tlv: D.TLV) -> dict:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "AKI")
    out: dict = {"key_id": None, "issuer_names": None, "serial": None}
    for child in D.children(data, tlv):
        if child.tag_class == D.CONTEXT and child.number == 0:
            out["key_id"] = child.value(data).hex()
        elif child.tag_class == D.CONTEXT and child.number == 2:
            out["serial"] = int.from_bytes(child.value(data), "big", signed=True)
    return out


def _collect_uris(data: bytes, tlv: D.TLV, out: list[str]) -> None:
    """구성 트리 어디에 있든 [6] URI (0x86) 값을 모은다."""
    if tlv.tag_class == D.CONTEXT and tlv.number == 6 and not tlv.constructed:
        out.append(tlv.value(data).decode("ascii", errors="replace"))
        return
    if tlv.constructed:
        for child in D.children(data, tlv):
            _collect_uris(data, child, out)


def _parse_aia(data: bytes, tlv: D.TLV) -> AiaValue:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "AIA")
    out = AiaValue()
    for desc in D.children(data, tlv):
        D.expect(desc, D.UNIVERSAL, D.TAG_SEQUENCE, "AccessDescription")
        kids = D.children(data, desc)
        if len(kids) != 2:
            continue
        oid, _ = D.decode_oid(data, kids[0])
        location = kids[1]
        uri = location.value(data).decode("ascii", errors="replace") \
            if location.tag_class == D.CONTEXT and location.number == 6 else ""
        method = ACCESS_METHODS.get(oid, oid)
        if method == "OCSP":
            out.ocsp.append(uri)
        elif method == "caIssuers":
            out.ca_issuers.append(uri)
        else:
            out.other.append(f"{method} {uri}".strip())
    return out


def _parse_crldp(data: bytes, tlv: D.TLV) -> list[str]:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "CRLDP")
    uris: list[str] = []
    _collect_uris(data, tlv, uris)
    return uris


def _parse_general_subtrees(data: bytes, tlv: D.TLV) -> list[str]:
    out: list[str] = []
    for subtree in D.children(data, tlv):
        if not D.is_universal(subtree, D.TAG_SEQUENCE):
            continue
        kids = D.children(data, subtree)
        if not kids:
            continue
        base = kids[0]
        if base.tag_class == D.CONTEXT and base.number == 2:
            out.append(base.value(data).decode("ascii", errors="replace"))
    return out


def _parse_name_constraints(data: bytes, tlv: D.TLV) -> NameConstraints:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "NameConstraints")
    nc = NameConstraints()
    for child in D.children(data, tlv):
        if child.tag_class == D.CONTEXT and child.number == 0:
            dns = _parse_general_subtrees(data, child)
            nc.permitted_dns.extend(dns)
            if not dns:
                nc.permitted_any += max(1, len(D.children(data, child)))
        elif child.tag_class == D.CONTEXT and child.number == 1:
            dns = _parse_general_subtrees(data, child)
            nc.excluded_dns.extend(dns)
            if not dns:
                nc.excluded_any += max(1, len(D.children(data, child)))
    return nc


def _parse_policies(data: bytes, tlv: D.TLV) -> list[str]:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "CertificatePolicies")
    out = []
    for info in D.children(data, tlv):
        kids = D.children(data, info)
        if kids and D.is_universal(kids[0], D.TAG_OID):
            oid, _ = D.decode_oid(data, kids[0])
            out.append(oid)
    return out


def _parse_tls_feature(data: bytes, tlv: D.TLV) -> list[int]:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "TLSFeature")
    return [D.decode_integer(data, k) for k in D.children(data, tlv)]


def _parse_sct(data: bytes, tlv: D.TLV) -> int:
    """SCT 리스트의 항목 수. extnValue(OCTET STRING) 안에 OCTET STRING(TLS 인코딩)이 들어 있다."""
    payload = D.decode_octet_string(data, tlv)
    if len(payload) < 2:
        raise D.DerError("SCT 리스트가 짧습니다")
    total = int.from_bytes(payload[:2], "big")
    if total != len(payload) - 2:
        raise D.DerError("SCT 리스트 길이가 맞지 않습니다")
    pos = 2
    count = 0
    while pos < len(payload):
        if pos + 2 > len(payload):
            raise D.DerError("SCT 항목 길이가 잘렸습니다")
        size = int.from_bytes(payload[pos:pos + 2], "big")
        pos += 2
        if size < 47 or pos + size > len(payload):
            raise D.DerError("SCT 항목 크기가 이상합니다")
        sct = payload[pos:pos + size]
        if sct[0] not in (0, 1):  # version v1(0) 또는 v2(1) 로 읽힌다
            raise D.DerError("SCT 버전을 모르겠습니다")
        pos += size
        count += 1
    return count


def _parse_policy_constraints(data: bytes, tlv: D.TLV) -> dict:
    D.expect(tlv, D.UNIVERSAL, D.TAG_SEQUENCE, "PolicyConstraints")
    out = {}
    for child in D.children(data, tlv):
        if child.tag_class == D.CONTEXT and child.number in (0, 1):
            out["requireExplicitPolicy" if child.number == 0 else "inhibitPolicyMapping"] = \
                int.from_bytes(child.value(data), "big")
    return out


def _parse_inhibit_any(data: bytes, tlv: D.TLV) -> int:
    if tlv.tag != D.TAG_INTEGER:
        raise D.DerError("InhibitAnyPolicy 는 INTEGER 입니다")
    return D.decode_integer(data, tlv)


def _parse_netscape_cert_type(data: bytes, tlv: D.TLV) -> list[str]:
    bits, unused = D.decode_bit_string(data, tlv)
    total = len(bits) * 8 - unused
    names = ["sslClient", "sslServer", "smime", "objectSigning", "reserved",
             "sslCA", "smimeCA", "objectSigningCA"]
    out = []
    for i in range(min(total, len(names))):
        if bits[i // 8] & (0x80 >> (i % 8)):
            out.append(names[i])
    return out


_PARSERS = {
    "2.5.29.17": _parse_san,
    "2.5.29.19": _parse_basic_constraints,
    "2.5.29.15": _parse_key_usage,
    "2.5.29.37": _parse_eku,
    "2.5.29.14": _parse_ski,
    "2.5.29.35": _parse_aki,
    "1.3.6.1.5.5.7.1.1": _parse_aia,
    "2.5.29.31": _parse_crldp,
    "2.5.29.30": _parse_name_constraints,
    "2.5.29.32": _parse_policies,
    "1.3.6.1.5.5.7.1.24": _parse_tls_feature,
    "1.3.6.1.4.1.11129.2.4.2": _parse_sct,
    "2.5.29.36": _parse_policy_constraints,
    "2.5.29.54": _parse_inhibit_any,
    "2.16.840.1.113730.1.1": _parse_netscape_cert_type,
}


def parse_extensions(data: bytes, seq: D.TLV) -> list[ExtValue]:
    """Extensions ::= SEQUENCE OF Extension."""
    D.expect(seq, D.UNIVERSAL, D.TAG_SEQUENCE, "Extensions")
    out: list[ExtValue] = []
    for ext in D.children(data, seq):
        D.expect(ext, D.UNIVERSAL, D.TAG_SEQUENCE, "Extension")
        kids = D.children(data, ext)
        if len(kids) not in (2, 3):
            raise D.DerError("Extension 항목 수가 맞지 않습니다")
        oid, _ = D.decode_oid(data, kids[0])
        pos = 1
        critical = False
        if D.is_universal(kids[pos], D.TAG_BOOLEAN):
            critical = D.decode_boolean(data, kids[pos])
            pos += 1
        raw = D.decode_octet_string(data, kids[pos])
        name = EXT_OIDS.get(oid)
        ev = ExtValue(oid=oid, name=name, critical=critical, raw=raw,
                      known=oid in _PARSERS)
        parser = _PARSERS.get(oid)
        if parser is not None:
            try:
                inner_tlv = _inner(raw)
                ev.value = parser(raw, inner_tlv)
            except (D.DerError, UnicodeDecodeError, ValueError) as exc:
                ev.error = str(exc)
        out.append(ev)
    return out
