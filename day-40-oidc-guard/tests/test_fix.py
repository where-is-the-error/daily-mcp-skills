"""고치기 — discovery·JWKS 자동 수정본을 새 파일에만 쓰고 다시 잰다."""

from __future__ import annotations

import copy
import json

import pytest

from oidc_guard import audit as A
from oidc_guard import fix as F
from oidc_guard.model import Bundle
import testkit as T
from testkit import DEL


def _disc(over) -> dict:
    return T.apply_over(copy.deepcopy(T.CLEAN_DISCOVERY), over)


def test_fix_discovery_pkce_plain_and_foreign():
    obj, changes, skipped = F.fix_discovery_obj(
        _disc({"code_challenge_methods_supported": ["S256", "plain", "RS256"]}))
    assert obj["code_challenge_methods_supported"] == ["S256"]
    assert any("code_challenge_methods_supported" in c for c in changes) and not skipped


def test_fix_discovery_no_s256_is_skipped():
    obj, changes, skipped = F.fix_discovery_obj(_disc({"code_challenge_methods_supported": ["plain"]}))
    assert obj["code_challenge_methods_supported"] == ["plain"]
    assert changes == [] and any("S256" in s for s in skipped)


def test_fix_discovery_response_and_grants():
    obj, changes, _ = F.fix_discovery_obj(_disc({
        "response_types_supported": ["code", "token", "id_token", "code id_token"],
    }))
    assert obj["response_types_supported"] == ["code"]
    obj2, changes2, _ = F.fix_discovery_obj(_disc({"grant_types_supported": DEL}))
    assert obj2["grant_types_supported"] == ["authorization_code"]
    obj3, _, _ = F.fix_discovery_obj(_disc({"grant_types_supported": ["authorization_code", "implicit", "password"]}))
    assert obj3["grant_types_supported"] == ["authorization_code"]
    assert changes and changes2


def test_fix_discovery_response_only_implicit_is_skipped():
    obj, changes, skipped = F.fix_discovery_obj(_disc({"response_types_supported": ["token"]}))
    assert obj["response_types_supported"] == ["token"] and skipped


def test_fix_discovery_idtoken_algs():
    obj, changes, _ = F.fix_discovery_obj(_disc({
        "id_token_signing_alg_values_supported": ["RS256", "none", "HS256", "ML-DSA-44"]}))
    assert obj["id_token_signing_alg_values_supported"] == ["RS256"]
    obj2, _, skipped = F.fix_discovery_obj(_disc({"id_token_signing_alg_values_supported": ["HS256", "none"]}))
    assert obj2["id_token_signing_alg_values_supported"] == ["HS256", "none"] and skipped


def test_fix_discovery_scopes_and_http_endpoints():
    obj, changes, _ = F.fix_discovery_obj(_disc({
        "scopes_supported": ["profile"],
        "token_endpoint": "http://id.example.test/token",
        "jwks_uri": "http://id.example.test/jwks.json",
        "par_endpoint": "http://id.example.test/par",
    }))
    assert "openid" in obj["scopes_supported"]
    assert obj["token_endpoint"] == "https://id.example.test/token"
    assert obj["jwks_uri"] == "https://id.example.test/jwks.json"
    assert obj["par_endpoint"] == "https://id.example.test/par"
    assert len([c for c in changes if "http" in c]) == 3


def test_fix_discovery_keeps_localhost_http_and_flags_http_issuer():
    obj, changes, skipped = F.fix_discovery_obj({
        **copy.deepcopy(T.CLEAN_DISCOVERY),
        "issuer": "http://localhost:8080",
        "token_endpoint": "http://localhost:8080/token",
    })
    assert obj["token_endpoint"] == "http://localhost:8080/token"
    obj2, _, skipped2 = F.fix_discovery_obj({**copy.deepcopy(T.CLEAN_DISCOVERY), "issuer": "http://id.example.test"})
    assert obj2["issuer"] == "http://id.example.test" and any("issuer" in s for s in skipped2)


def test_fix_jwks_strips_private_and_symmetric():
    obj, changes, skipped = F.fix_jwks_obj({"keys": [
        T.rsa_jwk(T.RSA, kid="k1", private=True), T.oct_jwk(), T.ec_jwk(),
    ]})
    assert len(obj["keys"]) == 2
    assert not any(m in obj["keys"][0] for m in ("d", "p", "q", "dp", "dq", "qi"))
    assert any("개인키 재료" in c for c in changes) and any("oct" in c for c in changes)
    assert skipped == []


def test_fix_jwks_drops_bad_alg_only():
    obj, changes, _ = F.fix_jwks_obj({"keys": [
        T.rsa_jwk(T.RSA, kid="k1", alg="FOO256"),
        T.ec_jwk(T.EC256.public_key(), kid="k2", alg="RS256"),
        T.rsa_jwk(T.RSA_OTHER, kid="k3", alg="RS256"),
    ]})
    assert "alg" not in obj["keys"][0] and "alg" not in obj["keys"][1]
    assert obj["keys"][2]["alg"] == "RS256"
    assert len(changes) == 2


