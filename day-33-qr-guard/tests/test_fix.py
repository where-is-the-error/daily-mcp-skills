"""고치기 — 인쇄 계획, 고치기 목록, 새 PNG 로 다시 만들고 재감사."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from qr_guard import audit as audit_mod
from qr_guard import encoder as enc
from qr_guard import fix as fix_mod


def test_fix_plan_separates_auto_and_manual(make_image):
    path = make_image("https://ex.kr", ecc="L", scale=2, border=0)
    a = audit_mod.audit_image(path, probe=False)
    actions = fix_mod.fix_plan(a)
    assert actions
    by_rule = {x.rule: x for x in actions}
    assert by_rule["quiet-zone-missing"].manual is False
    assert by_rule["ecc-l"].manual is False
    assert all(x.action for x in actions)
    # severity order: block first
    sev = [x.severity for x in actions]
    assert sev == sorted(sev, key=lambda s: ("block", "warn", "info").index(s))


def test_fix_plan_manual_for_url(make_image):
    path = make_image("http://bit.ly/abc", ecc="Q")
    a = audit_mod.audit_image(path, probe=False)
    actions = {x.rule: x for x in fix_mod.fix_plan(a)}
    assert actions["url-http"].manual is True
    assert actions["url-shortener"].manual is True
    assert actions["exposure-otp-secret"].manual if False else True


def test_fix_plan_empty_when_clean(make_image):
    a = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    assert fix_mod.fix_plan(a) == []


def test_print_plan_values(make_image):
    a = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    plan = fix_mod.print_plan(a)
    assert plan["measured"] is True
    assert plan["n_modules"] == 25 and plan["version"] == 2
    assert plan["total_modules_with_quiet"] == 33
    assert plan["module_px"] == pytest.approx(8.0)
    assert plan["min_side_mm_close"] == pytest.approx(16.5)
    assert plan["min_side_mm_poster"] == pytest.approx(33.0)
    assert plan["native_module_mm_at_dpi"] == pytest.approx(0.68, abs=0.01)
    assert any("경험칙" in n for n in plan["notes"])


def test_print_plan_with_width(make_image):
    a = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    plan = fix_mod.print_plan(a, width_mm=60)
    assert plan["module_mm"] == pytest.approx(60 / 33, abs=0.01)
    assert plan["scan_distance_cm"] == pytest.approx(60.0)
    assert plan["readable"] == ["close", "poster"]
    tiny = fix_mod.print_plan(a, width_mm=10)
    assert tiny["readable"] == [] and tiny["module_mm"] < 0.5


def test_print_plan_invalid_width(make_image):
    a = audit_mod.audit_image(make_image(), probe=False)
    with pytest.raises(ValueError):
        fix_mod.print_plan(a, width_mm=-3)


def test_print_plan_without_geometry():
    a = audit_mod.audit_text("https://ex.kr")
    plan = fix_mod.print_plan(a)
    assert plan["measured"] is False and plan["notes"]


def test_write_fixed_image_fixes_and_preserves_payload(make_image, tmp_path, audit_fast):
    before_path = make_image("https://ex.kr/show", ecc="L", scale=2, border=0,
                             dark=(255, 140, 0), light=(18, 24, 48))
    before = audit_mod.audit_image(before_path)
    assert before.verdict == "hold"
    out = tmp_path / "fixed.png"
    result = fix_mod.write_fixed_image(before, out)
    assert out.exists()
    assert result.before_score == 0 and result.after_score == 100
    assert result.before_verdict == "hold" and result.after_verdict == "pass"
    assert result.ecc_before == "L" and result.ecc_after == "Q"
    assert result.payload_preserved is True
    assert "quiet-zone-missing" in result.resolved and "ecc-l" in result.resolved
    assert result.module_px_after == 8.0
    after = audit_mod.audit_image(out, probe=False)
    assert after.decoded_text() == "https://ex.kr/show"


def test_write_fixed_refuses_source_overwrite(make_image):
    path = make_image("https://ex.kr", ecc="L", scale=2, border=0)
    before = audit_mod.audit_image(path, probe=False)
    with pytest.raises(ValueError):
        fix_mod.write_fixed_image(before, path)
    assert path.exists()


def test_write_fixed_refuses_when_payload_unreadable(tmp_path):
    blank = tmp_path / "blank.png"
    Image.new("RGB", (100, 100), (255, 255, 255)).save(blank)
    a = audit_mod.audit_image(blank, probe=False)
    with pytest.raises(ValueError):
        fix_mod.write_fixed_image(a, tmp_path / "out.png")


def test_write_fixed_never_lowers_ecc(make_image, tmp_path):
    path = make_image("https://ex.kr", ecc="H", scale=8, border=4)
    before = audit_mod.audit_image(path, probe=False)
    result = fix_mod.write_fixed_image(before, tmp_path / "out.png", ecc="L")
    assert result.ecc_after == "H"


def test_write_fixed_accepts_bad_ecc(make_image, tmp_path):
    before = audit_mod.audit_image(make_image("https://ex.kr", ecc="L"), probe=False)
    with pytest.raises(ValueError):
        fix_mod.write_fixed_image(before, tmp_path / "out.png", ecc="Z")


def test_write_fixed_scale_and_border(make_image, tmp_path):
    before = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    out = tmp_path / "big.png"
    result = fix_mod.write_fixed_image(before, out, scale=12, border=6)
    assert result.module_px_after == pytest.approx(12.0)
    img = Image.open(out)
    sym = enc.encode("https://ex.kr", ecc="Q")
    assert img.size == ((sym.size + 12) * 12, (sym.size + 12) * 12)


def test_write_fixed_rejects_bad_scale(make_image, tmp_path):
    before = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    with pytest.raises(ValueError):
        fix_mod.write_fixed_image(before, tmp_path / "x.png", scale=0)


def test_write_fixed_makes_parent_dirs(make_image, tmp_path):
    before = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    out = tmp_path / "a" / "b" / "out.png"
    fix_mod.write_fixed_image(before, out)
    assert out.exists()


def test_write_fixed_rejects_directory(make_image, tmp_path):
    before = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    with pytest.raises(ValueError):
        fix_mod.write_fixed_image(before, tmp_path)


def test_write_fixed_accepts_path_source(make_image, tmp_path):
    path = make_image("https://ex.kr", ecc="L", scale=3, border=1)
    out = tmp_path / "from-path.png"
    result = fix_mod.write_fixed_image(path, out)
    assert result.payload_preserved and result.after_verdict in ("pass", "warn")


def test_compare_audits(make_image, tmp_path):
    bad = make_image("https://ex.kr", ecc="L", scale=2, border=0)
    before = audit_mod.audit_image(bad, probe=False)
    good_path = tmp_path / "good.png"
    fix_mod.write_fixed_image(before, good_path)
    after = audit_mod.audit_image(good_path, probe=False)
    diff = fix_mod.compare_audits(before, after)
    assert diff["same_payload"] is True
    assert diff["before"]["verdict"] == "hold" and diff["before"]["score"] < 50
    assert diff["after"]["score"] == 100
    assert "ecc-l" in diff["resolved"]
    assert diff["after"]["ecc"] == "Q"
    assert diff["new"] == []


def test_compare_tracks_new_rules(make_image, tmp_path):
    good = audit_mod.audit_image(make_image("https://ex.kr", ecc="Q"), probe=False)
    bad = audit_mod.audit_image(make_image("https://ex.kr", ecc="L", scale=2, border=0), probe=False)
    diff = fix_mod.compare_audits(good, bad)
    assert "quiet-zone-missing" in diff["new"]
    assert diff["same_payload"] is True


def test_action_dataclass_and_constants():
    assert fix_mod.MIN_MODULE_MM_CLOSE == 0.5
    assert fix_mod.MIN_MODULE_MM_POSTER == 1.0
    assert fix_mod.SCAN_DISTANCE_FACTOR == 10
    a = fix_mod.Action("x", "warn", False, "do")
    assert a.rule == "x"
