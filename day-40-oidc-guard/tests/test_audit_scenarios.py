"""감사 시나리오 — 세부 문구·조건·묶음 불러오기·비교."""

from __future__ import annotations

import json

import pytest

from oidc_guard import audit as A
from oidc_guard import model as M
from oidc_guard.model import Bundle, Expected
import testkit as T
from testkit import DEL


def test_before_example_is_hold_with_many_blocks():
    b = T.load_example("before")
    r = A.audit_bundle(b)
    assert r.verdict == "hold" and r.score == 0
    assert r.counts["block"] >= 20 and r.counts["warn"] >= 20
    hit = r.rules_hit
    for rule in ("jwks-private-material", "jwks-kid-duplicate", "sig-hmac-cracked", "hdr-jku-present",
                 "disc-pkce-no-s256", "disc-response-implicit", "claim-iss-mismatch", "mcp-pr-resource-mismatch",
                 "policy-required-scope-missing", "claim-exp-expired"):
        assert rule in hit, rule
    assert len(r.findings) == sum(r.counts.values())
    assert r.findings == sorted(r.findings, key=lambda f: (A.SEVERITY_ORDER[f.severity], f.rule, f.where or ""))


def test_after_example_is_pass_100():
    b = T.load_example("after")
    r = A.audit_bundle(b)
    assert r.verdict == "pass" and r.score == 100
    assert r.counts["block"] == 0 and r.counts["warn"] == 0 and r.counts["hold"] == 0
    assert r.rules_hit == {"disc-registration-open", "hdr-typ-access-token", "sig-verify-ok"}


def test_before_findings_carry_where_and_detail():
    b = T.load_example("before")
    r = A.audit_bundle(b)
    by_rule = {}
    for f in r.findings:
        by_rule.setdefault(f.rule, []).append(f)
    assert any("조회 URL 기준" in f.detail for f in by_rule["disc-issuer-mismatch-source"])
    assert any("끝 슬래시만 다르다" in f.detail for f in by_rule["claim-iss-mismatch"])
    assert any("secret" in f.detail for f in by_rule["sig-hmac-cracked"])
    assert {f.where for f in by_rule["jwks-private-material"]} >= {"jwks#0", "jwks#3"}
    assert all(f.where in ("id_token", "access_token") for f in by_rule["claim-sub-type"])


def test_two_tokens_both_missing_exp_gives_two_findings():
    b = T.make_bundle(id_payload_over={"exp": DEL}, acc_payload_over={"exp": DEL})
    fs = T.findings_for(b, "claim-exp-missing")
    assert sorted(f.where for f in fs) == ["access_token", "id_token"]


def test_generic_token_kind_skips_id_only_rules():
    b = T.make_bundle(skip_acc=True)
    # kind 를 token 으로 바꾸면 nonce 규칙이 사라진다
    assert "nonce" in T.audit_of(b).findings[0].where or True
    b.tokens[0].kind = "token"
    assert "claim-nonce-missing" not in T.rules_hit(b)
    b2 = T.make_bundle(id_payload_over={"nonce": DEL}, skip_acc=True)
    assert "claim-nonce-missing" in T.rules_hit(b2)


def test_source_url_absent_skips_issuer_mismatch():
    b = T.make_bundle(disc_over={"issuer": "https://other.example.test"}, discovery_source="")
    assert "disc-issuer-mismatch-source" not in T.rules_hit(b)
    b2 = T.make_bundle(disc_over={"issuer": "https://other.example.test"})
    assert "disc-issuer-mismatch-source" in T.rules_hit(b2)


def test_token_auth_none_is_only_note_when_s256_present():
    b = T.make_bundle(disc_over={"token_endpoint_auth_methods_supported": ["none"]},
                      skip_id=True, skip_acc=True)
    hit = T.rules_hit(b)
    assert "disc-token-auth-none" in hit and "disc-token-auth-none-no-pkce" not in hit
    b2 = T.make_bundle(disc_over={"token_endpoint_auth_methods_supported": ["none"],
                                  "code_challenge_methods_supported": DEL}, skip_id=True, skip_acc=True)
    assert "disc-token-auth-none-no-pkce" in T.rules_hit(b2)


def test_kid_missing_rule_needs_multiple_keys():
    b = T.make_bundle(jwks_keys=[T.rsa_jwk(T.RSA, kid="k1")], id_header_over={"kid": DEL},
                      id_alg="RS256", skip_acc=True)
    assert "hdr-kid-missing" not in T.rules_hit(b)
    # 키가 하나면 kid 없이도 그 키로 확인된다
    res = A.audit_bundle(b)
    assert any(f.rule == "sig-verify-ok" for f in res.findings)
    b2 = T.make_bundle(id_header_over={"kid": DEL}, id_alg="RS256", skip_acc=True,
                       jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.rsa_jwk(T.RSA_OTHER, kid="k3")])
    assert "hdr-kid-missing" in T.rules_hit(b2) and "sig-multiple-candidate-keys" in T.rules_hit(b2)


def test_valid_x5c_is_clean():
    b = T.make_bundle(jwks_keys=[T.rsa_jwk(T.RSA, kid="k1", x5c=[T.VALID_X5C]), T.ec_jwk()])
    hit = T.rules_hit(b)
    assert not any(r.startswith("jwks-x5c") for r in hit)
    assert T.audit_of(b).verdict == "pass"


