"""보고서와 CLI."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from oidc_guard import audit as A
from oidc_guard import cli as C
from oidc_guard import fix as F
from oidc_guard import report as R
from oidc_guard import rules as rules_mod
from oidc_guard import verify as V
import testkit as T


def test_catalog_text_lists_every_rule_and_totals():
    text = R.catalog_text()
    for rule_id in rules_mod.RULES:
        assert rule_id in text
    assert f"규칙 {len(rules_mod.RULES)}종" in text
    area_text = R.catalog_text("discovery")
    assert "disc-pkce-missing" in area_text and "parse-empty" not in area_text


def test_explain_text_has_basis_and_penalty():
    text = R.explain_text("disc-pkce-no-s256")
    assert "disc-pkce-no-s256" in text and "막음" in text and "−25" in text and "RFC 9700" in text
    assert "discovery" in text


def test_overview_text():
    text = R.overview_text(C.TOOL_COUNT)
    assert "oidc-guard" in text and f"툴 {C.TOOL_COUNT}개" in text
    assert "하지 않는 것" in text and "네트워크" in text
    assert C.TOOL_COUNT == 24


def test_token_decode_text():
    b = T.clean_bundle()
    text = R.token_decode_text(b.token("id_token"))
    assert "서명 검증 없음 (decoded ≠ verified)" in text
    assert '"iss"' in text and "UTC" in text and "signature:" in text
    bad = T.make_bundle(id_raw="abc.def", skip_acc=True)
    assert "읽지 못했다" in R.token_decode_text(bad.tokens[0])
    jwe = T.make_bundle(raw_tokens=[("t", "a.b.c.d.e", "token")])
    assert "JWE" in R.token_decode_text(jwe.tokens[0])


def test_token_expiry_text():
    b = T.clean_bundle()
    assert "유효" in R.token_expiry_text(b.token("id_token"), T.NOW)
    assert "만료됨" in R.token_expiry_text(b.token("id_token"), T.NOW + 7200)
    b2 = T.make_bundle(id_payload_over={"exp": T.DEL}, skip_acc=True)
    assert "exp 없음" in R.token_expiry_text(b2.tokens[0], T.NOW)


def test_discovery_and_jwks_report_text():
    b = T.load_example("before")
    d = R.discovery_report_text(b)
    assert "issuer" in d and "code_challenge_methods_supported" in d and "token_endpoint" in d
    j = R.jwks_report_text(b)
    assert "kid='id-2026-01'" in j and "개인키 재료" in j and "x5c 만료" in j
    assert "없다" in R.discovery_report_text(T.make_bundle(skip_discovery=True))
    assert "없다" in R.jwks_report_text(T.make_bundle(skip_jwks=True))


def test_verify_text_and_compare_text():
    b = T.load_example("after")
    text = R.verify_text(b, b.token("id_token"))
    assert "수락" in text and "✓" in text and "서명 ok" in text
    before, after = A.audit_bundle(T.load_example("before")), A.audit_bundle(T.load_example("after"))
    cmp_text = R.compare_text(before, after)
    assert "전: 점수 0/100" in cmp_text and "후: 점수 100/100" in cmp_text and "해결" in cmp_text


def test_harden_plan_and_verification_text():
    b = T.load_example("before")
    plan = F.harden_plan(b, A.audit_bundle(b))
    assert "자동 수정 가능" in R.harden_plan_text(plan) and "사람이 정한다" in R.harden_plan_text(plan)
    assert "실행하지 않음" in R.verification_text(F.verification_plan(b))


def test_audit_text_grouped_and_limit():
    b = T.load_example("before")
    r = A.audit_bundle(b)
    text = R.audit_text(b, r, limit=5, grouped=True)
    assert "── 막음" in text and "… 외" in text and "한계:" in text
    assert "외 5건" in text


def test_cli_check_exit_codes_and_json(capsys):
    assert C.main(["check", str(T.EXAMPLES / "before"), "--limit", "3"]) == 2
    out = capsys.readouterr().out
    assert "판정 보류" in out and "한계:" in out
    assert C.main(["check", str(T.EXAMPLES / "after"), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["score"] == 100 and payload["verdict"] == "pass"
    assert len(payload["findings"]) == 4


def test_cli_check_reports_flags(capsys):
    assert C.main(["check", str(T.EXAMPLES / "after"), "--plan", "--verification", "--discovery", "--jwks",
                   "--tokens"]) == 0
    out = capsys.readouterr().out
    for needle in ("고치기 계획", "검증 계획", "discovery", "JWKS", "decoded ≠ verified"):
        assert needle in out


def test_cli_decode_and_catalog_and_overview(capsys):
    tok = (T.EXAMPLES / "after" / "id_token.jwt").read_text().strip()
    assert C.main(["decode", tok]) == 0
    assert "decoded ≠ verified" in capsys.readouterr().out
    assert C.main(["decode", tok, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["header"]["alg"] == "RS256" and data["note"] == "decoded ≠ verified"
    assert C.main(["decode", "bad"]) == 2
    capsys.readouterr()
    assert C.main(["catalog", "--area", "claims"]) == 0
    assert "claim-exp-missing" in capsys.readouterr().out
    assert C.main(["catalog", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == len(rules_mod.RULES)
    assert C.main(["explain", "sig-hmac-cracked"]) == 0
    assert "단어장" in capsys.readouterr().out
    assert C.main(["overview"]) == 0
    assert "규칙" in capsys.readouterr().out


def test_cli_catalog_and_explain_reject_unknown(capsys):
    with pytest.raises(SystemExit):
        C.main(["catalog", "--area", "nope"])
    with pytest.raises(SystemExit):
        C.main(["explain", "no-such-rule"])


def test_cli_check_single_files(capsys):
    disc = T.EXAMPLES / "after" / "openid-configuration.json"
    assert C.main(["check", str(disc)]) == 0
    assert "discovery" in capsys.readouterr().out
    tok = T.EXAMPLES / "after" / "id_token.jwt"
    assert C.main(["check", str(tok)]) == 2     # expected.json 를 형제 폴더에서 읽는다 → 통과? 
    capsys.readouterr()


def test_cli_fix_writes_new_file_and_refuses_overwrite(tmp_path, capsys):
    src = T.EXAMPLES / "before" / "openid-configuration.json"
    out = tmp_path / "discovery.json"
    assert C.main(["fix", str(src), "--out", str(out)]) == 2
    text = capsys.readouterr().out
    assert "새 파일" in text and "자동 수정" in text and "해결" in text
    assert out.exists() and out.read_text() != src.read_text()
    assert src.read_text().count("http://id.example.test/authorize") == 1     # 원본 불변
    assert C.main(["fix", str(src), "--out", str(out)]) == 1
    assert "이미 있다" in capsys.readouterr().err


def test_cli_missing_path_exits():
    with pytest.raises(SystemExit):
        C.main(["check", "/no/such/path"])


def test_module_entrypoint_runs():
    proc = subprocess.run([sys.executable, "-m", "oidc_guard.cli", "overview"], capture_output=True, text=True,
                          cwd=str(T.ROOT))
    assert proc.returncode == 0 and "oidc-guard" in proc.stdout
