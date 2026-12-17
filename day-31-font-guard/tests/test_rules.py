"""규칙 배터리 — 74종이 각각 **실제로 걸리는지**, 그리고 걸릴 때만 걸리는지."""

from __future__ import annotations

import shutil

import pytest
from fontTools.ttLib import TTCollection, TTFont

from conftest import KOREAN_TEXT, LATIN_TEXT, make_font, mutate
from font_guard import rules as rules_mod
from helpers import build, rules_of

SEEN: set[str] = set()


def hit(tmp_path, css, **kwargs):
    found = rules_of(tmp_path, css, **kwargs)
    SEEN.update(found)
    return found


def css_one(src="url('fonts/a.woff2') format('woff2')", extra="", family="Test Sans",
            stack=None, body_extra=""):
    stack_text = stack or f"'{family}', system-ui, sans-serif"
    return (f"@font-face {{ font-family: '{family}'; font-style: normal; font-weight: 400; "
            f"font-display: swap; src: {src}; {extra} }}\n"
            f"body {{ font-family: {stack_text}; {body_extra} }}\n")


@pytest.fixture()
def base(tmp_path):
    return make_font(tmp_path / "base.ttf", text=LATIN_TEXT + "·₩", flavor="woff2")


# --------------------------------------------------------------------- 형식
def test_fmt_clean_font_has_no_format_findings(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The 0123")
    assert {"fmt-unreadable", "fmt-damaged", "fmt-no-woff2", "fmt-legacy-format"} & found == set()


def test_fmt_unreadable(tmp_path):
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / "a.woff2").write_bytes(b"not a font at all")
    assert "fmt-unreadable" in hit(tmp_path, css_one(), text="The")


def test_fmt_missing_table(tmp_path):
    font = make_font(tmp_path / "m.ttf", text="The 0123")
    broken = mutate(font, tmp_path / "m2.ttf", lambda f: f.__delitem__("cmap"))
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": broken}, text="The")
    assert "fmt-missing-table" in found


def test_fmt_damaged(tmp_path):
    font = make_font(tmp_path / "d.ttf", text="The 0123")
    data = font.read_bytes()
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / "a.ttf").write_bytes(data[:-120])
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), text="The")
    assert "fmt-damaged" in found


def test_fmt_collection(tmp_path):
    font = make_font(tmp_path / "c.ttf", text="The 0123")
    collection = TTCollection()
    collection.fonts = [TTFont(str(font)), TTFont(str(font))]
    path = tmp_path / "c.ttc"
    collection.save(str(path))
    found = hit(tmp_path, css_one("url('fonts/a.ttc')"), fonts={"fonts/a.ttc": path},
                text="The")
    assert "fmt-collection" in found


def test_fmt_legacy_format(tmp_path):
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / "a.eot").write_bytes(b"\x00" * 40)
    found = hit(tmp_path, css_one("url('fonts/a.eot') format('embedded-opentype')"), text="The")
    assert "fmt-legacy-format" in found


def test_fmt_no_woff2_and_woff1_only(tmp_path, base):
    ttf = make_font(tmp_path / "t.ttf", text=LATIN_TEXT)
    found = hit(tmp_path, css_one("url('fonts/a.ttf') format('truetype')"),
                fonts={"fonts/a.ttf": ttf}, text="The")
    assert "fmt-no-woff2" in found
    woff = make_font(tmp_path / "w.woff", text=LATIN_TEXT, flavor="woff")
    found = hit(tmp_path, css_one("url('fonts/a.woff') format('woff')"),
                fonts={"fonts/a.woff": woff}, text="The")
    assert "fmt-woff1-only" in found


def test_fmt_oversize(tmp_path, base):
    padded = tmp_path / "big.woff2"
    padded.write_bytes(base.read_bytes() + b"\x00" * (500 * 1024))
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": padded}, text="The")
    assert "fmt-oversize" in found


def test_fmt_unknown_flavor(tmp_path):
    font = make_font(tmp_path / "u.ttf", text="The 0123")
    data = bytearray(font.read_bytes())
    data[0:4] = b"true"
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / "a.ttf").write_bytes(bytes(data))
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), text="The")
    assert "fmt-unknown-flavor" in found


