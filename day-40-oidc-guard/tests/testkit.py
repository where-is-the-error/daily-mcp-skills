"""테스트 도구 — OIDC 묶음을 빠르게 만들고 재는 도우미."""

from __future__ import annotations

import base64
import copy
import datetime
import hashlib
import hmac
import json
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding as asym_padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.x509.oid import NameOID

from oidc_guard import audit, jwtcodec as J, jwks as JW, model as M, oidc as O
from oidc_guard import verify as V
from oidc_guard.model import Bundle, Expected, TokenEntry

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
NOW = 1797724800                      # 2026-12-20T00:00:00Z
ISS = "https://id.example.test"
DISC_URL = ISS + "/.well-known/openid-configuration"
RESOURCE = "https://mcp.example.test/mcp"
SECRET = "a-strong-random-hmac-secret-0123456789"


class _Del:
    def __repr__(self) -> str:
        return "DEL"


DEL = _Del()


# ---------------------------------------------------------------- keys
RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
RSA_OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
RSA_SMALL = rsa.generate_private_key(public_exponent=65537, key_size=1024)
RSA_E3 = rsa.generate_private_key(public_exponent=3, key_size=2048)
EC256 = ec.generate_private_key(ec.SECP256R1())
EC256_OTHER = ec.generate_private_key(ec.SECP256R1())
EC384 = ec.generate_private_key(ec.SECP384R1())
SECP256K1 = ec.generate_private_key(ec.SECP256K1())
ED = ed25519.Ed25519PrivateKey.generate()


def b64int(n: int) -> str:
    return J.b64url_encode(n.to_bytes((n.bit_length() + 7) // 8, "big"))


def rsa_jwk(priv=None, kid="k1", alg="RS256", use="sig", private=False, **extra) -> dict:
    priv = priv or RSA
    nums = priv.public_key().public_numbers()
    jwk = {"kty": "RSA", "alg": alg, "use": use, "n": b64int(nums.n), "e": b64int(nums.e)}
    if kid is not DEL and kid is not None:
        jwk["kid"] = kid
    if private:
        pn = priv.private_numbers()
        jwk.update({"d": b64int(pn.d), "p": b64int(pn.p), "q": b64int(pn.q),
                    "dp": b64int(pn.dmp1), "dq": b64int(pn.dmq1), "qi": b64int(pn.iqmp)})
    for key, value in extra.items():
        if value is DEL:
            jwk.pop(key, None)
        elif value is not None:
            jwk[key] = value
    return jwk


def ec_jwk(pub=None, kid="k2", alg="ES256", crv="P-256", **extra) -> dict:
    pub = pub or EC256.public_key()
    nums = pub.public_numbers()
    size = {"P-256": 32, "secp256k1": 32, "P-384": 48, "P-521": 66}.get(crv, 32)
    jwk = {"kty": "EC", "crv": crv, "alg": alg, "use": "sig",
           "x": J.b64url_encode(nums.x.to_bytes(size, "big")),
           "y": J.b64url_encode(nums.y.to_bytes(size, "big"))}
    if kid is not DEL and kid is not None:
        jwk["kid"] = kid
    for key, value in extra.items():
        if value is DEL:
            jwk.pop(key, None)
        elif value is not None:
            jwk[key] = value
    return jwk


def okp_jwk(pub=None, kid="k3", alg="EdDSA", crv="Ed25519", **extra) -> dict:
    pub = pub or ED.public_key()
    jwk = {"kty": "OKP", "crv": crv, "kid": kid, "alg": alg, "use": "sig",
           "x": J.b64url_encode(pub.public_bytes_raw())}
    for key, value in extra.items():
        if value is DEL:
            jwk.pop(key, None)
        elif value is not None:
            jwk[key] = value
    return jwk


def oct_jwk(secret: str = "shared-hmac-secret", kid="hmac", alg="HS256") -> dict:
    return {"kty": "oct", "kid": kid, "alg": alg, "use": "sig", "k": J.b64url_encode(secret.encode())}


def sign_rs(priv=None):
    priv = priv or RSA
    return lambda data: priv.sign(data, asym_padding.PKCS1v15(), hashes.SHA256())


def sign_ps(priv=None):
    priv = priv or RSA
    return lambda data: priv.sign(data, asym_padding.PSS(mgf=asym_padding.MGF1(hashes.SHA256()),
                                                         salt_length=32), hashes.SHA256())


def sign_es(priv=None, half: int = 32, hash_cls=hashes.SHA256):
    priv = priv or EC256

    def f(data: bytes) -> bytes:
        der = priv.sign(data, ec.ECDSA(hash_cls()))
        r, s = decode_dss_signature(der)
        return r.to_bytes(half, "big") + s.to_bytes(half, "big")
    return f


def sign_ed(priv=None):
    priv = priv or ED
    return lambda data: priv.sign(data)


def sign_hs(secret: str = SECRET):
    return lambda data: hmac.new(secret.encode(), data, hashlib.sha256).digest()


SIGNERS = {
    "RS256": sign_rs(RSA),
    "PS256": sign_ps(RSA),
    "ES256": sign_es(EC256),
    "ES384": sign_es(EC384, 48, hashes.SHA384),
    "EdDSA": sign_ed(ED),
    "HS256": sign_hs(SECRET),
}


def make_cert_x5c(key, not_before: datetime.datetime, not_after: datetime.datetime, cn: str = "id.example.test") -> str:
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(not_before).not_valid_after(not_after)
            .sign(key, hashes.SHA256()))
    return base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()


EXPIRED_X5C = make_cert_x5c(RSA_OTHER, datetime.datetime(2019, 1, 1, tzinfo=datetime.timezone.utc),
                            datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc))
