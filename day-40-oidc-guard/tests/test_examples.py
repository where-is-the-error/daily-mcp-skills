"""예제 before → after — 파일 구성과 판정·검증."""

from __future__ import annotations

import json

from oidc_guard import audit as A
from oidc_guard import verify as V
from oidc_guard.model import Bundle, Expected, load_bundle_dir
import testkit as T

FILES = {"openid-configuration.json", "jwks.json", "protected-resource.json", "expected.json",
         "id_token.jwt", "access_token.jwt"}


def test_example_folders_have_expected_files():
    for name in ("before", "after"):
        files = {p.name for p in (T.EXAMPLES / name).iterdir() if p.is_file()}
        assert files == FILES, (name, files)
    assert (T.EXAMPLES / "README.md").exists()


def test_load_bundle_dir_reads_everything():
    for name in ("before", "after"):
        b = Bundle()
        load_bundle_dir(b, T.EXAMPLES / name)
        assert b.discovery is not None and b.jwks is not None and b.protected_resource is not None
        assert [t.label for t in b.tokens] == ["access_token", "id_token"]
        assert {t.kind for t in b.tokens} == {"access_token", "id_token"}
        expected_issuer = json.loads((T.EXAMPLES / name / "expected.json").read_text())["issuer"]
        assert b.expected.now == T.NOW and b.expected.issuer == expected_issuer
        assert b.discovery.source_url == T.DISC_URL


def test_before_audit_and_tokens_rejected():
    b = T.load_example("before")
    r = A.audit_bundle(b)
    assert r.verdict == "hold" and r.score == 0
    assert (r.counts["block"], r.counts["warn"], r.counts["note"], r.counts["hold"]) == (27, 28, 10, 0)
    for entry in b.tokens:
        assert V.verify_token(b, entry).accepted is False
    id_res = V.verify_token(b, b.token("id_token"))
    assert id_res.signature.status == "hmac-cracked"
    acc_res = V.verify_token(b, b.token("access_token"))
    assert acc_res.signature.status == "ok"            # 서명은 맞다 — 나머지가 틀렸다


def test_after_audit_and_tokens_accepted():
    b = T.load_example("after")
    r = A.audit_bundle(b)
    assert (r.score, r.verdict) == (100, "pass")
    assert r.counts == {"block": 0, "warn": 0, "note": 4, "hold": 0}
    for entry in b.tokens:
        res = V.verify_token(b, entry)
        assert res.accepted is True
        assert res.signature.status == "ok" and res.signature.key.kid == "id-2026-01"
    assert b.jwks.keys[0].bits == 2048 and b.jwks.keys[1].crv == "P-256"
    assert not any(k.private_members for k in b.jwks.keys)


def test_after_jwks_is_public_only():
    doc = json.loads((T.EXAMPLES / "after" / "jwks.json").read_text())
    for key in doc["keys"]:
        for member in ("d", "p", "q", "dp", "dq", "qi", "k"):
            assert member not in key
    assert all(k["kty"] in ("RSA", "EC") for k in doc["keys"])


def test_before_jwks_has_real_problems():
    doc = json.loads((T.EXAMPLES / "before" / "jwks.json").read_text())
    kinds = [k.get("kty") for k in doc["keys"]]
    assert "oct" in kinds and "d" in doc["keys"][0]
    assert sum(1 for k in doc["keys"] if k.get("kid") == "id-2026-01") == 2


def test_after_id_token_claims_static():
    tok = (T.EXAMPLES / "after" / "id_token.jwt").read_text().strip()
    from oidc_guard import jwtcodec as J
    p = J.parse_token(tok)
    assert p.payload["exp"] == T.NOW + 3600 and p.payload["iat"] == T.NOW
    assert p.payload["iss"] == T.ISS and p.payload["nonce"] == "n-1" or p.payload["nonce"] == "n-0S6_WzA2Mj"
    assert p.payload["email_verified"] is True
    assert p.header["alg"] == "RS256" and p.header["typ"] == "JWT"


def test_after_access_token_typ_and_scope():
    from oidc_guard import jwtcodec as J
    p = J.parse_token((T.EXAMPLES / "after" / "access_token.jwt").read_text().strip())
    assert p.header["typ"] == "at+jwt" and p.payload["scope"] == "openid profile"
    assert "profile" in p.payload["scope"].split()


def test_expected_json_matches_bundle():
    for name in ("before", "after"):
        data = json.loads((T.EXAMPLES / name / "expected.json").read_text())
        e = Expected.from_dict(data)
        assert e.issuer and e.audiences and e.allowed_algs and e.resource and e.discovery_url
        assert e.now == T.NOW


def test_after_discovery_clean_fields():
    doc = json.loads((T.EXAMPLES / "after" / "openid-configuration.json").read_text())
    assert doc["code_challenge_methods_supported"] == ["S256"]
    assert doc["response_types_supported"] == ["code"]
    assert doc["id_token_signing_alg_values_supported"] == ["RS256", "ES256"]
    assert doc["authorization_response_iss_parameter_supported"] is True
    assert all(v.startswith("https://") for k, v in doc.items() if k.endswith("_endpoint") or k == "jwks_uri")