# --------------------------------------------------------------------- 글자
def test_cov_missing_text_and_groups(tmp_path):
    font = make_font(tmp_path / "a.woff2", text="The quick", flavor="woff2")
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": font},
                text="The ₩12 · → quick 漢")
    assert {"cov-missing-text", "cov-missing-digit", "cov-missing-currency",
            "cov-missing-punct", "cov-missing-arrow", "cov-system-fallback"} <= found


def test_cov_missing_hangul(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="가격 12")
    assert "cov-missing-hangul" in found


def test_cov_missing_space(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The0123")
    trimmed = mutate(font, tmp_path / "b.ttf", lambda f: [
        table.cmap.pop(0x20, None) for table in f["cmap"].tables if table.isUnicode()])
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": trimmed},
                text="The 0123")
    assert "cov-missing-space" in found


def test_cov_missing_emoji(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The 😀")
    assert "cov-missing-emoji" in found


def test_cov_private_use(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The \ue000")
    assert "cov-private-use" in found


def test_cov_jamo_required(tmp_path, base):
    import unicodedata
    nfd = unicodedata.normalize("NFD", "한글")
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The " + nfd)
    assert "cov-jamo-required" in found


def test_cov_notdef_mapped(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The 0123")
    notdef = mutate(font, tmp_path / "b.ttf", lambda f: [
        table.cmap.update({0x54: ".notdef"}) for table in f["cmap"].tables if table.isUnicode()])
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": notdef},
                text="The")
    assert "cov-notdef-mapped" in found


def test_cov_hangul_partial(tmp_path):
    font = make_font(tmp_path / "k.ttf", text=KOREAN_TEXT, family="K")
    css = css_one("url('fonts/k.ttf')", family="K")
    found = hit(tmp_path, css, fonts={"fonts/k.ttf": font}, text=KOREAN_TEXT)
    assert "cov-hangul-partial" in found


def test_cov_latin_basic_missing(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The quick brown 0123")
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font},
                text="The quick Z")
    assert "cov-latin-basic-missing" in found


def test_cov_vs16(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The \u2764\ufe0f")
    assert "cov-vs16-required" in found


# --------------------------------------------------------------------- 글리프
def test_gly_empty_glyph(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The 0123", empty_chars="0")
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font},
                text="The 0123")
    assert "gly-empty-glyph" in found


def test_gly_zero_advance(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The 0123", zero_width_chars="1")
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font},
                text="The 0123")
    assert "gly-zero-advance" in found


def test_gly_not_checkable(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The 0123")
    assert "gly-not-checkable" in found


def test_gly_digits_nontabular(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="0 1 2 3 4 5 6 7 8 9", default_width=500)
    uneven = mutate(font, tmp_path / "b.ttf", lambda f: None)

    def change(font):
        glyf = font["glyf"]
        hmtx = font["hmtx"]
        for index, char in enumerate("0123456789"):
            name = font.getBestCmap()[ord(char)]
            hmtx[name] = (400 + index * 30, 0)
        font["hmtx"] = hmtx
    uneven = mutate(font, tmp_path / "b.ttf", change)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": uneven},
                text="0123")
    assert "gly-digits-nontabular" in found


def test_gly_unmapped_majority(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", extra_glyphs=20)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font},
                text="The")
    assert "gly-unmapped-majority" in found


def test_gly_fixedpitch_lie(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The 0123", fixed_pitch=1, default_width=500)
    def change(font):
        hmtx = font["hmtx"]
        for name in list(hmtx.metrics)[:4]:
            hmtx[name] = (700, 0)
        font["hmtx"] = hmtx
    varied = mutate(font, tmp_path / "b.ttf", change)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": varied},
                text="The 0123")
    assert "gly-fixedpitch-lie" in found