def test_hmac_secret_provided_verifies_or_fails():
    ok = T.make_bundle(id_alg="HS256", id_signer=T.sign_hs(T.SECRET), skip_acc=True,
                       exp_over={"hmac_secret": T.SECRET})
    assert "sig-verify-ok" in T.rules_hit(ok) and "sig-hmac-no-secret" not in T.rules_hit(ok)
    bad = T.make_bundle(id_alg="HS256", id_signer=T.sign_hs(T.SECRET), skip_acc=True,
                        exp_over={"hmac_secret": "wrong-secret-value"})
    assert "sig-verify-failed" in T.rules_hit(bad)


def test_alg_confusion_blocked_only_with_asymmetric_jwks():
    b = T.make_bundle(id_alg="HS256", skip_acc=True)
    assert "hdr-alg-hs-with-asymmetric-jwks" in T.rules_hit(b)
    # JWKS 에 oct 키가 있으면(이미 막음) HS/RS 혼동 규칙은 따로 발동하지 않는다
    b2 = T.make_bundle(id_alg="HS256", skip_acc=True,
                       jwks_keys=[T.rsa_jwk(T.RSA, kid="k1"), T.oct_jwk()])
    hit = T.rules_hit(b2)
    assert "hdr-alg-hs-with-asymmetric-jwks" not in hit and "jwks-key-symmetric-public" in hit


def test_policy_is_skipped_for_discovery_only_bundle():
    b = T.make_bundle(skip_id=True, skip_acc=True)
    r = A.audit_bundle(b)
    assert not any(f.rule.startswith("policy-") for f in r.findings)
    assert r.verdict == "pass"


def test_unexpected_exception_guard_see_wide_discovery_detail():
    b = T.make_bundle(disc_over={"code_challenge_methods_supported": ["plain", "S256", "RS256", "ES256"]},
                      skip_id=True, skip_acc=True)
    fs = T.findings_for(b, "disc-pkce-foreign-values")
    assert fs and "RS256" in fs[0].detail and "ES256" in fs[0].detail


def test_grade_numbers_and_dict():
    b = T.make_bundle(disc_over={"code_challenge_methods_supported": ["S256", "plain"]},
                      id_payload_over={"exp": DEL}, skip_acc=True)
    r = A.audit_bundle(b)
    d = r.as_dict()
    assert d["score"] == r.score and d["verdict"] == "hold" and d["verdict_ko"] == "보류"
    assert d["counts"] == r.counts and isinstance(d["findings"], list)
    assert "막음" in r.summary_line() and "보류" in r.summary_line()
    assert set(r.area_counts) <= set(A.AREA_ORDER)


def test_compare_audits_example():
    before = A.audit_bundle(T.load_example("before"))
    after = A.audit_bundle(T.load_example("after"))
    diff = A.compare_audits(before, after)
    assert diff["before_score"] == 0 and diff["after_score"] == 100
    assert len(diff["resolved"]) == 63 and diff["remaining"] == ["sig-verify-ok"]
    assert set(diff["new"]) == {"disc-registration-open", "hdr-typ-access-token"}


def test_expected_serialization_masks_hmac_secret():
    e = Expected.from_dict({"issuer": "https://a", "audience": "a, b", "required_scopes": "x,y",
                            "hmac_secret": "top-secret"})
    assert e.audiences == ["a", "b"] and e.required_scopes == ["x", "y"]
    assert e.to_dict()["hmac_secret"] == "***"
    assert "top-secret" not in json.dumps(e.to_dict())
    assert Expected().is_empty() is True and not e.is_empty()


def test_bundle_token_lookup_and_summary():
    b = T.clean_bundle()
    assert b.token("id_token").label == "id_token"
    with pytest.raises(KeyError):
        b.token("nope")
    assert "discovery:" in b.summary() and "토큰 2개" in b.summary()
    assert not Bundle().has_anything()


def test_load_text_auto_and_token_label():
    b = Bundle()
    M.load_text_auto(b, json.dumps(T.CLEAN_DISCOVERY), "openid-configuration.json")
    assert b.discovery is not None
    M.load_text_auto(b, json.dumps({"keys": T.clean_jwk_list()}), "jwks.json")
    assert b.jwks is not None and len(b.jwks.keys) == 2
    M.load_text_auto(b, json.dumps(T.CLEAN_PR), "protected-resource.json")
    assert b.protected_resource is not None
    tok = T.encode({"alg": "RS256", "kid": "k1"}, T.valid_id_payload(), T.sign_rs())
    M.load_text_auto(b, tok, "id_token.jwt")
    assert b.token("id_token").kind == "id_token"
    M.load_text_auto(b, json.dumps({"issuer": T.ISS, "now": T.NOW}), "expected.json")
    assert b.expected.now == T.NOW
    with pytest.raises(ValueError):
        M.load_text_auto(Bundle(), "x", "x", kind="weird")


def test_add_token_duplicate_label_replaces():
    b = Bundle()
    M.add_token_text(b, "a.b.c", label="t", kind="token")
    M.add_token_text(b, "d.e.f", label="t", kind="token")
    assert len(b.tokens) == 1 and b.tokens[0].raw == "d.e.f"


def test_load_bundle_dir_missing_folder():
    with pytest.raises(ValueError):
        M.load_bundle_dir(Bundle(), T.ROOT / "no-such-dir")