FUTURE_X5C = make_cert_x5c(RSA_OTHER, datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc),
                           datetime.datetime(2031, 1, 1, tzinfo=datetime.timezone.utc))
VALID_X5C = make_cert_x5c(RSA, datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc),
                          datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc))
VALID_OTHER_X5C = make_cert_x5c(RSA_OTHER, datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc),
                                datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc))


# ---------------------------------------------------------------- clean documents
CLEAN_DISCOVERY = {
    "issuer": ISS,
    "authorization_endpoint": ISS + "/authorize",
    "token_endpoint": ISS + "/token",
    "userinfo_endpoint": ISS + "/userinfo",
    "jwks_uri": ISS + "/.well-known/jwks.json",
    "revocation_endpoint": ISS + "/revoke",
    "introspection_endpoint": ISS + "/introspect",
    "end_session_endpoint": ISS + "/logout",
    "code_challenge_methods_supported": ["S256"],
    "response_types_supported": ["code"],
    "grant_types_supported": ["authorization_code", "refresh_token"],
    "id_token_signing_alg_values_supported": ["RS256", "ES256"],
    "subject_types_supported": ["public", "pairwise"],
    "scopes_supported": ["openid", "profile", "email", "offline_access"],
    "claims_supported": ["sub", "iss", "aud", "exp", "iat", "nbf", "nonce"],
    "token_endpoint_auth_methods_supported": ["client_secret_basic", "private_key_jwt"],
    "authorization_response_iss_parameter_supported": True,
}

CLEAN_PR = {
    "resource": RESOURCE,
    "authorization_servers": [ISS],
    "bearer_methods_supported": ["header"],
    "scopes_supported": ["openid", "profile"],
}


def clean_jwk_list() -> list[dict]:
    return [rsa_jwk(RSA, kid="k1", alg="RS256"), ec_jwk(EC256.public_key(), kid="k2", alg="ES256")]


def valid_id_payload(**over) -> dict:
    payload = {"iss": ISS, "sub": "user-42", "aud": ["client-1"], "exp": NOW + 3600, "iat": NOW, "nbf": NOW,
               "nonce": "n-1", "azp": "client-1", "jti": "id-1", "email": "minji@example.test",
               "email_verified": True}
    for key, value in over.items():
        if value is DEL:
            payload.pop(key, None)
        else:
            payload[key] = value
    return payload


def valid_access_payload(**over) -> dict:
    payload = {"iss": ISS, "sub": "user-42", "aud": ["https://api.example.test"], "exp": NOW + 900,
               "iat": NOW, "nbf": NOW, "scope": "openid profile", "jti": "at-1"}
    for key, value in over.items():
        if value is DEL:
            payload.pop(key, None)
        else:
            payload[key] = value
    return payload


def apply_over(obj: dict, over: dict | None) -> dict:
    if not over:
        return obj
    out = dict(obj)
    for key, value in over.items():
        if value is DEL:
            out.pop(key, None)
        else:
            out[key] = value
    return out


def encode(header: dict, payload: dict, signer=None, alg: str | None = None) -> str:
    alg = alg or header.get("alg", "RS256")
    if alg == "none":
        return J.encode_unsigned(header, payload)
    return J.encode_token(header, payload, signer or SIGNERS.get(alg, SIGNERS["RS256"]))