# --------------------------------------------------------------------- 지표
def test_met_upm_unusual(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", upm=1234)
    assert "met-upm-unusual" in hit(tmp_path, css_one("url('fonts/a.ttf')"),
                                    fonts={"fonts/a.ttf": font}, text="The")


def test_met_win_clip(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", typo_ascent=900, win_ascent=800)
    assert "met-win-clip" in hit(tmp_path, css_one("url('fonts/a.ttf')"),
                                 fonts={"fonts/a.ttf": font}, text="The")


def test_met_typo_zero(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", typo_ascent=0)
    assert "met-typo-zero" in hit(tmp_path, css_one("url('fonts/a.ttf')"),
                                  fonts={"fonts/a.ttf": font}, text="The")


def test_met_linegap_huge(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", typo_line_gap=300)
    assert "met-linegap-huge" in hit(tmp_path, css_one("url('fonts/a.ttf')"),
                                     fonts={"fonts/a.ttf": font}, text="The")


def test_met_capheight_missing(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    def change(font):
        font["OS/2"].sCapHeight = 0
    bare = mutate(font, tmp_path / "b.ttf", change)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": bare}, text="The")
    assert "met-capheight-missing" in found
    assert "met-xheight-missing" not in found


def test_met_xheight_missing(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    def change(font):
        font["OS/2"].sxHeight = 0
    bare = mutate(font, tmp_path / "b.ttf", change)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": bare}, text="The")
    assert "met-xheight-missing" in found
    assert "met-capheight-missing" not in found


def test_met_italic_angle(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", italic=True)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font}, text="The")
    assert "met-italic-angle-mismatch" in found


def test_met_vmetrics_missing(tmp_path):
    font = make_font(tmp_path / "k.ttf", text=KOREAN_TEXT, family="K")
    found = hit(tmp_path, css_one("url('fonts/k.ttf')", family="K"),
                fonts={"fonts/k.ttf": font}, text=KOREAN_TEXT)
    assert "met-vmetrics-missing" in found


def test_met_bbox_zero(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    def change(font):
        font["head"].xMax = 0
        font["head"].yMax = 0
    flat = mutate(font, tmp_path / "b.ttf", change)
    assert "met-bbox-zero" in hit(tmp_path, css_one("url('fonts/a.ttf')"),
                                  fonts={"fonts/a.ttf": flat}, text="The")


# --------------------------------------------------------------------- 무게
def test_wt_css_vs_face(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", weight=400)
    css = css_one("url('fonts/a.ttf')", extra="font-weight: 500;")
    assert "wt-css-vs-face" in hit(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")


def test_wt_no_bold_and_italic(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    html = "<h1>The</h1><p><em>The</em></p>"
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font},
                html=html)
    assert "wt-no-bold" in found
    assert "wt-no-italic" in found


def test_wt_weightclass_invalid(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", weight=250)
    css = css_one("url('fonts/a.ttf')", extra="font-weight: 250;")
    assert "wt-weightclass-invalid" in hit(tmp_path, css, fonts={"fonts/a.ttf": font},
                                           text="The")


def test_wt_name_mismatch(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", subfamily="Bold", weight=400)
    css = css_one("url('fonts/a.ttf')", extra="font-weight: 400;")
    assert "wt-name-mismatch" in hit(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")


def test_wt_variable_out_of_range(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", axes={"wght": (400, 400, 700)})
    css = css_one("url('fonts/a.ttf')", extra="font-weight: 100 900;")
    assert "wt-variable-out-of-range" in hit(tmp_path, css, fonts={"fonts/a.ttf": font},
                                             text="The")


def test_wt_variable_no_range(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", axes={"wght": (100, 400, 900)})
    css = css_one("url('fonts/a.ttf')", extra="font-weight: 500;")
    assert "wt-variable-no-range" in hit(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")


def test_wt_duplicate_face(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    css = (css_one("url('fonts/a.ttf')", extra="font-weight: 400;")
           + css_one("url('fonts/a.ttf')", extra="font-weight: 400;"))
    assert "wt-duplicate-face" in hit(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")


def test_wt_too_many_faces(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The")
    css = "".join(css_one("url('fonts/a.ttf')", extra=f"font-weight: {400 + 10 * i};")
                  for i in range(7))
    assert "wt-too-many-faces" in hit(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")


def test_wt_synthetic_oblique(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", italic=True)
    css = css_one("url('fonts/a.ttf')", extra="font-style: oblique;")
    assert "wt-synthetic-oblique" in hit(tmp_path, css, fonts={"fonts/a.ttf": font}, text="The")


# ------------------------------------------------------------------ 라이선스
@pytest.mark.parametrize("fs_type,rule", [
    (0x0002, "lic-no-embedding"),
    (0x0004, "lic-preview-print"),
    (0x0008, "lic-editable"),
    (0x0100, "lic-bitmap-only"),
])
def test_lic_fs_type(tmp_path, fs_type, rule):
    font = make_font(tmp_path / "a.ttf", text="The", fs_type=fs_type)
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font}, text="The")
    assert rule in found


def test_lic_missing_strings(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The", license_text=None, license_url=None,
                     copyright_text=None, vendor="")
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font}, text="The")
    assert {"lic-no-license-text", "lic-no-license-url", "lic-no-copyright",
            "lic-vendor-unknown"} <= found


def test_lic_reserved_name_and_rights_reserved(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="The",
                     copyright_text="Copyright 2026. Reserved Font Name 'Test'. "
                                    "All rights reserved.",
                     license_text="SIL OFL 1.1")
    found = hit(tmp_path, css_one("url('fonts/a.ttf')"), fonts={"fonts/a.ttf": font}, text="The")
    assert "lic-reserved-name" in found
    assert "lic-rights-reserved" in found


# ----------------------------------------------------------------------- CSS
def test_css_no_fontface(tmp_path):
    found = hit(tmp_path, "body { font-family: 'Test Sans'; }", text="The")
    assert "css-no-fontface" in found
    assert "css-no-fallback" in found


def test_css_src_missing(tmp_path):
    found = hit(tmp_path, css_one("url('fonts/none.woff2')"), text="The")
    assert "css-src-missing" in found


def test_css_src_no_format(tmp_path, base):
    found = hit(tmp_path, css_one("url('fonts/a.woff2')"), fonts={"fonts/a.woff2": base},
                text="The")
    assert "css-src-no-format" in found


def test_css_src_order(tmp_path, base):
    font = make_font(tmp_path / "a.woff", text=LATIN_TEXT + "·₩", flavor="woff")
    css = css_one("url('fonts/a.woff') format('woff'), url('fonts/a.woff2') format('woff2')")
    found = hit(tmp_path, css, fonts={"fonts/a.woff2": base, "fonts/a.woff": font}, text="The")
    assert "css-src-order" in found


def test_css_local_first(tmp_path, base):
    css = css_one("local('Test Sans'), url('fonts/a.woff2') format('woff2')")
    found = hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")
    assert "css-local-first" in found


def test_css_no_display(tmp_path, base):
    css = ("@font-face { font-family: 'Test Sans'; src: url('fonts/a.woff2') format('woff2'); }\n"
           "body { font-family: 'Test Sans', sans-serif; }\n")
    assert "css-no-display" in hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")


def test_css_display_block(tmp_path, base):
    css = css_one(extra="font-display: block;")
    assert "css-display-block" in hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")


def test_css_range_invalid(tmp_path, base):
    css = css_one(extra="unicode-range: U+ZZZZ;")
    assert "css-range-invalid" in hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")


def test_css_range_narrow(tmp_path, base):
    css = css_one(extra="unicode-range: U+AC00-D7A3;")
    assert "css-range-narrow" in hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")


def test_css_no_fallback(tmp_path, base):
    css = css_one(stack="'Test Sans'")
    assert "css-no-fallback" in hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")


def test_css_format_hint_wrong(tmp_path, base):
    css = css_one("url('fonts/a.woff2') format('truetype')")
    assert "css-format-hint-wrong" in hit(tmp_path, css, fonts={"fonts/a.woff2": base}, text="The")


def test_css_weight_range_invalid(tmp_path, base):
    css = css_one(extra="font-weight: 400 700 900;")
    assert "css-weight-range-invalid" in hit(tmp_path, css, fonts={"fonts/a.woff2": base},
                                            text="The")


def test_css_no_preload(tmp_path, base):
    found = hit(tmp_path, css_one(), fonts={"fonts/a.woff2": base}, text="The")
    assert "css-no-preload" in found


def test_css_remote_host(tmp_path):
    css = css_one("url('https://cdn.example.com/a.woff2') format('woff2')")
    found = hit(tmp_path, css, text="The")
    assert "css-remote-host" in found
    assert "css-src-missing" in found


# ------------------------------------------------------------------ 카탈로그
def test_battery_hits_every_rule():
    missing = sorted(set(rules_mod.RULES) - SEEN)
    assert not missing, f"한 번도 안 걸린 규칙: {missing}"


def test_catalog_counts():
    counts = rules_mod.catalog_counts()
    assert sum(counts.values()) == len(rules_mod.RULE_LIST)
    assert set(counts) == set(rules_mod.AREA_LABEL)


def test_every_rule_has_text():
    for spec in rules_mod.RULE_LIST:
        assert spec.title and spec.why and spec.fine_when and spec.fix
        assert spec.severity in ("block", "warn", "note")
