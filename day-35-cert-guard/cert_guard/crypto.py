"""서명 검증과 이름 맞춤 — RSA(PKCS#1 v1.5 · PSS) · ECDSA(P-256/384/521) · 곡선 점 검사.

`cryptography` 같은 라이브러리 없이 순수 파이썬 정수 연산으로 인증서 서명을 확인한다.
Ed25519·DSA 서명은 확인하지 않는다(그 사실을 None 으로 돌려주고 규칙이 알린다).
호스트 이름 맞춤은 RFC 6125 의 와일드카드 규칙(라벨 하나만, 부분 와일드카드 금지)을 따른다.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
from dataclasses import dataclass

from . import der as D
from .x509 import Cert, HASH_OIDS

DIGEST_INFO = {
    "md5": bytes.fromhex("3020300c06082a864886f70d020505000410"),
    "sha1": bytes.fromhex("3021300906052b0e03021a05000414"),
    "sha224": bytes.fromhex("302d300d06096086480165030402040500041c"),
    "sha256": bytes.fromhex("3031300d060960864801650304020105000420"),
    "sha384": bytes.fromhex("3041300d060960864801650304020205000430"),
    "sha512": bytes.fromhex("3051300d060960864801650304020305000440"),
}


@dataclass(frozen=True)
class Curve:
    name: str
    p: int
    a: int
    b: int
    gx: int
    gy: int
    n: int
    bits: int


_P256 = Curve(
    "prime256v1",
    p=0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff,
    a=0xffffffff00000001000000000000000000000000fffffffffffffffffffffffc,
    b=0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b,
    gx=0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
    gy=0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5,
    n=0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551, bits=256)
_P384 = Curve(
    "secp384r1",
    p=0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000ffffffff,
    a=0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000fffffffc,
    b=0xb3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef,
    gx=0xaa87ca22be8b05378eb1c71ef320ad746e1d3b628ba79b9859f741e082542a385502f25dbf55296c3a545e3872760ab7,
    gy=0x3617de4a96262c6f5d9e98bf9292dc29f8f41dbd289a147ce9da3113b5f0b8c00a60b1ce1d7e819d7a431d7c90ea0e5f,
    n=0xffffffffffffffffffffffffffffffffffffffffffffffffc7634d81f4372ddf581a0db248b0a77aecec196accc52973,
    bits=384)
_P521 = Curve(
    "secp521r1",
    p=(1 << 521) - 1,
    a=(1 << 521) - 4,
    b=0x0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf073573df883d2c34f1ef451fd46b503f00,
    gx=0x00c6858e06b70404e9cd9e3ecb662395b4429c648139053fb521f828af606b4d3dbaa14b5e77efe75928fe1dc127a2ffa8de3348b3c1856a429bf97e7e31c2e5bd66,
    gy=0x011839296a789a3bc0045c8a5fb42c7d1bd998f54449579b446817afbd17273e662c97ee72995ef42640c550b9013fad0761353c7086a272c24088be94769fd16650,
    n=0x01fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffa51868783bf2f966b7fcc0148f709a5d03bb5c9b8899c47aebb6fb71e91386409,
    bits=521)
_SECP256K1 = Curve(
    "secp256k1",
    p=0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffefffffc2f,
    a=0, b=7,
    gx=0x79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798,
    gy=0x483ada7726a3c4655da4fbfc0e1108a8fd17b448a68554199c47d08ffb10d4b8,
    n=0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141, bits=256)

CURVES_BY_NAME = {c.name: c for c in (_P256, _P384, _P521, _SECP256K1)}


# ------------------------------------------------------------------ RSA
def _rsa_pkcs1_verify(sig: bytes, tbs: bytes, hash_name: str, n: int, e: int) -> bool:
    prefix = DIGEST_INFO.get(hash_name)
    if prefix is None:
        return False
    k = (n.bit_length() + 7) // 8
    if len(sig) > k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    try:
        digest = hashlib.new(hash_name, tbs).digest()
    except ValueError:
        return False
    expected = b"\x00\x01" + b"\xff" * (k - 3 - len(prefix) - len(digest)) + b"\x00" + prefix + digest
    return len(expected) == k and em == expected


def _mgf1(seed: bytes, length: int, hash_name: str) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.new(hash_name, seed + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:length])


def _rsa_pss_verify(sig: bytes, tbs: bytes, pss: dict, n: int, e: int) -> bool:
    hash_name = pss.get("hash", "sha1")
    mgf_hash = pss.get("mgf_hash", hash_name)
    salt_len = int(pss.get("salt_len", 20))
    mod_bits = n.bit_length()
    em_bits = mod_bits - 1
    em_len = (em_bits + 7) // 8
    k = (mod_bits + 7) // 8
    if len(sig) > k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(em_len, "big")
    try:
        h_len = hashlib.new(hash_name).digest_size
        m_hash = hashlib.new(hash_name, tbs).digest()
    except ValueError:
        return False
    if em_len < h_len + salt_len + 2 or em[-1] != 0xBC:
        return False
    masked_db = em[:em_len - h_len - 1]
    h = em[em_len - h_len - 1:-1]
    top = 8 * em_len - em_bits
    if top and masked_db[0] >> (8 - top):
        return False
    db_mask = _mgf1(h, em_len - h_len - 1, mgf_hash)
    db = bytearray(a ^ b for a, b in zip(masked_db, db_mask))
    if top:
        db[0] &= (0xFF >> top)
    ps_len = em_len - h_len - salt_len - 2
    if ps_len < 0 or any(db[:ps_len]) or db[ps_len] != 0x01:
        return False
    salt = bytes(db[len(db) - salt_len:]) if salt_len else b""
    h2 = hashlib.new(hash_name, b"\x00" * 8 + m_hash + salt).digest()
    return h2 == h


# ------------------------------------------------------------------ EC
def _j_double(pt, a: int, p: int):
    x1, y1, z1 = pt
    if z1 == 0 or y1 == 0:
        return (0, 1, 0)
    ys = y1 * y1 % p
    s = 4 * x1 * ys % p
    z2 = z1 * z1 % p
    m = (3 * x1 * x1 + a * z2 * z2) % p
    x3 = (m * m - 2 * s) % p
    y3 = (m * (s - x3) - 8 * ys * ys) % p
    z3 = 2 * y1 * z1 % p
    return (x3, y3, z3)


def _j_add(p1, p2, a: int, p: int):
    x1, y1, z1 = p1
    x2, y2, z2 = p2
    if z1 == 0:
        return p2
    if z2 == 0:
        return p1
    z1z1 = z1 * z1 % p
    z2z2 = z2 * z2 % p
    u1 = x1 * z2z2 % p
    u2 = x2 * z1z1 % p
    s1 = y1 * z2 * z2z2 % p
    s2 = y2 * z1 * z1z1 % p
    if u1 == u2:
        if s1 != s2:
            return (0, 1, 0)
        return _j_double(p1, a, p)
    h = (u2 - u1) % p
    r = (s2 - s1) % p
    h2 = h * h % p
    h3 = h2 * h % p
    u1h2 = u1 * h2 % p
    x3 = (r * r - h3 - 2 * u1h2) % p
    y3 = (r * (u1h2 - x3) - s1 * h3) % p
    z3 = h * z1 * z2 % p
    return (x3, y3, z3)


def _j_mul(k: int, pt, a: int, p: int):
    result = (0, 1, 0)
    addend = pt
    while k:
        if k & 1:
            result = _j_add(result, addend, a, p)
        addend = _j_double(addend, a, p)
        k >>= 1
    return result


def _to_affine(pt, p: int):
    x, y, z = pt
    if z == 0:
        return None
    zinv = pow(z, p - 2, p)
    zinv2 = zinv * zinv % p
    return (x * zinv2 % p, y * zinv2 * zinv % p)


def ec_point_decode(curve: Curve, raw: bytes):
    """비압축 점(0x04 || X || Y) → (x, y). 아니면 None."""
    size = (curve.bits + 7) // 8
    if len(raw) != 1 + 2 * size or raw[0] != 0x04:
        return None
    x = int.from_bytes(raw[1:1 + size], "big")
    y = int.from_bytes(raw[1 + size:], "big")
    return x, y


def ec_point_on_curve(curve: Curve, x: int, y: int) -> bool:
    if not (0 <= x < curve.p and 0 <= y < curve.p):
        return False
    return (y * y - (x * x * x + curve.a * x + curve.b)) % curve.p == 0


def _ecdsa_verify(sig: bytes, tbs: bytes, hash_name: str, curve: Curve, pub_raw: bytes) -> bool | None:
    point = ec_point_decode(curve, pub_raw)
    if point is None:
        return None
    x, y = point
    if not ec_point_on_curve(curve, x, y):
        return False
    try:
        rs = D.read_tlv(sig, 0, len(sig))
        if rs.end != len(sig) or not D.is_universal(rs, D.TAG_SEQUENCE):
            return False
        kids = D.children(sig, rs)
        if len(kids) != 2:
            return False
        r = D.decode_integer(sig, kids[0])
        s = D.decode_integer(sig, kids[1])
    except D.DerError:
        return False
    if not (1 <= r < curve.n and 1 <= s < curve.n):
        return False
    try:
        digest = hashlib.new(hash_name, tbs).digest()
    except ValueError:
        return False
    z = int.from_bytes(digest, "big")
    excess = len(digest) * 8 - curve.bits
    if excess > 0:
        z >>= excess
    w = pow(s, curve.n - 2, curve.n)
    u1 = z * w % curve.n
    u2 = r * w % curve.n
    g = (curve.gx, curve.gy, 1)
    q = (x, y, 1)
    pt = _j_add(_j_mul(u1, g, curve.a, curve.p), _j_mul(u2, q, curve.a, curve.p), curve.a, curve.p)
    aff = _to_affine(pt, curve.p)
    if aff is None:
        return False
    return aff[0] % curve.n == r


def verify_signature(cert: Cert, issuer: Cert) -> tuple[bool | None, str]:
    """issuer 공개키로 cert 의 서명을 확인한다.

    True=맞음 · False=틀림 · None=이 도구가 확인하지 못하는 알고리즘(Ed25519·DSA 등).
    """
    alg = cert.sig_alg
    if alg.oid != cert.tbs_sig_alg.oid:
        return False, "tbsCertificate 의 서명 알고리즘과 바깥 알고리즘이 다릅니다"
    spki = issuer.spki
    if alg.kind == "rsa-pkcs1":
        if spki.rsa_n is None or spki.rsa_e is None:
            return False, "발급자 공개키가 RSA 가 아닙니다"
        ok = _rsa_pkcs1_verify(cert.sig_bytes, cert.tbs_der, alg.hash_name or "", spki.rsa_n,
                               spki.rsa_e)
        return ok, "RSA PKCS#1 v1.5 서명 " + ("일치" if ok else "불일치")
    if alg.kind == "rsa-pss":
        if spki.rsa_n is None or spki.rsa_e is None:
            return False, "발급자 공개키가 RSA 가 아닙니다"
        ok = _rsa_pss_verify(cert.sig_bytes, cert.tbs_der, alg.pss or {}, spki.rsa_n, spki.rsa_e)
        return ok, "RSA-PSS 서명 " + ("일치" if ok else "불일치")
    if alg.kind == "ecdsa":
        if spki.key_type != "EC" or spki.curve_name not in CURVES_BY_NAME or spki.ec_point is None:
            return False, "발급자 공개키가 알려진 EC 곡선이 아닙니다"
        curve = CURVES_BY_NAME[spki.curve_name]
        ok = _ecdsa_verify(cert.sig_bytes, cert.tbs_der, alg.hash_name or "", curve, spki.ec_point)
        if ok is None:
            return None, "EC 공개키 점을 읽지 못해 서명을 확인하지 못했습니다"
        return ok, f"ECDSA({curve.name}) 서명 " + ("일치" if ok else "불일치")
    if alg.kind in ("ed25519", "ed448", "dsa"):
        return None, f"{alg.name} 서명은 이 도구가 검증하지 않습니다"
    return None, f"알 수 없는 서명 알고리즘({alg.oid})입니다"


def public_key_problem(cert: Cert) -> str | None:
    """공개키 점이 곡선 위에 없으면 'off-curve'."""
    spki = cert.spki
    if spki.key_type == "EC" and spki.curve_name in CURVES_BY_NAME and spki.ec_point is not None:
        curve = CURVES_BY_NAME[spki.curve_name]
        point = ec_point_decode(curve, spki.ec_point)
        if point is None:
            return "point-encoding"
        if not ec_point_on_curve(curve, *point):
            return "off-curve"
    return None


# ------------------------------------------------------------------ 호스트 이름
_LABEL = re.compile(r"^[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?$")


def normalize_host(host: str) -> str:
    host = host.strip().lower()
    if host.endswith("."):
        host = host[:-1]
    if not host:
        return host
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    return host


def as_ip(host: str):
    try:
        return ipaddress.ip_address(host.strip())
    except ValueError:
        return None


def wildcard_problem(pattern: str) -> str | None:
    """SAN dNSName 의 와일드카드 모양 문제. 없으면 None."""
    if "*" not in pattern:
        return None
    if pattern.count("*") > 1:
        return "multi"
    if not pattern.startswith("*."):
        return "partial"
    rest = pattern[2:]
    if not rest or "." not in rest:
        return "broad"
    if ".." in pattern:
        return "labels"
    return None


def wildcard_matches(pattern: str, host: str) -> bool:
    if wildcard_problem(pattern) is not None:
        return False
    if not pattern.startswith("*.") or pattern.count("*") != 1:
        return False
    rest = pattern[2:].lower()
    host = host.lower()
    if not rest or "*" in rest or not host.endswith("." + rest):
        return False
    prefix = host[:-(len(rest) + 1)]
    return bool(prefix) and "." not in prefix and "_" not in prefix


def dnsname_problem(name: str) -> str | None:
    """SAN dNSName 값 자체가 도메인 이름 꼴인지."""
    if not name:
        return "empty"
    if any(ord(ch) > 127 for ch in name):
        return "non-ascii"
    lower = name.lower()
    if lower.endswith("."):
        return "trailing-dot"
    if ".." in lower:
        return "empty-label"
    if " " in lower or "\t" in lower:
        return "space"
    if "*" in lower:
        return wildcard_problem(lower)
    if len(lower) > 253:
        return "too-long"
    for label in lower.split("."):
        if not label or len(label) > 63:
            return "label-length"
        if not _LABEL.match(label):
            return "bad-char"
    return None


@dataclass
class MatchResult:
    hostname: str
    matched: bool
    kind: str           # exact · wildcard · ip · cn · cn-fallback · none
    used: str | None
    san_present: bool
    dns_san_count: int
    ip_san_count: int
    cn: str | None


def match_hostname(cert: Cert, hostname: str) -> MatchResult:
    host = normalize_host(hostname)
    san = cert.san
    dns = list(san.dns) if san else []
    ips = list(san.ips) if san else []
    cn = cert.subj_cn
    if not host:
        return MatchResult("", False, "none", None, san is not None, len(dns), len(ips), cn)
    ip = as_ip(host)
    if ip is not None:
        for value in ips:
            parsed = as_ip(value)
            if parsed is not None and parsed == ip:
                return MatchResult(host, True, "ip", value, san is not None, len(dns), len(ips), cn)
        if not ips and cn:
            return MatchResult(host, cn.strip() == host, "cn-fallback",
                               cn if cn.strip() == host else None, san is not None, len(dns),
                               len(ips), cn)
        return MatchResult(host, False, "none", None, san is not None, len(dns), len(ips), cn)
    if dns:
        for value in dns:
            if normalize_host(value) == host:
                return MatchResult(host, True, "exact", value, True, len(dns), len(ips), cn)
        for value in dns:
            if wildcard_matches(value, host):
                return MatchResult(host, True, "wildcard", value, True, len(dns), len(ips), cn)
        return MatchResult(host, False, "none", None, True, len(dns), len(ips), cn)
    # SAN 에 dNSName 이 없다 — CN 으로 내려간다(브라우저는 거부한다).
    if cn:
        cn_norm = normalize_host(cn)
        if cn_norm == host:
            return MatchResult(host, True, "cn-fallback", cn, san is not None, 0, len(ips), cn)
        if wildcard_matches(cn_norm, host):
            return MatchResult(host, True, "cn-fallback", cn, san is not None, 0, len(ips), cn)
    return MatchResult(host, False, "none", None, san is not None, 0, len(ips), cn)


def hash_oid_to_name(oid: str) -> str | None:
    return HASH_OIDS.get(oid)
