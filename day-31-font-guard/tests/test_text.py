"""글 — 무리 나누기, HTML 에서 글자만 꺼내기, 쓰는 글 세기."""

from __future__ import annotations

import pytest

from font_guard import text as text_mod


@pytest.mark.parametrize("char,kind", [
    ("0", "digit"), ("7", "digit"),
    ("가", "hangul"), ("힣", "hangul"),
    ("ㄱ", "jamo"), ("ㅏ", "jamo"),
    ("漢", "cjk"),
    ("·", "punct"), ("—", "punct"), ("→", "arrow"),
    ("₩", "currency"), ("$", "currency"),
    ("%", "punct"), ("±", "math"), ("°", "mark"),
    ("A", "letter"), ("z", "letter"),
    (" ", "space"), ("\u00a0", "space"), ("\t", "space"),
    ("\x07", "control"), ("\x7f", "control"),
    ("😀", "emoji"), ("\ufe0f", "variation"),
    ("é", "letter"),
    ("\ue000", "private"),
])
def test_classify(char, kind):
    assert text_mod.classify(ord(char)) == kind


def test_combining_mark():
    assert text_mod.classify(ord("\u0301")) == "combining"


def test_is_hangul_and_jamo():
    assert text_mod.is_hangul_syllable(0xAC00) is True
    assert text_mod.is_hangul_syllable(0xD7A4) is False
    assert text_mod.is_jamo(0x3131) is True
    assert text_mod.is_jamo(0x0041) is False


def test_jamo_ranges_cover_compat_and_extended():
    assert text_mod.is_jamo(0x1100) is True
    assert text_mod.is_jamo(0xA960) is True
    assert text_mod.is_jamo(0xD7B0) is True


def test_extract_html_text_strips_script_and_style():
    html = """<html><head><style>p{color:red}</style>
    <script>var x = 1;</script></head>
    <body><p>가격 &nbsp;₩12,000 &amp; 배송</p><!-- 주석 --></body></html>"""
    out = text_mod.extract_html_text(html)
    assert "가격" in out
    assert "₩12,000" in out
    assert "&" in out
    assert "color:red" not in out
    assert "var x" not in out
    assert "주석" not in out


def test_looks_like_html():
    assert text_mod.looks_like_html("<div>x</div>") is True
    assert text_mod.looks_like_html("그냥 글") is False


def test_profile_counts_and_unique():
    profile = text_mod.profile_text("가나다 12 12")
    assert profile.total_chars == 9
    assert profile.unique == 5           # 가 나 다 1 2 (공백 제외)
    assert profile.classes()["digit"] == 4
    assert profile.classes()["space"] == 2
    assert profile.codepoints[ord("1")] == 2


def test_profile_excludes_control_from_codepoints():
    profile = text_mod.profile_text("a\x00b")
    assert ord("\x00") not in profile.codepoints
    assert profile.counts["control"] == 1


def test_required_groups_only_used():
    profile = text_mod.profile_text("₩1 · 가")
    groups = text_mod.required_groups(profile)
    assert "currency" in groups and "digit" in groups
    assert "emoji" not in groups


def test_sample_shortens():
    codes = [ord("A") + index for index in range(20)]
    out = text_mod.sample(codes, 5)
    assert out.startswith("ABCDE")
    assert "…+15" in out
    assert text_mod.sample([ord("A")], 5) == "A"


def test_describe_code():
    assert "U+0041" in text_mod.describe_code(0x41)
    assert "U+0007" in text_mod.describe_code(0x07)


def test_load_text_from_file(tmp_path):
    path = tmp_path / "page.html"
    path.write_text("<p>한글 &amp; 숫자 123</p>", encoding="utf-8")
    assert text_mod.load_text(str(path)) == "한글 & 숫자 123"


def test_load_text_plain_file(tmp_path):
    path = tmp_path / "words.txt"
    path.write_text("그냥 글 123", encoding="utf-8")
    assert text_mod.load_text(str(path)) == "그냥 글 123"


def test_load_text_string_passthrough():
    assert text_mod.load_text("가격 ₩12,000") == "가격 ₩12,000"


def test_normalization_note_detects_jamo():
    decomposed = "한".encode("utf-8")
    nfd = "한"
    import unicodedata
    nfd = unicodedata.normalize("NFD", "한")
    note = text_mod.normalization_note(nfd)
    assert note["is_nfc"] is False
    assert note["is_nfd"] is True
    assert note["jamo_in_nfd"] == 3
    assert text_mod.normalization_note("한")["is_nfc"] is True
    assert decomposed


def test_is_private_use():
    assert text_mod.is_private_use(0xE000) is True
    assert text_mod.is_private_use(0x0041) is False


def test_is_variation_selector():
    assert text_mod.is_variation_selector(0xFE0F) is True
    assert text_mod.is_variation_selector(0x0041) is False
