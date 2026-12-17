"""CSS — @font-face 여섯 가지 약속을 읽는가, 그리고 틀린 것을 틀렸다고 하는가."""

from __future__ import annotations

import pytest

from font_guard import css as css_mod


def test_parse_simple_face():
    sheet = css_mod.parse_css("""
    @font-face {
      font-family: 'Test Sans';
      src: url('fonts/a.woff2') format('woff2');
      font-weight: 500;
      font-style: normal;
      font-display: swap;
      unicode-range: U+AC00-D7A3, U+20-7E;
    }
    """)
    face = sheet.faces[0]
    assert face.family == "Test Sans"
    assert face.weight == (500, 500)
    assert face.display == "swap"
    assert face.unicode_ranges == [(0x20, 0x7E), (0xAC00, 0xD7A3)]
    assert face.formats == ["woff2"]
    assert face.covers_codepoint(0xAC01) is True
    assert face.covers_codepoint(0x41) is True
    assert face.covers_codepoint(0x1F600) is False


def test_comment_removed_and_multiple_faces():
    sheet = css_mod.parse_css("""
    /* 첫 번째 */
    @font-face { font-family: A; src: url(a.woff2); }
    /* 두 번째 */
    @font-face { font-family: B; src: url(b.woff2); }
    """)
    assert [face.family for face in sheet.faces] == ["A", "B"]


def test_src_with_local_and_formats():
    face = css_mod.parse_src("local('Noto Sans'), url('a.woff2?v=2') format('woff2'), url(a.ttf)")
    assert face[0].kind == "local"
    assert face[1].format == "woff2"
    assert face[1].format_guess == "woff2"
    assert face[2].format_guess == "truetype"


def test_src_unknown_entry_is_flagged():
    sources = css_mod.parse_src("url('a.woff2'), garbage")
    assert sources[-1].ok is False


def test_src_empty_url():
    sources = css_mod.parse_src("url('')")
    assert sources[0].ok is False


@pytest.mark.parametrize("raw,expected", [
    ("U+0-7F", [(0, 0x7F)]),
    ("u+20", [(0x20, 0x20)]),
    ("U+4??", [(0x400, 0x4FF)]),
    ("U+AC00-D7A3, U+1100-11FF", [(0x1100, 0x11FF), (0xAC00, 0xD7A3)]),
])
def test_unicode_range_valid(raw, expected):
    ranges, invalid = css_mod.parse_unicode_range(raw)
    assert invalid == []
    assert ranges == expected


@pytest.mark.parametrize("raw", ["U+", "U+GG", "U+D7A3-AC00", "abc", "U+4??-5??"])
def test_unicode_range_invalid(raw):
    _, invalid = css_mod.parse_unicode_range(raw)
    assert invalid


def test_weight_range_and_keywords():
    assert css_mod._weight("bold") == ((700, 700), [])
    assert css_mod._weight("normal") == ((400, 400), [])
    assert css_mod._weight("100 900") == ((100, 900), [])
    weight, problems = css_mod._weight("400, 700")
    assert weight == (400, 700)
    assert problems


def test_weight_reversed_is_reported():
    weight, problems = css_mod._weight("900 100")
    assert weight == (100, 900)
    assert any("뒤집" in problem for problem in problems)


def test_weight_out_of_range():
    _, problems = css_mod._weight("1200")
    assert any("1~1000" in problem for problem in problems)


def test_weight_unreadable():
    _, problems = css_mod._weight("heavyish")
    assert problems


def test_face_missing_family_and_src():
    sheet = css_mod.parse_css("@font-face { font-weight: 400; }")
    face = sheet.faces[0]
    assert face.family == ""
    assert any("font-family" in problem for problem in face.problems)
    assert any("src" in problem for problem in face.problems)


def test_face_multiple_families_is_problem():
    sheet = css_mod.parse_css("@font-face { font-family: A, B; src: url(a.woff2); }")
    assert sheet.faces[0].family == "A"
    assert any("여러 개" in problem for problem in sheet.faces[0].problems)


def test_family_stack_outside_font_face():
    sheet = css_mod.parse_css("""
    @font-face { font-family: 'Test Sans'; src: url(a.woff2); }
    body { font-family: 'Test Sans', system-ui, sans-serif; }
    h1 { font-family: 'Other', serif; }
    """)
    assert sheet.stacks == [["Test Sans", "system-ui", "sans-serif"], ["Other", "serif"]]


def test_family_inside_fontface_not_a_stack():
    sheet = css_mod.parse_css("@font-face { font-family: 'Only'; src: url(a.woff2); }")
    assert sheet.stacks == []


def test_nested_braces_in_face_body():
    sheet = css_mod.parse_css(
        "@font-face { font-family: A; src: url('a.woff2'); }\n"
        "@media (min-width: 1px) { body { color: red } }")
    assert len(sheet.faces) == 1


def test_display_and_style_unknown():
    sheet = css_mod.parse_css(
        "@font-face { font-family: A; src: url(a.woff2); font-style: slanted; }")
    assert any("font-style" in problem for problem in sheet.faces[0].problems)


def test_load_css_from_file(tmp_path):
    path = tmp_path / "x.css"
    path.write_text("@font-face { font-family: A; src: url(a.woff2); }", encoding="utf-8")
    sheet = css_mod.load_css(path)
    assert sheet.path.endswith("x.css")
    assert sheet.faces[0].family == "A"


def test_faces_of_and_families():
    sheet = css_mod.parse_css(
        "@font-face { font-family: A; src: url(a.woff2); }"
        "@font-face { font-family: a; src: url(b.woff2); font-weight: 700; }")
    assert sheet.families() == ["A"]
    assert len(sheet.faces_of("A")) == 2


def test_format_guess_from_extension():
    assert css_mod.Src("url", "fonts/a.WOFF2").format_guess == "woff2"
    assert css_mod.Src("url", "fonts/a.otf").format_guess == "opentype"
    assert css_mod.Src("url", "fonts/a").format_guess == ""


def test_web_only_safe():
    assert css_mod.FaceRule("A", [css_mod.Src("url", "a.woff2")]).web_only_safe is True
    assert css_mod.FaceRule("A", [css_mod.Src("url", "a.eot")]).web_only_safe is False


def test_label():
    rule = css_mod.FaceRule("A", weight=(400, 400), style="italic")
    assert rule.label() == "A 400 italic"
    assert css_mod.css_weight_label((100, 900)) == "100~900"
    assert css_mod.css_weight_label(None) == "?"


def test_fontface_spans_reconstruct_text():
    text = "a{} @font-face { x: 1 } b"
    spans = css_mod.fontface_spans(text)
    assert len(spans) == 1
    start, end = spans[0]
    assert text[start:end].startswith("@font-face")
    assert text[start:end].endswith("}")
