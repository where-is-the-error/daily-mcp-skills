"""문자 집합 — 구간 연산과 유니코드 범주."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard.charset import (  # noqa: E402
    BMP_END, MAX_CP, CharSet, category, dot, python_version, supports_atomic, word_boundary_chars,
)

A = CharSet.char(ord("a"))
B = CharSet.char(ord("b"))


def test_empty_and_everything():
    assert CharSet.empty().is_empty()
    assert not CharSet.everything().is_empty()
    assert CharSet.everything().size() == MAX_CP + 1


def test_of_merges_adjacent_ranges():
    merged = CharSet.of((1, 3), (4, 6))
    assert merged.ranges == ((1, 6),)


def test_of_sorts_and_dedups():
    merged = CharSet.of((10, 12), (1, 2), (1, 2))
    assert merged.ranges == ((1, 2), (10, 12))


def test_char_and_text():
    assert CharSet.char(97).ranges == ((97, 97),)
    assert CharSet.text("abc").size() == 3
    assert CharSet.text("aa").size() == 1


def test_union_intersect():
    lower = CharSet.of((0x61, 0x7A))
    upper = CharSet.of((0x41, 0x5A))
    assert lower.union(upper).size() == 52
    assert lower.intersect(upper).is_empty()
    assert lower.intersect(lower) == lower


def test_subtract_and_complement():
    digits = category("digit", ascii_only=True)
    assert digits.size() == 10
    outside = digits.complement()
    assert outside.contains(ord("a"))
    assert not outside.contains(ord("5"))
    assert digits.subtract(CharSet.char(ord("5"))).size() == 9
    assert digits.complement().complement() == digits


def test_contains_and_overlaps():
    lower = CharSet.of((0x61, 0x7A))
    assert lower.contains(ord("m"))
    assert not lower.contains(ord("M"))
    assert lower.overlaps(CharSet.text("mn"))
    assert not lower.overlaps(CharSet.text("MN"))


def test_issubset():
    lower = CharSet.of((0x61, 0x7A))
    assert CharSet.text("ab").issubset(lower)
    assert not CharSet.text("aA").issubset(lower)


def test_size_and_ascii_only():
    assert CharSet.text("abc").ascii_only()
    assert not CharSet.text("가").ascii_only()


def test_sample_returns_member():
    cs = CharSet.of((0x30, 0x39))
    sample = cs.sample()
    assert sample is not None and cs.contains(ord(sample))


def test_sample_skips_control():
    cs = CharSet.of((0x00, 0x02))
    sample = cs.sample()
    # 제어 문자만 있으면 억지로 만들지 않는다
    assert sample is None or ord(sample) <= 0x02


def test_samples_prefers_printable():
    samples = CharSet.of((0x61, 0x63)).samples(3)
    assert samples == ["a", "b", "c"]


def test_sample_empty_set():
    assert CharSet.empty().sample() is None


def test_category_digit_ascii():
    digits = category("digit", ascii_only=True)
    assert [digits.contains(ord(c)) for c in "0123456789"] == [True] * 10
    assert not digits.contains(ord("٣"))


def test_category_digit_unicode_includes_arabic():
    digits = category("digit", ascii_only=False)
    assert digits.contains(ord("٣"))  # ARABIC-INDIC DIGIT THREE
    assert digits.contains(ord("３"))  # FULLWIDTH DIGIT THREE
    assert digits.size() > 300


def test_category_word_unicode_includes_hangul():
    word = category("word", ascii_only=False)
    assert word.contains(ord("가"))
    assert word.contains(ord("_"))
    assert not word.contains(ord("!"))


def test_category_word_ascii_excludes_hangul():
    word = category("word", ascii_only=True)
    assert not word.contains(ord("가"))
    assert word.size() == 63


def test_category_space_includes_nbsp():
    space = category("space", ascii_only=False)
    assert space.contains(0x00A0)
    assert space.contains(0x3000)
    assert space.contains(0x20)


def test_category_space_ascii():
    space = category("space", ascii_only=True)
    assert space.size() == 6
    assert not space.contains(0x00A0)


def test_category_linebreak():
    line = category("linebreak")
    assert line.contains(ord("\n")) and line.size() == 1


def test_category_cache_identity():
    assert category("digit", ascii_only=True) is category("digit", ascii_only=True)


def test_dot_excludes_newline():
    plain = dot(False)
    assert plain.contains(ord("a"))
    assert not plain.contains(ord("\n"))
    assert dot(True).contains(ord("\n"))


def test_word_boundary_chars():
    assert word_boundary_chars().contains(ord("_"))


def test_complement_of_everything_is_empty():
    assert CharSet.everything().complement().is_empty()


def test_bmp_constant():
    assert BMP_END == 0xFFFF


def test_python_version_tuple():
    assert python_version()[0] == 3


def test_supports_atomic_matches_interpreter():
    assert supports_atomic() is (python_version() >= (3, 11))
