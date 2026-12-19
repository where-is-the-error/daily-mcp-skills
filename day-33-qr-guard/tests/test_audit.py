"""감사(Audit) — 규칙 적용·점수·판정·근거 문장."""

from __future__ import annotations

from PIL import Image

from qr_guard import audit as audit_mod
from qr_guard import rules
from qr_guard.audit import evidence_for


def test_clean_image_passes(make_image):
    path = make_image("https://ex.kr", ecc="Q")
    a = audit_mod.audit_image(path)
    assert a.findings == []
    assert a.score == 100 and a.verdict == "pass"
    assert a.counts() == {"block": 0, "warn": 0, "info": 0}
    assert a.decoded_text() == "https://ex.kr"
    assert a.has("no-symbol") is False


def test_bad_image_holds(make_image):
    path = make_image("https://ex.kr", ecc="L", scale=2, border=0, dark=(255, 140, 0), light=(18, 24, 48))
    a = audit_mod.audit_image(path)
    assert a.verdict == "hold" and a.score == 0
    assert {"quiet-zone-missing", "cropped-symbol", "module-under-3px", "ecc-l"} <= set(a.rules_hit)
    assert a.by_severity("block")
    assert a.by_group("quiet")
    assert a.counts()["block"] >= 3


def test_no_probe_option(make_image):
    path = make_image("https://ex.kr", ecc="Q")
    a = audit_mod.audit_image(path, probe=False)
    assert a.probe is None
    assert not any(f.group == "probe" for f in a.findings)


def test_blank_image_audit(tmp_path):
    path = tmp_path / "blank.png"
    Image.new("RGB", (120, 120), (255, 255, 255)).save(path)
    a = audit_mod.audit_image(path)
    assert a.verdict == "hold"
    assert "no-symbol" in a.rules_hit and "no-decoder-reads" in a.rules_hit
    assert a.reader.geometry.found is False
    assert a.payload is None


def test_audit_text_keeps_only_payload_and_exposure():
    clean = audit_mod.audit_text("https://ex.kr")
    assert clean.rules_hit == []
    assert clean.score == 100 and clean.verdict == "pass"

    risky = audit_mod.audit_text("http://bit.ly/abc?utm_source=x")
    assert {"url-http", "url-shortener", "url-tracking-params"} <= set(risky.rules_hit)
    assert risky.verdict == "warn"
    assert all(f.group in ("payload", "exposure") for f in risky.findings)

    otp = audit_mod.audit_text("otpauth://totp/x?secret=ABC")
    assert otp.verdict == "hold" and otp.score == 75
    assert "exposure-otp-secret" in otp.rules_hit

    wifi = audit_mod.audit_text("WIFI:T:WPA;S:x;P:12345678;;")
    assert wifi.verdict == "warn"
    assert "exposure-wifi-password" in wifi.rules_hit


def test_audit_text_score_follows_penalties():
    text = "http://u:p@\u0430pple.kr:8080/x?email=a@b.co&utm_source=1" + "a" * 300
    a = audit_mod.audit_text(text)
    expected = max(0, 100 - sum(rules.SCORE_PENALTY[f.severity] for f in a.findings))
    assert a.score == expected
    assert a.verdict == "hold"
    assert {"url-userinfo", "url-mixed-script"} <= set(a.rules_hit)


def test_evidence_for_fills_measured_values(make_image):
    path = make_image("https://ex.kr", ecc="L", scale=2, border=0, dark=(255, 140, 0), light=(18, 24, 48))
    a = audit_mod.audit_image(path)
    for f in a.findings:
        assert f.evidence != "", f.id
        assert f.as_dict()["rule"] if "rule" in f.as_dict() else True
        assert f.as_dict()["id"] == f.id


def test_evidence_for_probe_and_decode_variants(make_image):
    path = make_image("https://ex.kr", ecc="Q")
    a = audit_mod.audit_image(path)
    blurred = rules.BY_ID["probe-fail-blur"]
    txt = evidence_for(a, blurred)
    assert "blur@4px" in txt or txt == ""
    # rs-corrected evidence with a fabricated finding context
    from dataclasses import replace
    d2 = replace(a.reader.decode, corrected=3, block_errors=[1, 2])
    b = replace(a, reader=replace(a.reader, decode=d2))
    assert "3개" in evidence_for(b, rules.BY_ID["rs-corrected"])


def test_evidence_for_unknown_rule_is_empty(make_image):
    a = audit_mod.audit_image(make_image(), probe=False)
    fake = rules.Rule("x", "geometry", "warn", "t", "f", "a", lambda _: False)
    assert evidence_for(a, fake) == ""


def test_audit_helpers(make_image):
    a = audit_mod.audit_image(make_image(), probe=False)
    assert a.by_group("geometry") == []
    assert a.counts()["block"] == 0
    assert a.by_rule("nope") == []
    assert a.findings == [] or set(a.findings[0].as_dict()) == {
        "id", "group", "severity", "title", "evidence", "advice"}