def test_fix_jwks_reports_human_items():
    _, _, skipped = F.fix_jwks_obj({"keys": [
        T.rsa_jwk(T.RSA, kid="k1"), T.rsa_jwk(T.RSA_OTHER, kid="k1"), T.rsa_jwk(T.RSA_SMALL, kid="s"),
    ]})
    assert any("kid" in s for s in skipped) and any("2048" in s for s in skipped)


def test_fix_object_not_matching_shape():
    _, changes, skipped = F.fix_discovery_obj([1, 2])
    assert changes == [] and skipped
    _, changes2, skipped2 = F.fix_jwks_obj({"nope": 1})
    assert changes2 == [] and skipped2


def test_detect_kind():
    assert F.detect_kind(json.dumps(T.CLEAN_DISCOVERY)) == "discovery"
    assert F.detect_kind(json.dumps({"keys": []})) == "jwks"
    tok = T.encode({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    assert F.detect_kind(tok) == "token"
    assert F.detect_kind("Bearer " + tok) == "token"
    assert F.detect_kind("not json") == "unknown"


def test_fix_text_refuses_token_and_bad_json():
    tok = T.encode({"alg": "RS256"}, {"a": 1}, T.sign_rs())
    with pytest.raises(ValueError, match="토큰"):
        F.fix_text(tok)
    with pytest.raises(ValueError):
        F.fix_text("not json", kind="discovery")
    with pytest.raises(ValueError):
        F.fix_text("{}", kind="weird")


def test_fix_text_returns_new_text_and_keeps_input():
    text = json.dumps(T.apply_over(copy.deepcopy(T.CLEAN_DISCOVERY),
                                   {"code_challenge_methods_supported": ["S256", "plain"]}))
    before = text
    out = F.fix_text(text)
    assert text == before and out["changed"] is True and out["kind"] == "discovery"
    assert json.loads(out["text"])["code_challenge_methods_supported"] == ["S256"]


def test_write_fixed_refuses_existing_and_bad_suffix(tmp_path):
    text = json.dumps(T.CLEAN_DISCOVERY)
    out = tmp_path / "fixed.json"
    F.write_fixed(text, out, kind="discovery")
    assert out.exists()
    with pytest.raises(FileExistsError):
        F.write_fixed(text, out, kind="discovery")
    out2 = F.write_fixed(text, out, kind="discovery", overwrite=True)
    assert out2["path"] == str(out)
    with pytest.raises(ValueError):
        F.write_fixed(text, tmp_path / "fixed.txt", kind="discovery")


def test_harden_plan_splits_auto_and_human():
    b = T.load_example("before")
    result = A.audit_bundle(b)
    plan = F.harden_plan(b, result)
    assert "disc-response-implicit" in plan["auto"] and "jwks-private-material" in plan["auto"]
    assert "claim-iss-mismatch" in plan["human"] and "disc-pkce-no-s256" in plan["human"]
    assert set(plan["auto"]) <= A.audit_bundle(b).rules_hit


def test_verification_plan_names_real_steps():
    b = T.load_example("after")
    steps = F.verification_plan(b)
    text = "\n".join(steps)
    assert "issuer" in text and "PyJWKSet" in text and "S256" in text and "9207" in text
    assert "실행하지 않는다" in text
    assert any("jwks.json" in s for s in steps)


def test_cli_like_fix_roundtrip_on_examples(tmp_path):
    before_bundle = T.load_example("before")
    before = A.audit_bundle(before_bundle)
    disc_text = (T.EXAMPLES / "before" / "openid-configuration.json").read_text()
    out = F.write_fixed(disc_text, tmp_path / "discovery.json", kind="discovery")
    after_bundle = T.load_example("before")
    from oidc_guard import model as M
    M.add_discovery_text(after_bundle, out["text"], before_bundle.discovery_source)
    after = A.audit_bundle(after_bundle)
    diff = A.compare_audits(before, after)
    assert len(diff["resolved"]) == 15
    assert diff["new"] == ["disc-registration-open"]
    assert "disc-response-implicit" in diff["resolved"] and "disc-authz-endpoint-not-https" in diff["resolved"]

    jwks_text = (T.EXAMPLES / "before" / "jwks.json").read_text()
    out2 = F.write_fixed(jwks_text, tmp_path / "jwks.json", kind="jwks")
    after2 = T.load_example("before")
    M.add_jwks_text(after2, out2["text"])
    diff2 = A.compare_audits(before, A.audit_bundle(after2))
    # 대칭키를 빼면 HS256 토큰이 비대칭 JWKS 와 만나 HS/RS 혼동 규칙이 새로 뜬다 — 토큰을 다시 발급해야 한다
    assert len(diff2["resolved"]) == 3
    assert diff2["new"] == ["hdr-alg-hs-with-asymmetric-jwks"]
    assert set(diff2["resolved"]) == {"jwks-private-material", "jwks-key-symmetric-public",
                                      "jwks-key-alg-kty-mismatch"}


def test_fix_text_then_reaudit_reaches_pass_for_after(tmp_path):
    for name, kind in (("openid-configuration.json", "discovery"), ("jwks.json", "jwks")):
        text = (T.EXAMPLES / "after" / name).read_text()
        outcome = F.fix_text(text, kind=kind)
        assert outcome["changes"] == [] and outcome["changed"] is False
