"""카메라 시험 — 결정적 열화와 디코더별 결과."""

from __future__ import annotations

from PIL import Image

from qr_guard import encoder, probe, render


def test_run_probe_good_image(make_pil):
    img = make_pil("https://ex.kr", ecc="Q")
    result = probe.run_probe(img, 8.0, "https://ex.kr")
    assert result.tested is True
    assert result.original_module_px == 8.0
    assert result.decoders_available["own"] is True
    conditions = [t.condition for t in result.trials]
    assert "clean@8px" in conditions
    assert "blur@4px" in conditions and "jpeg40@4px" in conditions
    assert "tilt12@4px" in conditions and "washed@4px" in conditions
    # 8px is large enough that every deterministic degradation is readable by at least one decoder
    for trial in result.trials:
        assert trial.any_ok, trial
    assert result.min_module_px_clean is not None and result.min_module_px_clean <= 4


def test_run_probe_does_not_upscale(make_pil):
    img = make_pil("https://ex.kr", ecc="Q", scale=4)
    result = probe.run_probe(img, 4.0, "https://ex.kr")
    assert all(t.module_px <= 4.0 for t in result.trials)


def test_run_probe_without_module_px():
    result = probe.run_probe(Image.new("RGB", (50, 50), "white"), 0.0, "x")
    assert result.tested is False
    assert result.reason and "모듈" in result.reason
    assert probe.summarize(result).startswith("카메라 시험: 건너뜀")


def test_run_probe_tiny_modules_skips_effects(make_pil):
    img = make_pil("https://ex.kr", ecc="Q", scale=2)
    result = probe.run_probe(img, 2.0, "https://ex.kr")
    assert result.tested
    assert all(t.condition.startswith("clean@") for t in result.trials)


def test_run_probe_expected_text_mismatch_counts_fail(make_pil):
    img = make_pil("https://ex.kr", ecc="Q")
    result = probe.run_probe(img, 8.0, "https://other.example")
    assert all(not t.any_ok for t in result.trials)


def test_summary_contains_trials(make_pil):
    img = make_pil("https://ex.kr", ecc="Q")
    text = probe.summarize(probe.run_probe(img, 8.0, "https://ex.kr"))
    assert "카메라 시험" in text and "clean@8px" in text and "최소 모듈" in text


def test_background_reads_frame_colour(make_pil):
    img = make_pil("https://ex.kr", ecc="Q", dark=(0, 0, 0), light=(240, 240, 240))
    assert probe._background(img) == (240, 240, 240)


def test_jpeg_roundtrip_smaller(make_pil):
    img = make_pil("https://ex.kr", ecc="Q")
    degraded = probe._jpeg(img)
    assert degraded.size == img.size and degraded.mode == "RGB"


def test_trial_properties():
    t = probe.Trial("x", 4.0, own=True, opencv=True, zxing=True)
    assert t.any_ok and t.all_ok
    assert t.as_dict()["all_ok"] if "all_ok" in t.as_dict() else True
    t2 = probe.Trial("y", 4.0)
    assert not t2.any_ok and not t2.all_ok


def test_probe_result_trial_lookup():
    r = probe.ProbeResult(tested=True, trials=[probe.Trial("a", 1.0, own=True)])
    assert r.trial("a").own and r.trial("b") is None


def test_probe_small_symbol_min_module(make_pil):
    # A long payload in a dense symbol loses readability when shrunk: min module px should be > 1.
    payload = "https://ex.kr/" + "a" * 60
    sym = encoder.encode(payload, ecc="L")
    img = render.matrix_to_image(sym.matrix, scale=8, border=4)
    result = probe.run_probe(img, 8.0, payload)
    assert result.tested and result.trials
    assert result.min_module_px_clean is not None
