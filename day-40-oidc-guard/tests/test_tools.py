"""실측 도구 — 공개 코퍼스 프로브와 독립 구현(PyJWT) 대조."""

from __future__ import annotations

import json

import crosscheck
import corpus_probe
import testkit as T


def test_issuer_list_is_stable():
    assert len(corpus_probe.ISSUERS) == 41 == len(set(corpus_probe.ISSUERS))
    assert "https://accounts.google.com" in corpus_probe.ISSUERS
    assert "https://mcp.linear.app" in corpus_probe.ISSUERS


def test_slug():
    assert corpus_probe.slug("https://accounts.google.com") == "accounts.google.com"
    assert corpus_probe.slug("https://id.example.test/realms/x") == "id.example.test_realms_x"


def test_probe_one_offline(tmp_path):
    iss = T.ISS
    (tmp_path / f"disc_{corpus_probe.slug(iss)}.json").write_text(json.dumps(T.CLEAN_DISCOVERY))
    (tmp_path / f"jwks_{corpus_probe.slug(iss)}.json").write_text(json.dumps({"keys": T.clean_jwk_list()}))
    rec = corpus_probe.probe_one(iss, offline=tmp_path)
    assert rec["issuer"] == T.ISS and rec["has_jwks"] is True
    assert rec["keys"] == 2 and rec["verdict"] == "pass" and rec["score"] == 100
    assert rec["kinds"] == {"RSA": 1, "EC": 1}
    missing = corpus_probe.probe_one("https://missing.example.test", offline=tmp_path)
    assert "offline 파일 없음" in missing["error"]


def test_crosscheck_token_matrix_agrees_with_pyjwt():
    keys = crosscheck.build_keys()
    assert set(keys) == {"RS256", "PS256", "ES256", "ES384", "EdDSA", "HS256"}
    report = crosscheck.run_token_matrix(keys)
    assert report["cases"] >= 1700
    assert report["disagree"] == 0, report["mismatches"][:3]
    assert report["header_agree"] == report["header_cases"]
    assert report["signature_tamper_agree"] == report["signature_tamper_cases"] == 6


def test_crosscheck_jwks_corpus_on_small_dir(tmp_path):
    (tmp_path / "jwks_a.json").write_text(json.dumps({"keys": T.clean_jwk_list()}))
    (tmp_path / "jwks_b.json").write_text(json.dumps({"keys": [
        T.rsa_jwk(T.RSA, kid="k1", alg="PS256"),
        T.ec_jwk(T.EC256.public_key(), kid="k2", alg="ES256"),
        T.okp_jwk(),
    ]}))
    (tmp_path / "jwks_enc.json").write_text(json.dumps({"keys": [
        {"kty": "RSA", "kid": "e", "alg": "RSA-OAEP-256", "use": "enc", "n": T.rsa_jwk(T.RSA)["n"], "e": "AQAB"},
    ]}))
    result = crosscheck.run_jwks_corpus(tmp_path)
    assert result["keys_total"] == 6
    assert result["field_mismatch"] == 0 and result["bit_or_curve_mismatch"] == 0
    assert result["pyjwt_accepted"] + result["pyjwt_rejected"] == 6
    assert result["pyjwt_rejected"] >= 1         # 알고리즘 없는 enc 키는 PyJWK 가 안 읽는다
