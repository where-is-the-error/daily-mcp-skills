"""JWKS(JSON Web Key Set)를 읽고, 키를 고르고, 서명을 확인한다.

- 키 재료(RSA n/e·EC x/y·OKP x)를 직접 풀어 비트 수·곡선·지수를 잰다.
- `x5c` 인증서는 cryptography 로 읽어 공개키가 JWK 와 같은지·만료됐는지 본다.
- 서명 검증은 RS/PS/ES/EdDSA(공개키)와 HS(비밀)까지 이 파일에서 한다.
- 개인키 재료(`d`·`p`·`q`… )는 **이름만** 보고 읽지 않는다.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, ed448, padding as asym_padding, rsa, x448, x25519

from .jwtcodec import ALG_KTY, HMAC_ALGS, RSA_ALGS, EC_ALGS, b64url_decode

PRIVATE_MEMBERS = ("d", "p", "q", "dp", "dq", "qi", "oth", "k")
KNOWN_KTY = frozenset({"RSA", "EC", "OKP", "oct"})
KNOWN_USE = frozenset({"sig", "enc"})
KNOWN_KEY_OPS = frozenset({"sign", "verify", "encrypt", "decrypt", "wrapKey", "unwrapKey",
                           "deriveKey", "deriveBits"})
CURVES = {"P-256": ec.SECP256R1, "P-384": ec.SECP384R1, "P-521": ec.SECP521R1, "secp256k1": ec.SECP256K1}
NIST_CURVES = frozenset({"P-256", "P-384", "P-521"})
EC_SIG_LEN = {"ES256": 64, "ES384": 96, "ES512": 132}
HASH_BY_ALG = {
    "RS256": hashes.SHA256, "RS384": hashes.SHA384, "RS512": hashes.SHA512,
    "PS256": hashes.SHA256, "PS384": hashes.SHA384, "PS512": hashes.SHA512,
    "ES256": hashes.SHA256, "ES384": hashes.SHA384, "ES512": hashes.SHA512,
    "HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512,
}


def _b64_int(value: str) -> int:
    return int.from_bytes(b64url_decode(value.rstrip("=")), "big")


def _b64_bytes(value: str) -> bytes:
    return b64url_decode(value.rstrip("="))


@dataclass
class JwkKey:
    index: int
    raw: dict
    kty: str | None = None
    kid: str | None = None
    kid_kind: str = "missing"        # missing | string | invalid
    alg: str | None = None
    use: str | None = None
    key_ops: list | None = None
    bits: int | None = None
    exponent: int | None = None
    crv: str | None = None
    private_members: list[str] = field(default_factory=list)
    params_error: str | None = None
    public_key: object | None = None
    thumbprint: str | None = None
    x5c_cert: x509.Certificate | None = None
    x5c_error: str | None = None
    x5c_not_before: datetime | None = None
    x5c_not_after: datetime | None = None
    x5c_key_matches: bool | None = None

    def label(self) -> str:
        name = self.kid if isinstance(self.kid, str) and self.kid else f"#{self.index}"
        return f"키 {name} ({self.kty or '?'}/{self.alg or '-'})"

    def summary(self) -> str:
        bits = f"{self.bits}bit " if self.bits else ""
        return (f"#{self.index} kid={self.kid!r} kty={self.kty} alg={self.alg} use={self.use} "
                f"{bits}" + (f"crv={self.crv}" if self.crv else ""))


@dataclass
class JwksSet:
    raw: object
    keys: list[JwkKey] = field(default_factory=list)
    error: str | None = None            # jwks-empty | jwks-not-object | jwks-keys-not-array
    error_detail: str = ""
    keys_was_array: bool = True

    def kid_index(self) -> dict:
        out: dict = {}
        for key in self.keys:
            if isinstance(key.kid, str) and key.kid:
                out.setdefault(key.kid, []).append(key)
        return out

    def sig_keys(self) -> list[JwkKey]:
        return [k for k in self.keys if k.use in (None, "sig") and k.kty != "oct"]

    def summary(self) -> str:
        if self.error:
            return f"JWKS: {self.error_detail or self.error}"
        kinds: dict[str, int] = {}
        for key in self.keys:
            kinds[key.kty or "?"] = kinds.get(key.kty or "?", 0) + 1
        parts = " · ".join(f"{k} {v}" for k, v in sorted(kinds.items()))
        return f"JWKS: 키 {len(self.keys)}개 ({parts or '없음'})"


def parse_key(index: int, raw: object) -> JwkKey:
    if not isinstance(raw, dict):
        return JwkKey(index=index, raw=raw, kty=None, params_error="객체가 아니다")  # type: ignore[arg-type]
    key = JwkKey(index=index, raw=raw)
    key.private_members = [m for m in PRIVATE_MEMBERS if m in raw]
    kty = raw.get("kty")
    key.kty = str(kty) if isinstance(kty, str) else None
    kid = raw.get("kid")
    if "kid" not in raw or kid is None or kid == "":
        key.kid_kind = "missing"
    elif isinstance(kid, str):
        key.kid_kind = "string"
        key.kid = kid
    else:
        key.kid_kind = "invalid"
    key.alg = str(raw["alg"]) if isinstance(raw.get("alg"), str) else None
    key.use = str(raw["use"]) if isinstance(raw.get("use"), str) else None
    if isinstance(raw.get("key_ops"), list):
        key.key_ops = [str(x) for x in raw["key_ops"]]
    key.crv = str(raw["crv"]) if isinstance(raw.get("crv"), str) else None

    try:
        if key.kty == "RSA":
            if not isinstance(raw.get("n"), str) or not isinstance(raw.get("e"), str):
                key.params_error = "RSA 에 n·e 가 없다"
            else:
                n = _b64_int(raw["n"])
                e = _b64_int(raw["e"])
                key.bits = n.bit_length()
                key.exponent = e
                key.public_key = rsa.RSAPublicNumbers(e, n).public_key()
                key.thumbprint = _thumbprint({"e": raw["e"], "kty": "RSA", "n": raw["n"]})
        elif key.kty == "EC":
            if not (isinstance(raw.get("crv"), str) and isinstance(raw.get("x"), str) and isinstance(raw.get("y"), str)):
                key.params_error = "EC 에 crv·x·y 가 없다"
            elif key.crv not in CURVES:
                key.params_error = f"모르는 EC 곡선: {key.crv}"
            else:
                x = _b64_int(raw["x"])
                y = _b64_int(raw["y"])
                key.bits = int(key.crv.split("-")[1]) if key.crv.startswith("P-") else 256
                key.public_key = ec.EllipticCurvePublicNumbers(x, y, CURVES[key.crv]()).public_key()
                key.thumbprint = _thumbprint({"crv": raw["crv"], "kty": "EC", "x": raw["x"], "y": raw["y"]})
        elif key.kty == "OKP":
            if key.crv == "Ed25519" and isinstance(raw.get("x"), str):
                key.public_key = ed25519.Ed25519PublicKey.from_public_bytes(_b64_bytes(raw["x"]))
                key.bits = 256
                key.thumbprint = _thumbprint({"crv": "Ed25519", "kty": "OKP", "x": raw["x"]})
            elif key.crv == "Ed448" and isinstance(raw.get("x"), str):
                key.public_key = ed448.Ed448PublicKey.from_public_bytes(_b64_bytes(raw["x"]))
                key.bits = 456
                key.thumbprint = _thumbprint({"crv": "Ed448", "kty": "OKP", "x": raw["x"]})
            elif key.crv == "X25519" and isinstance(raw.get("x"), str):
                # 키 교환(enc)용 OKP — 서명 검증에는 쓰지 않는다
                key.public_key = x25519.X25519PublicKey.from_public_bytes(_b64_bytes(raw["x"]))
                key.bits = 256
                key.thumbprint = _thumbprint({"crv": "X25519", "kty": "OKP", "x": raw["x"]})
            elif key.crv == "X448" and isinstance(raw.get("x"), str):
                key.public_key = x448.X448PublicKey.from_public_bytes(_b64_bytes(raw["x"]))
                key.bits = 448
                key.thumbprint = _thumbprint({"crv": "X448", "kty": "OKP", "x": raw["x"]})
            else:
                key.params_error = f"OKP 에 crv·x 가 없다 (crv={key.crv})"
        elif key.kty == "oct":
            key.params_error = None  # 대칭키 — 읽지 않는다
        elif key.kty is None:
            key.params_error = "kty 가 없다"
    except Exception as exc:  # 깨진 수학 값
        key.params_error = f"키를 만들지 못했다: {type(exc).__name__}"
        key.public_key = None

    x5c = raw.get("x5c")
    if isinstance(x5c, list) and x5c:
        try:
            der = base64.b64decode(x5c[0], validate=True)
            cert = x509.load_der_x509_certificate(der)
            key.x5c_cert = cert
            key.x5c_not_before = cert.not_valid_before_utc
            key.x5c_not_after = cert.not_valid_after_utc
            key.x5c_key_matches = _cert_key_matches(cert, key)
        except Exception as exc:
            key.x5c_error = f"{type(exc).__name__}: {exc}"
    elif "x5c" in raw:
        key.x5c_error = "x5c 가 배열이 아니다"
    return key


def _thumbprint(members: dict) -> str:
    canon = json.dumps(members, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(hashlib.sha256(canon).digest()).rstrip(b"=").decode("ascii")


def _cert_key_matches(cert: x509.Certificate, key: JwkKey) -> bool:
    pub = cert.public_key()
    if key.kty == "RSA" and isinstance(pub, rsa.RSAPublicKey):
        nums = pub.public_numbers()
        return nums.n == (key.public_key.public_numbers().n if key.public_key else None) and nums.e == key.exponent
    if key.kty == "EC" and isinstance(pub, ec.EllipticCurvePublicKey):
        if key.public_key is None:
            return False
        return (type(pub.curve).__name__ == type(key.public_key.curve).__name__
                and pub.public_numbers() == key.public_key.public_numbers())
    if key.kty == "OKP":
        return pub is not None and getattr(pub, "public_bytes", None) is not None and \
            pub.public_bytes_raw() == key.public_key.public_bytes_raw()
    return False


def parse_jwks(obj: object) -> JwksSet:
    jwks = JwksSet(raw=obj)
    if not isinstance(obj, dict):
        jwks.error = "jwks-not-object"
        jwks.error_detail = f"JSON {type(obj).__name__}"
        jwks.keys_was_array = False
        return jwks
    keys = obj.get("keys")
    if keys is None:
        jwks.error = "jwks-empty"
        jwks.error_detail = "keys 가 없다"
        jwks.keys_was_array = False
        return jwks
    if not isinstance(keys, list):
        jwks.error = "jwks-keys-not-array"
        jwks.error_detail = f"keys 가 {type(keys).__name__}"
        jwks.keys_was_array = False
        return jwks
    if not keys:
        jwks.error = "jwks-empty"
        jwks.error_detail = "keys 가 빈 배열"
        return jwks
    jwks.keys = [parse_key(i, k) for i, k in enumerate(keys)]
    return jwks


def select_keys(jwks: JwksSet, header: dict) -> tuple[list[JwkKey], str]:
    """헤더의 kid·alg 로 후보 키를 고른다. → (후보 목록, 이유).

    kid 가 있으면 kid 로만 고른다. kid 가 없으면 alg 의 kty 와 맞고 use 가 sig/없음인 키를 본다.
    """
    kid = header.get("kid")
    alg = str(header.get("alg", ""))
    if isinstance(kid, str) and kid:
        matches = jwks.kid_index().get(kid, [])
        if not matches:
            return [], "kid-not-found"
        return list(matches), "kid"
    want_kty = ALG_KTY.get(alg)
    if alg in HMAC_ALGS:
        return [k for k in jwks.keys if k.kty == "oct"], "alg"
    candidates = [k for k in jwks.keys if k.use in (None, "sig") and k.kty != "oct"
                  and (want_kty is None or k.kty == want_kty)]
    if not candidates:
        candidates = [k for k in jwks.keys if k.use in (None, "sig") and k.kty != "oct"]
    if not candidates and want_kty:
        # use: enc 뿐이어도 alg 에 맞는 키가 있으면 고른다 — audit 이 sig-key-use-enc 로 표시한다
        candidates = [k for k in jwks.keys if k.kty == want_kty]
    return candidates, "alg"


def verify_signature_jwk(key: JwkKey, alg: str, signing_input: bytes, signature: bytes) -> tuple[bool, str]:
    """공개키(JWK)로 JWS 서명을 확인한다."""
    if alg in HMAC_ALGS or alg == "none":
        return False, "공개키로 확인할 수 없는 alg"
    if key.public_key is None:
        return False, key.params_error or "공개키가 없다"
    hash_cls = HASH_BY_ALG.get(alg)
    if alg == "EdDSA":
        try:
            if isinstance(key.public_key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
                key.public_key.verify(signature, signing_input)
                return True, "ok"
            return False, "EdDSA 키가 아니다"
        except InvalidSignature:
            return False, "서명이 맞지 않는다"
        except Exception as exc:
            return False, f"검증 오류: {type(exc).__name__}"
    if hash_cls is None:
        return False, f"지원하지 않는 alg: {alg}"
    try:
        if alg in RSA_ALGS and isinstance(key.public_key, rsa.RSAPublicKey):
            if alg.startswith("PS"):
                pad = asym_padding.PSS(mgf=asym_padding.MGF1(hash_cls()), salt_length=hash_cls.digest_size)
            else:
                pad = asym_padding.PKCS1v15()
            key.public_key.verify(signature, signing_input, pad, hash_cls())
            return True, "ok"
        if alg in EC_ALGS and isinstance(key.public_key, ec.EllipticCurvePublicKey):
            want = EC_SIG_LEN.get(alg)
            if want is None or len(signature) != want:
                return False, f"{alg} 서명 길이가 {want}바이트가 아니다 ({len(signature)})"
            half = want // 2
            r = int.from_bytes(signature[:half], "big")
            s = int.from_bytes(signature[half:], "big")
            der = ec.ECDSA(hash_cls())
            from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
            key.public_key.verify(encode_dss_signature(r, s), signing_input, der)
            return True, "ok"
        if alg == "EdDSA":
            if isinstance(key.public_key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
                key.public_key.verify(signature, signing_input)
                return True, "ok"
            return False, "EdDSA 키가 아니다"
        return False, f"키 종류({key.kty})와 alg({alg})가 맞지 않는다"
    except InvalidSignature:
        return False, "서명이 맞지 않는다"
    except Exception as exc:
        return False, f"검증 오류: {type(exc).__name__}"


def verify_hmac(alg: str, signing_input: bytes, signature: bytes, secret: bytes) -> bool:
    hashfn = HMAC_ALGS.get(alg)
    if hashfn is None:
        return False
    digest = hmac.new(secret, signing_input, getattr(hashlib, hashfn)).digest()
    return hmac.compare_digest(digest, signature)


def check_x5c_times(key: JwkKey, now: datetime) -> tuple[bool, bool]:
    """→ (expired, not_yet_valid). 인증서가 없으면 (False, False)."""
    if key.x5c_cert is None:
        return False, False
    return key.x5c_not_after <= now, key.x5c_not_before > now


def utc(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)