def make_bundle(
    *, disc_over: dict | None = None, disc_raw=None, discovery_source=..., skip_discovery: bool = False,
    jwks_keys: list | None = None, jwks_raw=None, skip_jwks: bool = False,
    pr_over: dict | None = None, pr_raw=None, skip_pr: bool = False,
    exp_over: dict | None = None, expected: Expected | None = None,
    id_header_over: dict | None = None, id_payload_over: dict | None = None, id_alg: str | None = None,
    id_signer=None, id_raw: str | None = None, skip_id: bool = False,
    acc_header_over: dict | None = None, acc_payload_over: dict | None = None, acc_alg: str | None = None,
    acc_signer=None, acc_raw: str | None = None, skip_acc: bool = False,
    raw_tokens: list[tuple[str, str, str]] | None = None,
    wordlist: list[str] | None = None,
) -> Bundle:
    b = Bundle()
    exp = expected or Expected(
        issuer=ISS, audiences=["client-1", "https://api.example.test"], client_id="client-1",
        allowed_algs=["RS256", "ES256", "EdDSA", "PS256"], max_lifetime_s=86400, leeway_s=60, now=NOW,
        nonce="n-1", required_scopes=["profile"], resource=RESOURCE, discovery_url=DISC_URL,
    )
    if exp_over:
        for key, value in exp_over.items():
            if key == "audience":
                exp.audiences = [value] if isinstance(value, str) else list(value)
            else:
                setattr(exp, key, value)
    b.expected = exp

    if not skip_discovery:
        if disc_raw is not None:
            b.discovery = O.DiscoveryDoc(raw=disc_raw, source_url=None)
        else:
            raw = apply_over(copy.deepcopy(CLEAN_DISCOVERY), disc_over)
            source = DISC_URL if discovery_source is ... else (discovery_source or None)
            b.discovery = O.DiscoveryDoc(raw=raw, source_url=source)
            b.discovery_source = source
            b.files["discovery"] = json.dumps(raw, ensure_ascii=False, indent=2)
    if not skip_jwks:
        if jwks_raw is not None:
            b.jwks = JW.parse_jwks(jwks_raw)
        else:
            keys = copy.deepcopy(jwks_keys) if jwks_keys is not None else clean_jwk_list()
            b.jwks = JW.parse_jwks({"keys": keys})
            b.files["jwks"] = json.dumps({"keys": keys}, ensure_ascii=False, indent=2)
    if not skip_pr:
        if pr_raw is not None:
            b.protected_resource = O.ProtectedResource(raw=pr_raw)
        else:
            b.protected_resource = O.ProtectedResource(raw=apply_over(copy.deepcopy(CLEAN_PR), pr_over))
    if wordlist is not None:
        b.wordlist = wordlist

    if raw_tokens is not None:
        for label, raw, kind in raw_tokens:
            entry = TokenEntry(label=label, raw=raw, kind=kind, parsed=J.parse_token(raw))
            b.tokens.append(entry)
        return b

    if not skip_id:
        if id_raw is not None:
            raw = id_raw
        else:
            hdr = apply_over({"alg": "RS256", "typ": "JWT", "kid": "k1"}, id_header_over)
            if id_alg:
                hdr["alg"] = id_alg
            payload = valid_id_payload(**(id_payload_over or {}))
            raw = encode(hdr, payload, id_signer, hdr.get("alg"))
        b.tokens.append(TokenEntry(label="id_token", raw=raw, kind="id_token", parsed=J.parse_token(raw)))
    if not skip_acc:
        if acc_raw is not None:
            raw = acc_raw
        else:
            hdr = apply_over({"alg": "RS256", "typ": "at+jwt", "kid": "k1"}, acc_header_over)
            if acc_alg:
                hdr["alg"] = acc_alg
            payload = valid_access_payload(**(acc_payload_over or {}))
            raw = encode(hdr, payload, acc_signer, hdr.get("alg"))
        b.tokens.append(TokenEntry(label="access_token", raw=raw, kind="access_token", parsed=J.parse_token(raw)))
    return b


def audit_of(bundle: Bundle) -> audit.AuditResult:
    return audit.audit_bundle(bundle)


def rules_hit(bundle: Bundle) -> set[str]:
    return audit_of(bundle).rules_hit


def findings_for(bundle: Bundle, rule_id: str) -> list[audit.Finding]:
    return [f for f in audit_of(bundle).findings if f.rule == rule_id]


def clean_bundle() -> Bundle:
    return make_bundle()


def load_example(name: str) -> Bundle:
    b = Bundle()
    M.load_bundle_dir(b, EXAMPLES / name)
    return b
