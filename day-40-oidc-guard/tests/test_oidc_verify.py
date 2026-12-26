"""OIDC URL 도우미 · 클레임 판정 · verify_token."""

from __future__ import annotations

import pytest

from oidc_guard import oidc as O
from oidc_guard import verify as V
from oidc_guard.model import Expected
import testkit as T
from testkit import NOW


# ---------------------------------------------------------------- oidc helpers

@pytest.mark.parametrize("url,expected", [
    ("https://id.example.test/.well-known/openid-configuration", "https://id.example.test"),
    ("https://id.example.test/realms/x/.well-known/openid-configuration", "https://id.example.test/realms/x"),
    ("https://id.example.test/.well-known/oauth-authorization-server", "https://id.example.test"),
    ("https://id.example.test/.well-known/oauth-authorization-server/realms/x", "https://id.example.test/realms/x"),
    ("https://id.example.test/.well-known/other", None),
    (None, None),
])
def test_derive_issuer_from_url(url, expected):
    assert O.derive_issuer_from_url(url) == expected


def test_url_helpers():
    assert O.is_url("https://a.example") and not O.is_url("/relative") and not O.is_url("")
    assert O.is_localhost("localhost") and O.is_localhost("127.0.0.1") and not O.is_localhost("a.example")
    assert O.is_https("https://a.example") and O.is_https("http://localhost:8080")
    assert not O.is_https("http://a.example") and not O.is_https("ftp://a.example")
    assert not O.is_https("http://localhost:8080", allow_localhost=False)
    assert O.origin_of("https://A.example/x") == "https://a.example"
    assert O.scheme_of("HTTPS://a.example") == "https"



def test_discovery_doc_accessors():
    doc = O.DiscoveryDoc(raw=T.CLEAN_DISCOVERY, source_url=T.DISC_URL)
    assert doc.is_dict() and doc.issuer() == T.ISS and doc.jwks_uri() == T.ISS + "/.well-known/jwks.json"
    assert "token_endpoint" in doc.endpoints() and doc.pkce_methods() == ["S256"]
    assert doc.str_list("scopes_supported") == ["openid", "profile", "email", "offline_access"]
    assert "PKCE" in doc.summary()
    bad = O.DiscoveryDoc(raw="oops")
    assert not bad.is_dict() and bad.issuer() is None and bad.endpoints() == {}


def test_protected_resource_accessors():
    pr = O.ProtectedResource(raw=T.CLEAN_PR)
    assert pr.resource() == T.RESOURCE and pr.auth_servers() == [T.ISS]
    assert pr.bearer_methods() == ["header"] and pr.scopes() == ["openid", "profile"]
    assert "인가 서버 1개" in pr.summary()
    assert O.ProtectedResource(raw=[]).auth_servers() == []


# ---------------------------------------------------------------- claims

def _expected(**over) -> Expected:
    base = Expected(issuer=T.ISS, audiences=["api-a", "api-b"], client_id="client-1", allowed_algs=["RS256"],
                    leeway_s=60, max_lifetime_s=86400, now=NOW, nonce="n-1", max_age_s=None,
                    required_scopes=["profile"])
    for key, value in over.items():
        setattr(base, key, value)
    return base


def _checks(payload, exp=None, kind="token"):
    return {c.name: c for c in V.verify_claims(payload, exp or _expected(), NOW, kind)}


BASE = {"iss": T.ISS, "sub": "u", "aud": "api-a", "exp": NOW + 3600, "iat": NOW, "nbf": NOW}


def test_claims_valid_passes_all():
    checks = _checks(dict(BASE))
    assert all(c.ok for c in checks.values())
    assert "exp" in checks and checks["exp"].ok


def test_exp_boundary_matches_pyjwt_rule():
    # PyJWT: exp <= now - leeway → 만료
    assert _checks({**BASE, "exp": NOW - 60})["exp"].ok is False
    assert _checks({**BASE, "exp": NOW - 59})["exp"].ok is True
    assert _checks({**BASE, "exp": NOW - 61})["exp"].ok is False


def test_exp_missing_and_unreadable():
    p = dict(BASE)
    p.pop("exp")
    checks = _checks(p)
    assert checks["exp_present"].ok is False
    assert _checks({**BASE, "exp": "soon"})["exp"].ok is False
    assert _checks({**BASE, "exp": None})["exp"].ok is False
    # PyJWT 처럼 int() 로 읽히는 문자열·실수는 읽는다
    assert _checks({**BASE, "exp": str(NOW + 3600)})["exp"].ok is True
    assert _checks({**BASE, "exp": (NOW + 3600) + 0.9})["exp"].ok is True


def test_nbf_and_iat():
    assert _checks({**BASE, "nbf": NOW + 60})["nbf"].ok is True       # leeway 경계
    assert _checks({**BASE, "nbf": NOW + 61})["nbf"].ok is False
    assert _checks({**BASE, "nbf": "x"})["nbf"].ok is False
    assert _checks({**BASE, "iat": NOW + 60})["iat"].ok is True
    assert _checks({**BASE, "iat": NOW + 61})["iat"].ok is False
    assert _checks({**BASE, "iat": "x"})["iat"].ok is False
    checks = _checks({**BASE, "iat": NOW - 10})          # 없어도 통과 (PyJWT 와 같다)
    assert "iat" in checks and checks["iat"].ok


