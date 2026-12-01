"""글자 세기 — Netflix 한국어 셈, 줄바꿈, 문장 나누기."""

from __future__ import annotations

import pytest

from subtitle_guard import text as t


class TestUnits:
    def test_hangul_one_each(self):
        assert t.units("안녕하세요") == 5

    def test_space_half(self):
        assert t.units("가 나") == 2.5

    def test_latin_half(self):
        assert t.units("abc") == 1.5

    def test_digit_half(self):
        assert t.units("123") == 1.5

    def test_punctuation_half(self):
        assert t.units("가.") == 1.5

    def test_newline_not_counted(self):
        assert t.units("가\n나") == 2.0

    def test_cjk_one_each(self):
        assert t.units("漢字") == 2.0

    def test_mixed(self):
        # 가(1) + 공백(0.5) + A(0.5) + 1(0.5) = 2.5
        assert t.units("가 A1") == 2.5

    def test_empty(self):
        assert t.units("") == 0

    def test_real_caption(self):
        assert t.units("자막은 읽히게") == pytest.approx(6.5)


class TestCounts:
    def test_syllables(self):
        assert t.syllables("자막은 좋다") == 5

    def test_syllables_ignores_latin(self):
        assert t.syllables("AI 자막") == 2

    def test_words(self):
        assert t.words("자막이 안 읽힌다") == ["자막이", "안", "읽힌다"]

    def test_words_with_punctuation(self):
        assert t.words("Hello, world!") == ["Hello", "world"]

    def test_words_empty(self):
        assert t.words("   ") == []

    def test_sentences_two(self):
        assert t.sentences("먼저 간다. 그리고 온다.") == ["먼저 간다.", "그리고 온다."]

    def test_sentences_question(self):
        assert t.sentences("왜? 몰라.") == ["왜?", "몰라."]

    def test_sentences_without_punctuation(self):
        assert t.sentences("그냥 한 문장") == ["그냥 한 문장"]

    def test_sentences_empty(self):
        assert t.sentences("  ") == []

    def test_cps(self):
        assert t.cps(12, 1000) == 12

    def test_cps_zero_duration(self):
        assert t.cps(12, 0) == float("inf")

    def test_wpm(self):
        assert t.wpm(3, 1000) == 180

    def test_needed_ms(self):
        assert t.needed_ms(12, 12) == 1000

    def test_needed_ms_zero_limit(self):
        assert t.needed_ms(12, 0) == 0


class TestPunctuation:
    @pytest.mark.parametrize("value", ["간다.", "정말?", "가!", "끝…", "좋아요.”"])
    def test_has_final(self, value):
        assert t.has_final_punctuation(value)

    @pytest.mark.parametrize("value", ["간다", "정말", "가", ""])
    def test_no_final(self, value):
        assert not t.has_final_punctuation(value)

    def test_strip_markup_html(self):
        assert t.strip_markup("<i>안녕</i>") == "안녕"

    def test_strip_markup_ass(self):
        assert t.strip_markup("{\\an8}안녕") == "안녕"

    def test_strip_markup_vtt_class(self):
        assert t.strip_markup("<c.yellow>안녕</c>") == "안녕"

    def test_find_markup(self):
        assert t.find_markup("<i>가</i> {\\an8}") == ["<i>", "</i>", "{\\an8}"]

    def test_find_markup_none(self):
        assert t.find_markup("그냥 글자") == []


class TestReflow:
    def test_short_stays_one_line(self):
        assert t.reflow("짧다", 14, 2) == ("짧다",)

    def test_breaks_at_word(self):
        lines = t.reflow("자막은 예쁘게 넣는 게 아니라 읽히게 넣는 거다", 14, 2)
        assert len(lines) == 2
        assert all(t.units(line) <= 14 for line in lines)

    def test_never_splits_word(self):
        lines = t.reflow("아주아주아주긴낱말 하나", 5, 2)
        assert "아주아주아주긴낱말" in lines[0]

    def test_respects_max_lines(self):
        lines = t.reflow("가나다 라마바 사아자 차카타 파하가 나다라 마바사 아자차", 14, 2)
        assert len(lines) <= 2

    def test_empty(self):
        assert t.reflow("   ", 14, 2) == ()

    def test_collapses_spaces(self):
        assert t.reflow("가   나", 14, 2) == ("가 나",)

    def test_three_lines_needed(self):
        lines = t.reflow("첫 번째 문장은 여기서 끝나고 두 번째 문장은 조금 길게 이어지고 세 번째 문장까지 있다", 14, 2)
        assert len(lines) <= 2


class TestSplit:
    def test_split_units_middle(self):
        head, tail = t.split_units("자막은 예쁘게 넣는 게 아니다", 10)
        assert head and tail
        assert f"{head} {tail}" == "자막은 예쁘게 넣는 게 아니다"

    def test_split_units_single_word(self):
        assert t.split_units("하나", 3) == ("", "하나")

    def test_split_into_two_sentences(self):
        parts = t.split_into("먼저 간다. 그리고 온다.", 2)
        assert parts == ["먼저 간다.", "그리고 온다."]

    def test_split_into_one(self):
        assert t.split_into("가 나", 1) == ["가 나"]

    def test_split_into_three(self):
        parts = t.split_into("가나다 라마바 사아자 차카타 파하가 나다라", 3)
        assert len(parts) == 3
        assert " ".join(parts) == "가나다 라마바 사아자 차카타 파하가 나다라"

    def test_split_into_more_than_words(self):
        parts = t.split_into("가나", 4)
        assert len(parts) == 1


class TestFragments:
    def test_one_char_line(self):
        assert t.josa_or_ending_fragment("다")

    def test_two_char_line(self):
        assert t.josa_or_ending_fragment("요")

    def test_word_line(self):
        assert not t.josa_or_ending_fragment("그래서")

    def test_latin_not_hangul(self):
        assert not t.josa_or_ending_fragment("ok")

    def test_empty(self):
        assert not t.josa_or_ending_fragment("")

    def test_long_line_ending_short_token_is_fine(self):
        assert not t.josa_or_ending_fragment("그래서 다")

    def test_longest_line(self):
        assert t.longest_line(["가나", "가나다라"]) == 4

    def test_total_units(self):
        assert t.total_units(["가나", "다"]) == 3
