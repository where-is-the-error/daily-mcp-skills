"""규칙 배터리 — 규칙 180종 전부가 최소 한 번은 실제로 걸리는지 1:1 로 확인한다."""

from __future__ import annotations

import pytest

import testkit as T
from oidc_guard import jwtcodec as J
from oidc_guard.model import Expected
from oidc_guard.rules import RULES
from testkit import DEL, NOW

ISS = T.ISS


def _dup_header_token() -> str:
    import json
    h = J.b64url_encode(b'{"alg":"RS256","alg":"RS256","typ":"JWT","kid":"k1"}')
    p = J.b64url_encode(json.dumps(T.valid_id_payload(), separators=(",", ":")).encode())
    sig = T.SIGNERS["RS256"](f"{h}.{p}".encode())
    return f"{h}.{p}.{J.b64url_encode(sig)}"


def _token_with(header=None, payload=None, alg="RS256", signer=None) -> str:
    hdr = {"alg": alg, "typ": "JWT", "kid": "k1"}
    if header:
        hdr.update(header)
    return T.encode(hdr, payload or T.valid_id_payload(), signer, alg)


def _pad_token() -> str:
    tok = _token_with()
    h, p, s = tok.split(".")
    return f"{h}=.{p}.{s}"


def _raw_token(raw: str) -> T.Bundle:
    return T.make_bundle(raw_tokens=[("t", raw, "token")])


CLEAN_TOKEN = None


def _clean_token() -> str:
    global CLEAN_TOKEN
    if CLEAN_TOKEN is None:
        CLEAN_TOKEN = _token_with()
    return CLEAN_TOKEN