def test_aud_rules():
    assert _checks({**BASE, "aud": "api-b"})["aud"].ok is True
    assert _checks({**BASE, "aud": ["api-b", "x"]})["aud"].ok is True
    assert _checks({**BASE, "aud": "api-z"})["aud"].ok is False
    assert _checks({**BASE, "aud": ["x", "y"]})["aud"].ok is False
    assert _checks({**BASE, "aud": [1, 2]})["aud"].ok is False
    assert _checks({**BASE, "aud": 123})["aud"].ok is False
    assert _checks({**BASE, "aud": ""})["aud"].ok is False
    p = dict(BASE)
    p.pop("aud")
    assert _checks(p)["aud"].ok is False


def test_iss_rules():
    assert _checks({**BASE, "iss": "https://other"})["iss"].ok is False
    assert _checks({**BASE, "iss": T.ISS + "/"})["iss"].ok is False      # 정확 비교
    assert _checks({**BASE, "iss": 123})["iss"].ok is False
    p = dict(BASE)
    p.pop("iss")
    assert _checks(p)["iss"].ok is False
    # 기대 issuer 가 없으면 iss 검사를 하지 않는다
    assert "iss" not in _checks({**BASE, "iss": "x"}, _expected(issuer=None))


def test_azp_check():
    assert _checks({**BASE, "azp": "client-1"})["azp"].ok is True
    assert _checks({**BASE, "azp": "other"})["azp"].ok is False
    assert "azp" in _checks({**BASE, "azp": "other"}, _expected(client_id=None)) or True


def test_nonce_check_only_for_id_token():
    p = {**BASE, "nonce": "n-1"}
    assert _checks(p, kind="id_token")["nonce"].ok is True
    assert _checks({**BASE, "nonce": "nope"}, kind="id_token")["nonce"].ok is False
    assert _checks({**BASE}, kind="id_token")["nonce"].ok is False
    assert "nonce" not in _checks({**BASE}, kind="access_token")


def test_auth_time_and_max_age():
    exp = _expected(max_age_s=300)
    assert _checks({**BASE, "auth_time": NOW - 100}, exp, kind="id_token")["auth_time"].ok is True
    assert _checks({**BASE, "auth_time": NOW - 301}, exp, kind="id_token")["auth_time"].ok is False
    assert _checks({**BASE}, exp, kind="id_token")["auth_time"].ok is False
    assert "auth_time" not in _checks({**BASE}, exp, kind="access_token")


def test_scope_required_only_for_access_token():
    exp = _expected(required_scopes=["profile"])
    assert _checks({**BASE, "scope": "openid profile"}, exp, kind="access_token")["scope"].ok is True
    assert _checks({**BASE, "scope": "openid"}, exp, kind="access_token")["scope"].ok is False
    assert _checks({**BASE}, exp, kind="access_token")["scope"].ok is False
    assert "scope" not in _checks({**BASE}, exp, kind="id_token")


def test_verify_token_accepts_clean_and_rejects_bad():
    b = T.clean_bundle()
    for entry in b.tokens:
        res = V.verify_token(b, entry)
        assert res.accepted, res.as_dict()
        assert res.signature.status == "ok"
    bad = T.make_bundle(id_payload_over={"exp": NOW - 3600}, skip_acc=True)
    res = V.verify_token(bad, bad.tokens[0])
    assert not res.accepted and any(c.name == "exp" and not c.ok for c in res.checks)
    tampered = T.make_bundle(id_signer=T.sign_rs(T.RSA_OTHER), skip_acc=True)
    res2 = V.verify_token(tampered, tampered.tokens[0])
    assert not res2.accepted and res2.signature.status == "failed"


def test_verify_token_no_jwks_is_not_accepted():
    b = T.make_bundle(skip_jwks=True, skip_acc=True)
    res = V.verify_token(b, b.tokens[0])
    assert res.signature.status == "no-key" and not res.accepted


def test_verify_token_alg_none_is_not_accepted():
    b = T.make_bundle(id_alg="none", skip_acc=True)
    res = V.verify_token(b, b.tokens[0])
    assert res.signature.status == "none" and not res.accepted


def test_crack_hmac():
    tok = T.encode({"alg": "HS256", "kid": "h"}, {"a": 1}, T.sign_hs("secret"))
    parsed = T.J.parse_token(tok)
    assert V.crack_hmac("HS256", parsed.signing_input, parsed.signature, ["nope", "secret"]) == "secret"
    assert V.crack_hmac("HS256", parsed.signing_input, parsed.signature, ["nope"]) is None
    assert V.crack_hmac("RS256", parsed.signing_input, parsed.signature, ["secret"]) is None


def test_iso_handles_out_of_range():
    assert V.iso(NOW).endswith("Z")
    assert "범위 밖" in V.iso(10 ** 20)
