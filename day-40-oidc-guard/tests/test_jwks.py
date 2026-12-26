"""JWKS 읽기·키 고르기·서명 확인."""

from __future__ import annotations

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

from oidc_guard import jwks as JW
from oidc_guard import jwtcodec as J
import testkit as T


def _jwks(keys):
    return JW.parse_jwks({"keys": keys})


def test_parse_rsa_key_fields():
    s = _jwks([T.rsa_jwk(T.RSA, kid="k1", alg="RS256")])
    k = s.keys[0]
    assert k.kty == "RSA" and k.bits == 2048 and k.exponent == 65537
    assert k.kid == "k1" and k.alg == "RS256" and k.use == "sig"
    assert k.public_key is not None and k.params_error is None
    assert k.thumbprint and len(k.thumbprint) == 43


def test_parse_rsa_small_and_weak_exponent():
    small = _jwks([T.rsa_jwk(T.RSA_SMALL, kid="s")]).keys[0]
    assert small.bits == 1024
    e3 = _jwks([T.rsa_jwk(T.RSA_E3, kid="e")]).keys[0]
    assert e3.exponent == 3


def test_parse_ec_key_fields():
    for priv, crv, alg, bits in ((T.EC256, "P-256", "ES256", 256), (T.EC384, "P-384", "ES384", 384)):
        k = _jwks([T.ec_jwk(priv.public_key(), kid="ec", alg=alg, crv=crv)]).keys[0]
        assert k.kty == "EC" and k.crv == crv and k.bits == bits and k.public_key is not None


def test_parse_secp256k1_key():
    k = _jwks([T.ec_jwk(T.SECP256K1.public_key(), kid="ec", crv="secp256k1")]).keys[0]
    assert k.crv == "secp256k1" and k.public_key is not None and k.params_error is None


def test_parse_okp_ed25519_and_x25519():
    k = _jwks([T.okp_jwk()]).keys[0]
    assert k.kty == "OKP" and k.crv == "Ed25519" and k.bits == 256 and k.public_key is not None
    x = base64.urlsafe_b64encode(b"\x01" * 32).rstrip(b"=").decode()
    k2 = _jwks([{"kty": "OKP", "crv": "X25519", "kid": "x", "x": x}]).keys[0]
    assert k2.params_error is None and k2.bits == 256


def test_parse_oct_key_never_reads_secret():
    k = _jwks([T.oct_jwk("my-secret")]).keys[0]
    assert k.kty == "oct" and k.public_key is None
    assert "my-secret" not in json.dumps(k.summary())


def test_private_material_names_only():
    k = _jwks([T.rsa_jwk(T.RSA, kid="k1", private=True)]).keys[0]
    assert k.private_members == ["d", "p", "q", "dp", "dq", "qi"]
    # 개인키 값이 요약·label 에 새지 않는다
    assert "d" not in k.label().split()[-1]


def test_params_missing():
    k = _jwks([{"kty": "RSA", "kid": "a", "e": "AQAB"}]).keys[0]
    assert k.params_error and k.public_key is None
    k2 = _jwks([{"kty": "EC", "kid": "a", "crv": "P-256", "x": "AA"}]).keys[0]
    assert k2.params_error
    k3 = _jwks([{"kty": "EC", "kid": "a", "crv": "P-999", "x": "AA", "y": "AA"}]).keys[0]
    assert "모르는 EC 곡선" in k3.params_error


def test_kid_kinds():
    assert _jwks([T.rsa_jwk(T.RSA, kid=None)]).keys[0].kid_kind == "missing"
    assert _jwks([T.rsa_jwk(T.RSA, kid="k1")]).keys[0].kid_kind == "string"
    assert _jwks([T.rsa_jwk(T.RSA, kid=5)]).keys[0].kid_kind == "invalid"


def test_jwks_errors():
    assert JW.parse_jwks([1]).error == "jwks-not-object"
    assert JW.parse_jwks({"keys": "x"}).error == "jwks-keys-not-array"
    assert JW.parse_jwks({"keys": []}).error == "jwks-empty"
    assert JW.parse_jwks({}).error == "jwks-empty"


def test_non_object_key_entry():
    s = _jwks(["x", T.rsa_jwk(T.RSA, kid="k1")])
    assert s.keys[0].params_error == "객체가 아니다" and s.keys[1].public_key is not None


def test_x5c_valid_cert_matches_key():
    k = _jwks([T.rsa_jwk(T.RSA, kid="k1", x5c=[T.VALID_X5C])]).keys[0]
    assert k.x5c_cert is not None and k.x5c_error is None
    assert k.x5c_key_matches is True
    expired, not_yet = JW.check_x5c_times(k, JW.utc(T.NOW))
    assert (expired, not_yet) == (False, False)


def test_x5c_expired_future_mismatch_invalid():
    exp = _jwks([T.rsa_jwk(T.RSA, kid="k1", x5c=[T.EXPIRED_X5C])]).keys[0]
    expired, not_yet = JW.check_x5c_times(exp, JW.utc(T.NOW))
    assert expired is True and not_yet is False
    fut = _jwks([T.rsa_jwk(T.RSA, kid="k1", x5c=[T.FUTURE_X5C])]).keys[0]
    assert JW.check_x5c_times(fut, JW.utc(T.NOW))[1] is True
    mis = _jwks([T.rsa_jwk(T.RSA, kid="k1", x5c=[T.VALID_OTHER_X5C])]).keys[0]
    assert mis.x5c_key_matches is False
    bad = _jwks([T.rsa_jwk(T.RSA, kid="k1", x5c=["!!!bad"])]).keys[0]
    assert bad.x5c_error and bad.x5c_cert is None