TRIGGERS = {
    # ---------------------------------------------------------------- parse 13
    "parse-empty": lambda: _raw_token(""),
    "parse-token-format": lambda: _raw_token("abc.def"),
    "parse-jwe-encrypted": lambda: _raw_token("aaaa.bbbb.cccc.dddd.eeee"),
    "parse-bearer-prefix": lambda: _raw_token("Bearer " + _clean_token()),
    "parse-whitespace": lambda: _raw_token(_clean_token() + " \n"),
    "parse-non-ascii": lambda: _raw_token(_clean_token().replace(".", "\u00a0.", 1)),
    "parse-b64url-invalid": lambda: _raw_token("a+b.c.d"),
    "parse-b64url-padding": lambda: _raw_token(_pad_token()),
    "parse-json-invalid": lambda: _raw_token(f"{J.b64url_encode(b'not json')}.{_clean_token().split('.')[1]}.AAAA"),
    "parse-json-duplicate-key": lambda: _raw_token(_dup_header_token()),
    "parse-json-not-object": lambda: _raw_token(f"{J.b64url_encode(b'[1,2]')}.{_clean_token().split('.')[1]}.AAAA"),
    "parse-signature-empty": lambda: _raw_token(".".join(_clean_token().split(".")[:2]) + "."),
    "parse-segment-too-large": lambda: T.make_bundle(id_payload_over={"pad": "x" * 9000}, skip_acc=True),

    # --------------------------------------------------------------- header 21
    "hdr-alg-missing": lambda: T.make_bundle(id_header_over={"alg": DEL}, skip_acc=True),
    "hdr-alg-not-string": lambda: T.make_bundle(id_header_over={"alg": 123}, skip_acc=True),
    "hdr-alg-none": lambda: T.make_bundle(id_alg="none", id_header_over={"kid": "k1"}, skip_acc=True),
    "hdr-alg-unknown": lambda: T.make_bundle(id_alg="RS999", skip_acc=True),
    "hdr-alg-hs-symmetric": lambda: T.make_bundle(id_alg="HS256", id_header_over={"kid": None},
                                                   id_payload_over={"nonce": "n-1"}, skip_acc=True),
    "hdr-alg-hs-with-asymmetric-jwks": lambda: T.make_bundle(id_alg="HS256", skip_acc=True),
    "hdr-alg-key-mismatch": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", alg="PS256"), T.ec_jwk(T.EC256.public_key())], skip_acc=True),
    "hdr-typ-missing": lambda: T.make_bundle(id_header_over={"typ": DEL}, skip_acc=True),
    "hdr-typ-unexpected": lambda: T.make_bundle(id_header_over={"typ": "XML"}, skip_acc=True),
    "hdr-typ-access-token": lambda: T.make_bundle(skip_id=True),
    "hdr-kid-missing": lambda: T.make_bundle(id_header_over={"kid": DEL}, id_alg="RS256", skip_acc=True),
    "hdr-kid-not-string": lambda: T.make_bundle(id_header_over={"kid": 123}, skip_acc=True),
    "hdr-kid-path-injection": lambda: T.make_bundle(id_header_over={"kid": "../../etc/passwd"}, skip_acc=True),
    "hdr-kid-not-in-jwks": lambda: T.make_bundle(id_header_over={"kid": "nope"}, skip_acc=True),
    "hdr-jku-present": lambda: T.make_bundle(id_header_over={"jku": "https://evil.example/keys.json"}, skip_acc=True),
    "hdr-x5u-present": lambda: T.make_bundle(id_header_over={"x5u": "https://evil.example/cert.pem"}, skip_acc=True),
    "hdr-jwk-embedded": lambda: T.make_bundle(id_header_over={"jwk": {"kty": "RSA"}}, skip_acc=True),
    "hdr-crit-present": lambda: T.make_bundle(id_header_over={"crit": ["exp"]}, skip_acc=True),
    "hdr-b64-false": lambda: T.make_bundle(id_header_over={"b64": False}, skip_acc=True),
    "hdr-x5c-present": lambda: T.make_bundle(id_header_over={"x5c": ["AAAA"]}, skip_acc=True),
    "hdr-cty-nested": lambda: T.make_bundle(id_header_over={"cty": "JWT"}, skip_acc=True),

    # --------------------------------------------------------------- claims 36
    "claim-exp-missing": lambda: T.make_bundle(id_payload_over={"exp": DEL}, skip_acc=True),
    "claim-exp-type": lambda: T.make_bundle(id_payload_over={"exp": str(NOW + 3600)}, skip_acc=True),
    "claim-exp-expired": lambda: T.make_bundle(id_payload_over={"exp": NOW - 100}, skip_acc=True),
    "claim-exp-in-millis": lambda: T.make_bundle(id_payload_over={"exp": (NOW + 3600) * 1000}, skip_acc=True),
    "claim-lifetime-long": lambda: T.make_bundle(id_payload_over={"exp": NOW + 86400 * 2}, skip_acc=True),
    "claim-iat-missing": lambda: T.make_bundle(id_payload_over={"iat": DEL}, skip_acc=True),
    "claim-iat-type": lambda: T.make_bundle(id_payload_over={"iat": "soon"}, skip_acc=True),
    "claim-iat-future": lambda: T.make_bundle(id_payload_over={"iat": NOW + 3600}, skip_acc=True),
    "claim-iat-after-exp": lambda: T.make_bundle(id_payload_over={"iat": NOW + 7200, "exp": NOW + 3600}, skip_acc=True),
    "claim-nbf-missing": lambda: T.make_bundle(id_payload_over={"nbf": DEL}, skip_acc=True),
    "claim-nbf-type": lambda: T.make_bundle(id_payload_over={"nbf": "soon"}, skip_acc=True),
    "claim-nbf-future": lambda: T.make_bundle(id_payload_over={"nbf": NOW + 3600}, skip_acc=True),
    "claim-nbf-after-exp": lambda: T.make_bundle(id_payload_over={"nbf": NOW + 7200, "exp": NOW + 3600}, skip_acc=True),
    "claim-iss-missing": lambda: T.make_bundle(id_payload_over={"iss": DEL}, skip_acc=True),
    "claim-iss-type": lambda: T.make_bundle(id_payload_over={"iss": 123}, skip_acc=True),
    "claim-iss-mismatch": lambda: T.make_bundle(id_payload_over={"iss": "https://other.example.test"}, skip_acc=True),
    "claim-iss-not-https": lambda: T.make_bundle(
        exp_over={"issuer": "http://id.example.test"}, id_payload_over={"iss": "http://id.example.test"}, skip_acc=True),
    "claim-sub-missing": lambda: T.make_bundle(id_payload_over={"sub": DEL}, skip_acc=True),
    "claim-sub-type": lambda: T.make_bundle(id_payload_over={"sub": 42}, skip_acc=True),
    "claim-sub-too-long": lambda: T.make_bundle(id_payload_over={"sub": "x" * 300}, skip_acc=True),
    "claim-aud-missing": lambda: T.make_bundle(id_payload_over={"aud": DEL}, skip_acc=True),
    "claim-aud-type": lambda: T.make_bundle(id_payload_over={"aud": {"a": 1}}, skip_acc=True),
    "claim-aud-mismatch": lambda: T.make_bundle(id_payload_over={"aud": ["other-client"]}, skip_acc=True),
    "claim-aud-multi-no-azp": lambda: T.make_bundle(
        id_payload_over={"aud": ["client-1", "other-client"], "azp": DEL}, skip_acc=True),
    "claim-azp-mismatch": lambda: T.make_bundle(id_payload_over={"azp": "other-client"}, skip_acc=True),
    "claim-nonce-missing": lambda: T.make_bundle(id_payload_over={"nonce": DEL}, skip_acc=True),
    "claim-nonce-mismatch": lambda: T.make_bundle(id_payload_over={"nonce": "wrong"}, skip_acc=True),
    "claim-jti-missing": lambda: T.make_bundle(id_payload_over={"jti": DEL}, acc_payload_over={"jti": DEL}),
    "claim-auth-time-missing": lambda: T.make_bundle(exp_over={"max_age_s": 300}, skip_acc=True),
    "claim-auth-time-stale": lambda: T.make_bundle(
        exp_over={"max_age_s": 300}, id_payload_over={"auth_time": NOW - 1000}, skip_acc=True),
    "claim-scope-missing": lambda: T.make_bundle(acc_payload_over={"scope": DEL}, skip_id=True),
    "claim-scope-type": lambda: T.make_bundle(acc_payload_over={"scope": ["openid", "profile"]}, skip_id=True),
    "claim-email-unverified": lambda: T.make_bundle(id_payload_over={"email_verified": False}, skip_acc=True),
    "claim-email-verified-type": lambda: T.make_bundle(id_payload_over={"email_verified": "true"}, skip_acc=True),
    "claim-groups-bloated": lambda: T.make_bundle(id_payload_over={"groups": [f"g{i}" for i in range(201)]},
                                                  skip_acc=True),
    "claim-time-out-of-range": lambda: T.make_bundle(id_payload_over={"iat": 100}, skip_acc=True),

    # ------------------------------------------------------------ signature 14
    "sig-verify-ok": lambda: T.make_bundle(),
    "sig-verify-failed": lambda: T.make_bundle(id_signer=T.sign_rs(T.RSA_OTHER), skip_acc=True),
    "sig-no-key": lambda: T.make_bundle(skip_jwks=True, skip_acc=True),
    "sig-alg-not-allowed": lambda: T.make_bundle(exp_over={"allowed_algs": ["ES256"]}, skip_acc=True),
    "sig-alg-unsupported": lambda: T.make_bundle(id_alg="ES256K", skip_acc=True),
    "sig-key-rsa-small": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA_SMALL, kid="k1")], id_signer=T.sign_rs(T.RSA_SMALL), skip_acc=True),
    "sig-key-rsa-exponent-weak": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA_E3, kid="k1")], id_signer=T.sign_rs(T.RSA_E3), skip_acc=True),
    "sig-key-ec-curve-weak": lambda: T.make_bundle(
        jwks_keys=[T.ec_jwk(T.SECP256K1.public_key(), kid="k2", crv="secp256k1")], id_alg="ES256",
        id_header_over={"kid": "k2"}, id_signer=T.sign_es(T.SECP256K1), skip_acc=True),
    "sig-key-use-enc": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", use="enc"), T.ec_jwk(T.EC256.public_key())], skip_acc=True),
    "sig-key-ops-no-verify": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", key_ops=["sign"]), T.ec_jwk(T.EC256.public_key())], skip_acc=True),
    "sig-hmac-cracked": lambda: T.make_bundle(id_alg="HS256", id_signer=T.sign_hs("secret"), skip_acc=True),
    "sig-hmac-no-secret": lambda: T.make_bundle(id_alg="HS256", id_signer=T.sign_hs(T.SECRET), skip_acc=True),
    "sig-hmac-not-in-wordlist": lambda: T.make_bundle(id_alg="HS256", id_signer=T.sign_hs(T.SECRET), skip_acc=True),
    "sig-multiple-candidate-keys": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.rsa_jwk(T.RSA_OTHER, kid="k3")],
        id_header_over={"kid": DEL}, skip_acc=True),

    # ----------------------------------------------------------------- jwks 24
    "jwks-empty": lambda: T.make_bundle(jwks_raw={"keys": []}),
    "jwks-not-object": lambda: T.make_bundle(jwks_raw=[1, 2]),
    "jwks-keys-not-array": lambda: T.make_bundle(jwks_raw={"keys": "x"}),
    "jwks-key-not-object": lambda: T.make_bundle(jwks_keys=["x", T.rsa_jwk(T.RSA, kid="k1")]),
    "jwks-kty-missing": lambda: T.make_bundle(jwks_keys=[{"kid": "a", "n": "AQAB", "e": "AQAB"}, T.ec_jwk()]),
    "jwks-kty-unknown": lambda: T.make_bundle(jwks_keys=[{"kty": "XYZ", "kid": "a"}, T.rsa_jwk(T.RSA, kid="k1")]),
    "jwks-key-symmetric-public": lambda: T.make_bundle(
        jwks_keys=[T.oct_jwk(), T.rsa_jwk(T.RSA, kid="k1")]),
    "jwks-private-material": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", private=True), T.ec_jwk()]),
    "jwks-kid-missing": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.rsa_jwk(T.RSA_OTHER, kid=DEL), T.ec_jwk()]),
    "jwks-kid-duplicate": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.rsa_jwk(T.RSA_OTHER, kid="k1"), T.ec_jwk()]),
    "jwks-kid-path-injection": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="../k1"), T.ec_jwk()]),
    "jwks-key-params-missing": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", n=DEL), T.ec_jwk()]),
    "jwks-key-rsa-small": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA_SMALL, kid="k1"), T.ec_jwk()]),
    "jwks-key-ec-curve-weak": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.ec_jwk(T.SECP256K1.public_key(), kid="k2", crv="secp256k1")]),
    "jwks-key-use-unknown": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", use="sign"), T.ec_jwk()]),
    "jwks-key-alg-unknown": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", alg="FOO256"), T.ec_jwk()]),
    "jwks-key-alg-kty-mismatch": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.ec_jwk(T.EC256.public_key(), kid="k2", alg="RS256")]),
    "jwks-x5c-invalid": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", x5c=["!!!notbase64"]), T.ec_jwk()]),
    "jwks-x5c-expired": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", x5c=[T.EXPIRED_X5C]), T.ec_jwk()]),
    "jwks-x5c-not-yet-valid": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", x5c=[T.FUTURE_X5C]), T.ec_jwk()]),
    "jwks-x5c-key-mismatch": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", x5c=[T.VALID_OTHER_X5C]), T.ec_jwk()]),
    "jwks-no-sig-key": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", use="enc")]),
    "jwks-key-duplicate-material": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.rsa_jwk(T.RSA, kid="k9"), T.ec_jwk()]),
    "jwks-key-ops-unknown": lambda: T.make_bundle(
        jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", key_ops=["verify", "bogus"]), T.ec_jwk()]),

    # ------------------------------------------------------------ discovery 51
    "disc-not-object": lambda: T.make_bundle(disc_raw="oops"),
    "disc-issuer-missing": lambda: T.make_bundle(disc_over={"issuer": DEL}),
    "disc-issuer-not-url": lambda: T.make_bundle(disc_over={"issuer": "not-a-url"}, discovery_source=""),
    "disc-issuer-not-https": lambda: T.make_bundle(disc_over={"issuer": "http://id.example.test"}, discovery_source=""),
    "disc-issuer-localhost": lambda: T.make_bundle(disc_over={"issuer": "http://localhost:8080"},
                                                   discovery_source=""),
    "disc-issuer-mismatch-source": lambda: T.make_bundle(disc_over={"issuer": "https://other.example.test"}),
    "disc-issuer-trailing-slash": lambda: T.make_bundle(disc_over={"issuer": ISS + "/"}, discovery_source=""),
    "disc-issuer-query-fragment": lambda: T.make_bundle(disc_over={"issuer": ISS + "?x=1"}, discovery_source=""),
    "disc-jwks-uri-missing": lambda: T.make_bundle(disc_over={"jwks_uri": DEL}),
    "disc-jwks-uri-not-https": lambda: T.make_bundle(disc_over={"jwks_uri": "http://id.example.test/jwks.json"}),
    "disc-jwks-uri-cross-origin": lambda: T.make_bundle(disc_over={"jwks_uri": "https://cdn.example.test/jwks.json"}),
    "disc-authz-endpoint-missing": lambda: T.make_bundle(disc_over={"authorization_endpoint": DEL}),
    "disc-authz-endpoint-not-https": lambda: T.make_bundle(
        disc_over={"authorization_endpoint": "http://id.example.test/authorize"}),
    "disc-authz-endpoint-cross-origin": lambda: T.make_bundle(
        disc_over={"authorization_endpoint": "https://login.id.example.test/authorize"}),
    "disc-token-endpoint-missing": lambda: T.make_bundle(disc_over={"token_endpoint": DEL}),
    "disc-token-endpoint-not-https": lambda: T.make_bundle(
        disc_over={"token_endpoint": "http://id.example.test/token"}),
    "disc-userinfo-endpoint-not-https": lambda: T.make_bundle(
        disc_over={"userinfo_endpoint": "http://id.example.test/userinfo"}),
    "disc-other-endpoint-not-https": lambda: T.make_bundle(
        disc_over={"par_endpoint": "http://id.example.test/par"}),
    "disc-endpoint-relative": lambda: T.make_bundle(disc_over={"token_endpoint": "/token"}),
    "disc-pkce-missing": lambda: T.make_bundle(disc_over={"code_challenge_methods_supported": DEL}),
    "disc-pkce-no-s256": lambda: T.make_bundle(disc_over={"code_challenge_methods_supported": ["plain"]}),
    "disc-pkce-plain": lambda: T.make_bundle(disc_over={"code_challenge_methods_supported": ["S256", "plain"]}),
    "disc-pkce-foreign-values": lambda: T.make_bundle(
        disc_over={"code_challenge_methods_supported": ["S256", "RS256"]}),
    "disc-response-code-missing": lambda: T.make_bundle(disc_over={"response_types_supported": ["id_token"]}),
    "disc-response-implicit": lambda: T.make_bundle(disc_over={"response_types_supported": ["code", "token"]}),
    "disc-grant-types-missing": lambda: T.make_bundle(disc_over={"grant_types_supported": DEL}),
    "disc-grant-implicit": lambda: T.make_bundle(
        disc_over={"grant_types_supported": ["authorization_code", "implicit"]}),
    "disc-grant-password": lambda: T.make_bundle(
        disc_over={"grant_types_supported": ["authorization_code", "password"]}),
    "disc-idtoken-alg-missing": lambda: T.make_bundle(disc_over={"id_token_signing_alg_values_supported": DEL}),
    "disc-idtoken-alg-none": lambda: T.make_bundle(
        disc_over={"id_token_signing_alg_values_supported": ["RS256", "none"]}),
    "disc-idtoken-alg-hs": lambda: T.make_bundle(
        disc_over={"id_token_signing_alg_values_supported": ["RS256", "HS256"]}),
    "disc-idtoken-alg-unknown": lambda: T.make_bundle(
        disc_over={"id_token_signing_alg_values_supported": ["RS256", "ML-DSA-44"]}),
    "disc-subject-types-missing": lambda: T.make_bundle(disc_over={"subject_types_supported": DEL}),
    "disc-subject-public-only": lambda: T.make_bundle(disc_over={"subject_types_supported": ["public"]}),
    "disc-scopes-missing": lambda: T.make_bundle(disc_over={"scopes_supported": DEL}),
    "disc-scopes-no-openid": lambda: T.make_bundle(disc_over={"scopes_supported": ["profile", "email"]}),
    "disc-scopes-no-offline": lambda: T.make_bundle(disc_over={"scopes_supported": ["openid", "profile", "email"]}),
    "disc-claims-supported-missing": lambda: T.make_bundle(disc_over={"claims_supported": DEL}),
    "disc-token-auth-methods-missing": lambda: T.make_bundle(
        disc_over={"token_endpoint_auth_methods_supported": DEL}),
    "disc-token-auth-none": lambda: T.make_bundle(
        disc_over={"token_endpoint_auth_methods_supported": ["none", "client_secret_basic"]}),
    "disc-token-auth-none-no-pkce": lambda: T.make_bundle(disc_over={
        "token_endpoint_auth_methods_supported": ["none"], "code_challenge_methods_supported": DEL}),
    "disc-token-auth-unknown": lambda: T.make_bundle(
        disc_over={"token_endpoint_auth_methods_supported": ["client_secret_basic", "magic"]}),
    "disc-registration-endpoint-not-https": lambda: T.make_bundle(
        disc_over={"registration_endpoint": "http://id.example.test/register"}),
    "disc-registration-open": lambda: T.make_bundle(
        disc_over={"registration_endpoint": "https://id.example.test/register"}),
    "disc-iss-param-missing": lambda: T.make_bundle(
        disc_over={"authorization_response_iss_parameter_supported": False}),
    "disc-introspection-not-https": lambda: T.make_bundle(
        disc_over={"introspection_endpoint": "http://id.example.test/introspect"}),
    "disc-revocation-not-https": lambda: T.make_bundle(
        disc_over={"revocation_endpoint": "http://id.example.test/revoke"}),
    "disc-end-session-not-https": lambda: T.make_bundle(
        disc_over={"end_session_endpoint": "http://id.example.test/logout"}),
    "disc-frontchannel-not-https": lambda: T.make_bundle(
        disc_over={"frontchannel_logout_uri": "http://id.example.test/frontchannel"}),
    "disc-dpop-supported": lambda: T.make_bundle(disc_over={"dpop_signing_alg_values_supported": ["ES256"]}),
    "disc-mtls-bound": lambda: T.make_bundle(disc_over={"tls_client_certificate_bound_access_tokens": True}),

    # ------------------------------------------------------------------ mcp 9
    "mcp-pr-not-object": lambda: T.make_bundle(pr_raw="oops"),
    "mcp-pr-resource-missing": lambda: T.make_bundle(pr_over={"resource": DEL}),
    "mcp-pr-resource-not-https": lambda: T.make_bundle(pr_over={"resource": "http://mcp.example.test/mcp"}),
    "mcp-pr-resource-mismatch": lambda: T.make_bundle(pr_over={"resource": "https://other.example.test/mcp"}),
    "mcp-pr-auth-servers-missing": lambda: T.make_bundle(pr_over={"authorization_servers": DEL}),
    "mcp-pr-auth-server-not-https": lambda: T.make_bundle(
        pr_over={"authorization_servers": ["http://id.example.test"]}),
    "mcp-pr-auth-server-not-issuer": lambda: T.make_bundle(
        pr_over={"authorization_servers": ["https://other.example.test"]}),
    "mcp-pr-bearer-not-header": lambda: T.make_bundle(pr_over={"bearer_methods_supported": ["query"]}),
    "mcp-pr-scopes-missing": lambda: T.make_bundle(pr_over={"scopes_supported": DEL}),

    # --------------------------------------------------------------- policy 12
    "policy-expected-missing": lambda: T.make_bundle(expected=Expected()),
    "policy-issuer-missing": lambda: T.make_bundle(exp_over={"issuer": None}),
    "policy-issuer-not-https": lambda: T.make_bundle(exp_over={"issuer": "http://id.example.test"}),
    "policy-issuer-trailing-slash": lambda: T.make_bundle(exp_over={"issuer": ISS + "/"}),
    "policy-audience-missing": lambda: T.make_bundle(exp_over={"audiences": []}),
    "policy-allowed-algs-missing": lambda: T.make_bundle(exp_over={"allowed_algs": None}),
    "policy-allowed-algs-weak": lambda: T.make_bundle(
        exp_over={"allowed_algs": ["RS256", "HS256"]}),
    "policy-leeway-large": lambda: T.make_bundle(exp_over={"leeway_s": 600}),
    "policy-leeway-negative": lambda: T.make_bundle(exp_over={"leeway_s": -5}),
    "policy-max-lifetime-long": lambda: T.make_bundle(exp_over={"max_lifetime_s": 200000}),
    "policy-now-missing": lambda: T.make_bundle(exp_over={"now": None}),
    "policy-required-scope-missing": lambda: T.make_bundle(
        acc_payload_over={"scope": "openid"}, skip_id=True),
}


