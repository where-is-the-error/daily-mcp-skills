"""Site — CSS·글·폰트를 물려 놓고 덮음·폴백·닿지 않는 글자를 묻는다."""

from __future__ import annotations

import pytest

from conftest import KOREAN_TEXT, LATIN_TEXT, make_font
from font_guard.site import Site
from helpers import build

CSS_ONE = ("@font-face { font-family: 'Test Sans'; font-style: normal; font-weight: 400; "
           "font-display: swap; src: url('fonts/a.woff2') format('woff2'); }\n"
           "body { font-family: 'Test Sans', system-ui, sans-serif; }\n")


@pytest.fixture()
def font(tmp_path):
    return make_font(tmp_path / "src.ttf", text=LATIN_TEXT + "·₩", flavor="woff2")


def test_basic_coverage(tmp_path, font):
    site = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font}, text="The 123 ₩")
    coverage = site.coverage()
    assert coverage.family == "Test Sans"
    assert coverage.total == len({ord(c) for c in "The123₩"})
    assert coverage.complete is True
    assert site.primary_family() == "Test Sans"


def test_missing_chars_grouped(tmp_path, font):
    site = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font}, text="Hello 漢 😀")
    coverage = site.coverage()
    assert coverage.missing
    assert "cjk" in coverage.groups
    assert "emoji" in coverage.groups
    assert 0 < coverage.ratio < 1
    assert coverage.missing_text()


def test_file_missing_is_reported(tmp_path):
    site = build(tmp_path, CSS_ONE, text="Hello")
    binding = site.bindings[0]
    assert binding.loaded is False
    assert "파일이 없습니다" in binding.error
    assert site.coverage().total == len({"H", "e", "l", "o"})
    assert site.coverage().missing


def test_remote_url_not_downloaded(tmp_path):
    css = const_css("https://cdn.example.com/a.woff2")
    site = build(tmp_path, css, text="Hello")
    assert site.bindings[0].loaded is False
    assert "원격" in site.bindings[0].error


def const_css(url: str) -> str:
    return ("@font-face { font-family: 'Test Sans'; src: url('" + url + "') format('woff2'); }\n"
            "body { font-family: 'Test Sans', sans-serif; }\n")


def test_chain_prefers_first_family(tmp_path):
    first = make_font(tmp_path / "first.ttf", text="ABC", family="First")
    second = make_font(tmp_path / "second.ttf", text="ABCDE", family="Second")
    css = ("@font-face { font-family: 'First'; src: url('fonts/f.ttf'); }\n"
           "@font-face { font-family: 'Second'; src: url('fonts/s.ttf'); }\n"
           "body { font-family: 'First', 'Second', sans-serif; }\n")
    site = build(tmp_path, css, fonts={"fonts/f.ttf": first, "fonts/s.ttf": second},
                 text="ABCDE")
    chain = site.chain_resolution()
    assert chain[ord("A")] == "First"
    assert chain[ord("D")] == "Second"
    assert site.coverage().family == "First"
    assert sorted(site.coverage().missing) == [ord("D"), ord("E")]


def test_chain_falls_to_system(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="ABC")
    site = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font}, text="ABC 漢")
    chain = site.chain_resolution()
    assert chain[ord("漢")] == "system"


def test_unreachable_chars_when_range_narrow(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="AB가")
    css = ("@font-face { font-family: 'Test Sans'; src: url('fonts/a.ttf'); "
           "unicode-range: U+AC00-D7A3; }\n"
           "body { font-family: 'Test Sans', sans-serif; }\n")
    site = build(tmp_path, css, fonts={"fonts/a.ttf": font}, text="A 가")
    pairs = site.unreachable_chars()
    assert pairs
    binding, hidden = pairs[0]
    assert ord("A") in hidden
    assert site.reachable(binding, ord("A")) is False
    assert site.reachable(binding, ord("가")) is True


def test_hangul_coverage_ratio(tmp_path):
    font = make_font(tmp_path / "k.ttf", text=KOREAN_TEXT, family="K")
    css = ("@font-face { font-family: 'K'; src: url('fonts/k.ttf'); }\n"
           "body { font-family: 'K', sans-serif; }\n")
    site = build(tmp_path, css, fonts={"fonts/k.ttf": font}, text=KOREAN_TEXT)
    ratio = site.hangul_coverage(site.bindings[0])
    assert ratio is not None and 0 < ratio < 1
    hangul = {ord(ch) for ch in KOREAN_TEXT if "가" <= ch <= "힣"}
    assert ratio == pytest.approx(len(hangul) / 11172, rel=0.01)


def test_hints_from_html(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="ABC")
    html = "<h1>A</h1><p><strong>B</strong> <em>C</em></p>"
    site = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font}, html=html)
    assert site.hints.bold == 2      # h1 + strong
    assert site.hints.italic == 1
    assert site.hints.needs_bold is True


def test_preload_detected(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="ABC")
    html = ('<link rel="preload" href="fonts/a.woff2" as="font" type="font/woff2" crossorigin>'
            "<p>A</p>")
    site = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font}, html=html)
    assert site.preloaded is True
    site2 = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font}, html="<p>A</p>")
    assert site2.preloaded is False


def test_primary_family_follows_stack_order(tmp_path):
    a = make_font(tmp_path / "a.ttf", text="AB", family="Alpha")
    b = make_font(tmp_path / "b.ttf", text="AB", family="Beta")
    css = ("@font-face { font-family: 'Alpha'; src: url('fonts/a.ttf'); }\n"
           "@font-face { font-family: 'Beta'; src: url('fonts/b.ttf'); }\n"
           "body { font-family: 'Beta', 'Alpha', sans-serif; }\n")
    site = build(tmp_path, css, fonts={"fonts/a.ttf": a, "fonts/b.ttf": b}, text="A")
    assert site.primary_family() == "Beta"
    assert site.stack_for("Beta") == ["Beta", "Alpha", "sans-serif"]


def test_text_from_html_when_no_text(tmp_path):
    font = make_font(tmp_path / "a.ttf", text="가격 123")
    site = build(tmp_path, CSS_ONE, fonts={"fonts/a.woff2": font},
                 html="<p>가격 123</p>")
    assert site.profile.unique == len({ord(ch) for ch in "가격123"})


def test_css_problems_carried(tmp_path):
    site = build(tmp_path, "@font-face { font-weight: 400; }", text="A")
    assert site.problems


def test_site_load_relative_to_css_dir(tmp_path, font):
    sub = tmp_path / "assets"
    sub.mkdir()
    css_path = sub / "fonts.css"
    css_path.write_text(CSS_ONE, encoding="utf-8")
    (sub / "fonts").mkdir()
    (sub / "fonts" / "a.woff2").write_bytes(font.read_bytes())
    site = Site.load(css_path, text="Hello")
    assert site.bindings[0].loaded is True
    assert site.bindings[0].path.endswith("a.woff2")
