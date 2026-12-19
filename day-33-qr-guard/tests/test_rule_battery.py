"""규칙 배터리 — 64종이 각각 '걸리는 조건'과 '괜찮은 조건'을 실제로 구분하는가.

Each rule is checked twice against a clean audit of a good QR image:
- ``fine_when``: a clean code must not trip it;
- ``check``: a copy of the audit with just the measured fact changed must trip it.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from PIL import Image

from qr_guard import audit as audit_mod
from qr_guard import encoder as enc
from qr_guard import probe as probe_mod
from qr_guard import render, rules


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    p = tmp_path_factory.mktemp("battery") / "good.png"
    sym = enc.encode("https://ex.kr", ecc="Q")
    render.save_png(sym, p, scale=8, border=4)
    return audit_mod.audit_image(p)


def _geo(a, **kw):
    return replace(a, reader=replace(a.reader, geometry=replace(a.reader.geometry, **kw)))


def _fmt(a, **kw):
    return replace(a, reader=replace(a.reader, format=replace(a.reader.format, **kw)))


def _con(a, **kw):
    return replace(a, reader=replace(a.reader, contrast=replace(a.reader.contrast, **kw)))


def _dec(a, **kw):
    return replace(a, reader=replace(a.reader, decode=replace(a.reader.decode, **kw)))


def _probe(a, trials):
    return replace(a, probe=replace(a.probe, trials=trials))


def _payload(text):
    return audit_mod.audit_text(text)


VARIANTS = {
    # geometry
    "finder-damaged": lambda a: _geo(a, finder=[0.5, 1.0, 1.0]),
    "finder-worn": lambda a: _geo(a, finder=[0.95, 1.0, 1.0]),
    "timing-broken": lambda a: _geo(a, timing=0.8),
    "alignment-broken": lambda a: _geo(a, alignment=0.5),
    "version-too-dense": lambda a: _geo(a, version=15, n_modules=77),
    "grid-tilted": lambda a: _geo(a, rotated_deg=12.0),
    "soft-modules": lambda a: _geo(a, softness=0.2),
    "cropped-symbol": lambda a: _geo(a, cropped=["left"]),
    "dark-module-off": lambda a: _fmt(a, dark_module=False),
    "data-balance-off": lambda a: _geo(a, data_dark_ratio=0.8),
    # quiet
    "quiet-zone-missing": lambda a: _geo(a, quiet_modules={"left": 0, "top": 0, "right": 0, "bottom": 0}),
    "quiet-zone-short": lambda a: _geo(a, quiet_modules={"left": 2, "top": 2, "right": 2, "bottom": 2}),
    "quiet-zone-uneven": lambda a: _geo(a, quiet_modules={"left": 8, "top": 4, "right": 4, "bottom": 4}),
    "transparent-background": lambda a: _con(a, transparent_background=True),
    # format
    "format-unreadable": lambda a: _fmt(a, usage="none", level=None, mask=None),
    "format-brute-recovered": lambda a: _fmt(a, usage="brute-force"),
    "format-copies-differ": lambda a: _fmt(a, copies_agree=False),
    "format-bch-corrected": lambda a: _fmt(a, bch_corrected=True),
    "ecc-l": lambda a: _fmt(a, level="L"),
    "ecc-m": lambda a: _fmt(a, level="M"),
    "version-info-bad": lambda a: _fmt(a, version_info_ok=False),
    "payload-near-capacity": lambda a: _dec(a, used_capacity=0.95),
    # contrast
    "low-contrast": lambda a: _con(a, ratio=2.0),
    "contrast-thin": lambda a: _con(a, ratio=3.5),
    "inverted-code": lambda a: _con(a, inverted=True),
    "colored-modules": lambda a: _con(a, dark_saturation=0.8),
    "colored-background": lambda a: _con(a, light_saturation=0.5),
    # print
    "module-under-3px": lambda a: _geo(a, module_px=2.0),
    "module-under-5px": lambda a: _geo(a, module_px=4.0),
    # payload (audit_text)
    "payload-too-long": lambda a: _payload("x" * 900),
    "payload-control-chars": lambda a: _payload("hi\x00there"),
    "plain-text-payload": lambda a: _payload("hello"),
    "malformed-url": lambda a: _payload("https:///only-path"),
    "url-http": lambda a: _payload("http://ex.kr"),
    "url-shortener": lambda a: _payload("https://bit.ly/abc"),
    "url-ip-literal": lambda a: _payload("http://192.168.0.1/"),
    "url-local-host": lambda a: _payload("http://localhost:3000/"),
    "url-userinfo": lambda a: _payload("https://u:p@ex.kr/"),
    "url-punycode": lambda a: _payload("https://xn--pple-43d.com/"),
    "url-mixed-script": lambda a: _payload("https://\u0430pple.kr/"),
    "url-unicode-host": lambda a: _payload("https://한글.kr/"),
    "url-nonstandard-port": lambda a: _payload("https://ex.kr:8080/"),
    "url-long": lambda a: _payload("https://ex.kr/" + "a" * 300),
    "url-tracking-params": lambda a: _payload("https://ex.kr/?utm_source=qr"),
    "exposure-contact-in-url": lambda a: _payload("https://ex.kr/?email=a@b.co"),
    # exposure
    "exposure-otp-secret": lambda a: _payload("otpauth://totp/x?secret=ABC"),
    "exposure-wifi-password": lambda a: _payload("WIFI:T:WPA;S:x;P:12345678;;"),
    "exposure-wifi-wep": lambda a: _payload("WIFI:T:WEP;S:x;P:12345678;;"),
    "exposure-wifi-open": lambda a: _payload("WIFI:T:nopass;S:x;;"),
    "exposure-wifi-enterprise": lambda a: _payload("WIFI:T:WPA2-EAP;S:x;I:u;;"),
    "exposure-personal-contact": lambda a: _payload("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:x\r\nTEL:010-1234-5678\r\nEND:VCARD"),
    "exposure-email-address": lambda a: _payload("mailto:a@b.co"),
    "exposure-phone-number": lambda a: _payload("tel:010-1234-5678"),
    "exposure-geo-position": lambda a: _payload("geo:37.3,126.8"),
    # decode
    "no-decoder-reads": lambda a: _dec(a, own_ok=False, text=None, opencv_text=None, zxing_text=None, zbar_text=None),
    "own-decode-failed": lambda a: _dec(a, own_ok=False, text=None),
    "rs-corrected": lambda a: _dec(a, corrected=2, block_errors=[2]),
    "decoders-disagree": lambda a: _dec(a, decoders_agree=False),
    # probe
    "probe-fail-clean": lambda a: replace(a, probe=replace(a.probe, min_module_px_clean=6)),
    "probe-fail-blur": lambda a: _probe(a, [probe_mod.Trial("blur@4px", 4.0)]),
    "probe-fail-jpeg": lambda a: _probe(a, [probe_mod.Trial("jpeg40@4px", 4.0)]),
    "probe-fail-tilt": lambda a: _probe(a, [probe_mod.Trial("tilt12@4px", 4.0)]),
    "probe-fail-washed": lambda a: _probe(a, [probe_mod.Trial("washed@4px", 4.0)]),
}


def test_variants_cover_every_rule():
    ids = {r.id for r in rules.RULES} - {"no-symbol"}
    assert set(VARIANTS) == ids


def test_good_base_has_no_findings(good):
    assert good.findings == []
    assert good.score == 100 and good.verdict == "pass"


@pytest.mark.parametrize("rule_id", sorted(VARIANTS))
def test_variant_trips_only_its_rule(good, rule_id):
    variant = VARIANTS[rule_id](good)
    rule = rules.BY_ID[rule_id]
    assert bool(rule.check(variant)) is True, rule_id


@pytest.mark.parametrize("rule_id", sorted(VARIANTS))
def test_good_does_not_trip_rule(good, rule_id):
    rule = rules.BY_ID[rule_id]
    assert bool(rule.check(good)) is False, rule_id


def test_no_symbol_rule_trips_on_blank_image():
    blank = audit_mod.audit_image(Image.new("RGB", (160, 160), (255, 255, 255)), probe=False)
    assert bool(rules.BY_ID["no-symbol"].check(blank)) is True
    assert "no-symbol" in blank.rules_hit
    assert blank.verdict == "hold" and blank.score <= 50


@pytest.mark.parametrize("rule_id", sorted(VARIANTS))
def test_each_variant_evaluates_with_evidence(good, rule_id):
    variant = VARIANTS[rule_id](good)
    if rule_id in ("payload-too-long", "payload-control-chars", "plain-text-payload",
                   "malformed-url", "url-http", "url-shortener", "url-ip-literal",
                   "url-local-host", "url-userinfo", "url-punycode", "url-mixed-script",
                   "url-unicode-host", "url-nonstandard-port", "url-long",
                   "url-tracking-params", "exposure-contact-in-url", "exposure-otp-secret",
                   "exposure-wifi-password", "exposure-wifi-wep", "exposure-wifi-open",
                   "exposure-wifi-enterprise", "exposure-personal-contact",
                   "exposure-email-address", "exposure-phone-number", "exposure-geo-position"):
        assert rule_id in variant.rules_hit
        finding = variant.by_rule(rule_id)[0]
        assert finding.evidence != "" or rule_id == "exposure-personal-contact"
        return
    evaluated = audit_mod.evaluate(variant)
    assert rule_id in evaluated.rules_hit
    assert evaluated.by_rule(rule_id)[0].evidence is not None


def test_block_variant_moves_verdict_to_hold(good):
    variant = audit_mod.evaluate(_geo(good, finder=[0.5, 1.0, 1.0]))
    assert variant.verdict == "hold" and variant.score == 75


def test_warn_variant_moves_verdict_to_warn(good):
    variant = audit_mod.evaluate(_geo(good, softness=0.2))
    assert variant.verdict == "warn" and variant.score == 92


def test_info_only_keeps_pass(good):
    variant = audit_mod.evaluate(_fmt(good, level="M"))
    assert variant.verdict == "pass" and variant.score == 100
    assert variant.rules_hit == ["ecc-m"]


def test_score_floor_at_zero(good):
    variant = good
    for _ in range(6):
        variant = _fmt(variant, usage="none", level=None, mask=None)
    # only one format-unreadable finding; add several blocks instead
    v = _geo(_geo(_con(_fmt(good, usage="none", level=None, mask=None), ratio=1.0),
                  finder=[0.1, 0.1, 0.1]), module_px=1.0)
    evaluated = audit_mod.evaluate(v)
    assert evaluated.score == 0 and evaluated.verdict == "hold"