def test_triggers_cover_every_rule_one_to_one():
    missing = sorted(set(RULES) - set(TRIGGERS))
    extra = sorted(set(TRIGGERS) - set(RULES))
    assert missing == [], f"트리거 없는 규칙: {missing}"
    assert extra == [], f"모르는 규칙 트리거: {extra}"
    assert len(TRIGGERS) == len(RULES)


@pytest.mark.parametrize("rule_id", sorted(TRIGGERS))
def test_rule_fires(rule_id):
    bundle = TRIGGERS[rule_id]()
    hit = T.rules_hit(bundle)
    assert rule_id in hit, f"{rule_id} 가 안 걸렸다 — 걸린 것: {sorted(hit)}"


def test_all_rules_fire_union():
    union: set[str] = set()
    for rule_id, build in TRIGGERS.items():
        union |= T.rules_hit(build())
    assert union == set(RULES)


def test_clean_bundle_has_no_block_warn_hold():
    result = T.audit_of(T.clean_bundle())
    assert result.verdict == "pass"
    assert result.score == 100
    assert result.counts["block"] == 0 and result.counts["warn"] == 0 and result.counts["hold"] == 0
    assert result.rules_hit == {"hdr-typ-access-token", "sig-verify-ok"}


def test_severity_weights():
    # 막음 −25 · 주의 −8 · 참고·확인 0, 최소 0
    b = T.make_bundle(id_payload_over={"exp": DEL}, id_payload_over2=None) if False else \
        T.make_bundle(id_payload_over={"exp": DEL}, skip_acc=True)
    r = T.audit_of(b)
    assert r.counts["block"] >= 1
    assert r.score <= 75
    assert r.score == max(0, 100 - 25 * r.counts["block"] - 8 * r.counts["warn"])
    assert r.verdict == "hold"


def test_verdict_warn_only():
    b = T.make_bundle(disc_over={"code_challenge_methods_supported": ["S256", "plain"]}, skip_id=True, skip_acc=True)
    r = T.audit_of(b)
    assert r.counts["block"] == 0 and r.counts["hold"] == 0 and r.counts["warn"] >= 1
    assert r.verdict == "warn"