def test_select_keys_by_kid_and_alg():
    s = _jwks([T.rsa_jwk(T.RSA, kid="k1"), T.ec_jwk(T.EC256.public_key(), kid="k2"),
               T.rsa_jwk(T.RSA_OTHER, kid="k3")])
    assert [k.kid for k in JW.select_keys(s, {"alg": "RS256", "kid": "k3"})[0]] == ["k3"]
    assert JW.select_keys(s, {"alg": "RS256", "kid": "nope"}) == ([], "kid-not-found")
    cands, why = JW.select_keys(s, {"alg": "ES256"})
    assert why == "alg" and [k.kid for k in cands] == ["k2"]
    cands, _ = JW.select_keys(s, {"alg": "RS256"})
    assert [k.kid for k in cands] == ["k1", "k3"]


def test_select_keys_falls_back_to_enc_key():
    s = _jwks([T.rsa_jwk(T.RSA, kid="k1", use="enc"), T.ec_jwk(T.EC256.public_key(), kid="k2")])
    cands, _ = JW.select_keys(s, {"alg": "RS256", "kid": "k1"})
    assert [k.kid for k in cands] == ["k1"]


def test_select_keys_hmac_uses_oct():
    s = _jwks([T.oct_jwk(), T.rsa_jwk(T.RSA, kid="k1")])
    cands, _ = JW.select_keys(s, {"alg": "HS256"})
    assert len(cands) == 1 and cands[0].kty == "oct"


@pytest.mark.parametrize("alg", ["RS256", "PS256", "ES256", "EdDSA"])
def test_verify_valid_and_tampered(alg):
    if alg == "EdDSA":
        jwk, signer = T.okp_jwk(), T.sign_ed()
    elif alg == "ES256":
        jwk, signer = T.ec_jwk(T.EC256.public_key()), T.sign_es()
    else:
        jwk, signer = T.rsa_jwk(T.RSA, alg=alg), T.SIGNERS[alg]
    key = JW.parse_key(0, jwk)
    tok = J.encode_token({"alg": alg, "kid": jwk["kid"]}, {"sub": "u"}, signer)
    parsed = J.parse_token(tok)
    ok, reason = JW.verify_signature_jwk(key, alg, parsed.signing_input, parsed.signature)
    assert ok, reason
    bad_sig = bytes([parsed.signature[0] ^ 0xFF]) + parsed.signature[1:]
    ok2, _ = JW.verify_signature_jwk(key, alg, parsed.signing_input, bad_sig)
    assert not ok2
    ok3, _ = JW.verify_signature_jwk(key, alg, parsed.signing_input + b"x", parsed.signature)
    assert not ok3


def test_verify_es384_with_p384():
    jwk = T.ec_jwk(T.EC384.public_key(), kid="k", alg="ES384", crv="P-384")
    key = JW.parse_key(0, jwk)
    tok = J.encode_token({"alg": "ES384", "kid": "k"}, {"sub": "u"}, T.sign_es(T.EC384, 48, T.hashes.SHA384))
    parsed = J.parse_token(tok)
    assert JW.verify_signature_jwk(key, "ES384", parsed.signing_input, parsed.signature)[0] is True


def test_verify_wrong_key_fails():
    key = JW.parse_key(0, T.rsa_jwk(T.RSA_OTHER, kid="k1"))
    tok = J.encode_token({"alg": "RS256", "kid": "k1"}, {"sub": "u"}, T.sign_rs(T.RSA))
    parsed = J.parse_token(tok)
    assert JW.verify_signature_jwk(key, "RS256", parsed.signing_input, parsed.signature)[0] is False


def test_verify_kind_mismatch_and_unsupported():
    key = JW.parse_key(0, T.rsa_jwk(T.RSA, kid="k1"))
    assert JW.verify_signature_jwk(key, "ES256", b"a.b", b"x" * 64)[0] is False
    assert JW.verify_signature_jwk(key, "RS999", b"a.b", b"x")[0] is False
    assert JW.verify_signature_jwk(key, "none", b"a.b", b"")[0] is False
    assert JW.verify_signature_jwk(key, "HS256", b"a.b", b"x")[0] is False


def test_verify_ec_signature_wrong_length():
    key = JW.parse_key(0, T.ec_jwk(T.EC256.public_key()))
    ok, reason = JW.verify_signature_jwk(key, "ES256", b"a.b", b"short")
    assert not ok and "길이" in reason


def test_hmac_verify():
    tok = J.encode_token({"alg": "HS256"}, {"a": 1}, T.sign_hs("pw"))
    parsed = J.parse_token(tok)
    assert JW.verify_hmac("HS256", parsed.signing_input, parsed.signature, b"pw") is True
    assert JW.verify_hmac("HS256", parsed.signing_input, parsed.signature, b"nope") is False
    assert JW.verify_hmac("HS999", parsed.signing_input, parsed.signature, b"pw") is False


def test_thumbprint_same_material_same_value():
    a = JW.parse_key(0, T.rsa_jwk(T.RSA, kid="a"))
    b = JW.parse_key(1, T.rsa_jwk(T.RSA, kid="b"))
    c = JW.parse_key(2, T.rsa_jwk(T.RSA_OTHER, kid="c"))
    assert a.thumbprint == b.thumbprint != c.thumbprint


def test_summary_and_label():
    s = _jwks([T.rsa_jwk(T.RSA, kid="k1"), T.ec_jwk()])
    assert "키 2개" in s.summary() and "RSA 1" in s.summary()
    assert "kid='k1'" in s.keys[0].summary() and "k1" in s.keys[0].label()
