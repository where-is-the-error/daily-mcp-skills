"""예제 — 나쁜 포스터 0/100 이 좋은 포스터 100/100 으로, 내용은 그대로."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from qr_guard import audit as audit_mod
from qr_guard import fix as fix_mod
from qr_guard import rules

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "examples" / "before" / "poster-bad.png"
AFTER = ROOT / "examples" / "after" / "poster-good.png"
PAYLOADS = ROOT / "examples" / "payloads"


@pytest.fixture(scope="module")
def before_audit():
    return audit_mod.audit_image(BEFORE)


@pytest.fixture(scope="module")
def after_audit():
    return audit_mod.audit_image(AFTER)


def test_before_is_hold_zero(before_audit):
    a = before_audit
    assert a.score == 0 and a.verdict == "hold"
    assert {"quiet-zone-missing", "cropped-symbol", "module-under-3px"} <= set(a.rules_hit)
    assert {"ecc-l", "inverted-code", "colored-modules", "colored-background"} <= set(a.rules_hit)
    assert a.reader.geometry.version == 2 and a.reader.geometry.module_px == pytest.approx(2.0)
    assert a.reader.geometry.quiet_modules == {"left": 0.0, "top": 0.0, "right": 0.0, "bottom": 0.0}
    assert a.decoded_text() == "https://example.com/pierrot/show"
    assert a.payload.kind == "url" and a.payload.url_risks == []


def test_after_passes(after_audit):
    a = after_audit
    assert a.score == 100 and a.verdict == "pass"
    assert a.rules_hit == ["payload-near-capacity"]  # info only
    assert a.reader.geometry.version == 3 and a.reader.geometry.module_px == pytest.approx(8.0)
    assert a.reader.geometry.quiet_modules == {"left": 4.0, "top": 4.0, "right": 4.0, "bottom": 4.0}
    assert a.reader.format.level == "Q"
    assert a.reader.decode.own_ok
    assert a.reader.decode.text == "https://example.com/pierrot/show"
    assert a.reader.contrast.ratio == pytest.approx(21.0) and not a.reader.contrast.inverted
    # Camera probe: every deterministic degradation still reads
    for trial in a.probe.trials:
        assert trial.any_ok, trial.condition


def test_fix_recreates_after_exactly(before_audit, tmp_path):
    out = tmp_path / "fixed.png"
    result = fix_mod.write_fixed_image(before_audit, out)
    assert result.after_score == 100 and result.after_verdict == "pass"
    assert result.payload_preserved is True
    a = np.asarray(Image.open(out).convert("RGB"))
    b = np.asarray(Image.open(AFTER).convert("RGB"))
    assert a.shape == b.shape and (a == b).all()


def test_compare_before_after(before_audit, after_audit):
    diff = fix_mod.compare_audits(before_audit, after_audit)
    assert diff["same_payload"] is True
    assert diff["before"]["score"] == 0 and diff["after"]["score"] == 100
    for rid in ("quiet-zone-missing", "cropped-symbol", "ecc-l", "inverted-code",
                "colored-modules", "colored-background", "module-under-3px"):
        assert rid in diff["resolved"]
    assert diff["new"] == []


def test_print_plan_for_after(after_audit):
    plan = fix_mod.print_plan(after_audit, width_mm=60)
    assert plan["readable"] == ["close", "poster"]
    assert plan["module_mm"] == pytest.approx(60 / 37, abs=0.01)


def test_payload_examples():
    risky = audit_mod.audit_text((PAYLOADS / "risky-url.txt").read_text(encoding="utf-8"))
    assert {"url-http", "url-shortener", "url-tracking-params"} <= set(risky.rules_hit)
    assert risky.verdict == "warn"

    wifi_text = PAYLOADS.joinpath("wifi.txt").read_text(encoding="utf-8")
    wifi = audit_mod.audit_text(wifi_text)
    assert "exposure-wifi-password" in wifi.rules_hit
    assert wifi.verdict == "warn"
    assert "show2026!" not in str(wifi.payload.fields)

    otp = audit_mod.audit_text((PAYLOADS / "otpauth.txt").read_text(encoding="utf-8"))
    assert "exposure-otp-secret" in otp.rules_hit
    assert otp.verdict == "hold" and otp.score == 75

    clean = audit_mod.audit_text((PAYLOADS / "clean-url.txt").read_text(encoding="utf-8"))
    assert clean.rules_hit == [] and clean.verdict == "pass"


def test_rule_ids_in_examples_are_known():
    for rid in ("quiet-zone-missing", "cropped-symbol", "module-under-3px", "ecc-l"):
        assert rid in rules.BY_ID
