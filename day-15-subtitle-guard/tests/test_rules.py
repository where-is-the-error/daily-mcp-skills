"""규칙 45종 — 각 규칙이 걸리는 경우와 걸리지 않는 경우를 짝지어 확인한다."""

from __future__ import annotations

import pytest

from conftest import cue, sub
from subtitle_guard import profiles
from subtitle_guard.models import ParseWarning, Scene
from subtitle_guard.rules import BLOCK, INFO, WARN, RULES, catalog, Context, all_findings

FILM = profiles.FILM
SHORTS = profiles.SHORTS
VERTICAL = profiles.VERTICAL


def found(subtitle, profile=FILM, **kwargs) -> set[str]:
    context = Context(subtitle=subtitle, profile=profile, **kwargs)
    return {finding.rule_id for finding in all_findings(context)}


def clean_film(**kwargs):
    return sub(cue(0, 1000, "오늘은 여기까지."), **kwargs)


class TestCatalog:
    def test_rule_count(self):
        assert len(RULES) == 45

    def test_catalog_is_sorted(self):
        groups = [info.group for info in catalog()]
        order = {"파일": 0, "시간": 1, "읽기": 2, "줄": 3, "글자": 4, "장면": 5}
        assert [order[group] for group in groups] == sorted(order[group] for group in groups)

    def test_every_rule_has_fine_when(self):
        for info in RULES.values():
            assert info.fine_when.strip()
            assert info.checks.strip()

    def test_every_rule_has_severity(self):
        for info in RULES.values():
            assert info.severity in (BLOCK, WARN, INFO)

    def test_rule_ids_unique(self):
        assert len(set(RULES)) == len(RULES)

    def test_documented_rule_count_matches(self):
        # README·릴스에 적는 숫자는 이 값에서 나온다
        counts = {"block": 0, "warn": 0, "info": 0}
        for info in RULES.values():
            counts[info.severity] += 1
        assert counts == {"block": 5, "warn": 19, "info": 21}


class TestCleanFile:
    def test_clean_film_has_no_findings(self):
        assert found(clean_film()) == set()

    def test_clean_shorts_has_no_findings(self):
        assert found(sub(cue(0, 1000, "자막은 읽혀야 한다")), profile=SHORTS) == set()

    def test_clean_two_cues(self):
        subtitle = sub(cue(0, 1200, "먼저 간다."), cue(1283, 2400, "그리고 온다."))
        assert found(subtitle) == set()


class TestFileRules:
    def test_encoding_legacy(self):
        assert "encoding-legacy" in found(clean_film(encoding="cp949"))

    def test_encoding_utf8_ok(self):
        assert "encoding-legacy" not in found(clean_film(encoding="utf-8"))

    def test_parse_guess(self):
        from dataclasses import replace
        subtitle = replace(sub(cue(0, 1000, "가.")),
                           warnings=(ParseWarning("glued-cues", "붙어 있음", 3),))
        assert "parse-guess" in found(subtitle)

    def test_cue_empty(self):
        assert "cue-empty" in found(sub(cue(0, 1000, "")))

    def test_cue_repeat_text(self):
        assert "cue-repeat-text" in found(sub(cue(0, 1000, "간다."), cue(1000, 2000, "간다.")))

    def test_cue_repeat_different(self):
        assert "cue-repeat-text" not in found(sub(cue(0, 1000, "간다."), cue(1000, 2000, "온다.")))

    def test_index_mismatch(self):
        assert "index-mismatch" in found(sub(cue(0, 1000, "가.", index=1), cue(1000, 2000, "나.", index=3)))

    def test_index_ok(self):
        assert "index-mismatch" not in found(sub(cue(0, 1000, "가.", index=1), cue(1000, 2000, "나.", index=2)))

    def test_index_none_skipped(self):
        assert "index-mismatch" not in found(clean_film())

    def test_tag_markup(self):
        assert "tag-markup" in found(sub(cue(0, 1000, "<i>간다.</i>")))

    def test_position_tag(self):
        assert "position-tag" in found(sub(cue(0, 1000, "{\\an8}간다.")))

    def test_no_markup(self):
        assert "tag-markup" not in found(clean_film())


class TestTimingRules:
    def test_cue_zero(self):
        assert "cue-zero" in found(sub(cue(1000, 1000, "가.")))

    def test_negative_duration(self):
        assert "cue-zero" in found(sub(cue(2000, 1000, "가.")))

    def test_very_short(self):
        assert "cue-very-short" in found(sub(cue(0, 300, "네")))

    def test_duration_under_min(self):
        assert "duration-under-min" in found(sub(cue(0, 600, "네")))

    def test_duration_ok(self):
        assert "duration-under-min" not in found(clean_film())

    def test_duration_over_max(self):
        assert "duration-over-max" in found(sub(cue(0, 8000, "기다린다.")))

    def test_overlap(self):
        assert "overlap" in found(sub(cue(0, 3000, "간다."), cue(2000, 4000, "온다.")))

    def test_no_overlap_when_touching(self):
        assert "overlap" not in found(sub(cue(0, 1000, "간다."), cue(1000, 2000, "온다.")))

    def test_gap_under_min(self):
        subtitle = sub(cue(0, 2000, "끝."), cue(2040, 4000, "온다."))
        assert "gap-under-min" in found(subtitle)

    def test_gap_zero_continuous_ok(self):
        subtitle = sub(cue(0, 2000, "이어지는"), cue(2000, 4000, "말입니다."))
        assert "gap-under-min" not in found(subtitle)

    def test_gap_zero_after_punctuation_flagged(self):
        subtitle = sub(cue(0, 2000, "끝."), cue(2000, 4000, "다음."))
        assert "gap-under-min" in found(subtitle)

    def test_gap_long(self):
        assert "gap-long" in found(sub(cue(0, 1000, "가."), cue(5000, 6000, "나.")))

    def test_out_of_order(self):
        assert "out-of-order" in found(sub(cue(5000, 6000, "나."), cue(1000, 2000, "가.")))

    def test_beyond_media(self):
        assert "beyond-media" in found(sub(cue(0, 4000, "가.")), media_ms=3000)

    def test_beyond_media_within_tolerance(self):
        assert "beyond-media" not in found(sub(cue(0, 3400, "가.")), media_ms=3000)

    def test_tail_empty(self):
        assert "tail-empty" in found(sub(cue(0, 3000, "가.")), media_ms=20000)

    def test_first_cue_late(self):
        assert "first-cue-late" in found(sub(cue(12000, 14000, "가.")))


class TestReadingRules:
    def test_cps_severe(self):
        text = "가나다라마바사아자차카타파하거너더러머버서"  # 20음절
        assert "cps-severe" in found(sub(cue(0, 1000, text)))

    def test_cps_over(self):
        text = "가나다라마바사아자차카타파하"  # 15음절 / 1초 = 15
        ids = found(sub(cue(0, 1000, text)))
        assert "cps-over" in ids
        assert "cps-severe" not in ids

    def test_cps_ok(self):
        assert "cps-over" not in found(clean_film())

    def test_children_limit_lower(self):
        text = "가나다라마바사아자차"  # 10음절 / 1초
        assert "cps-over" not in found(sub(cue(0, 1000, text)))
        assert "cps-over" in found(sub(cue(0, 1000, text)), children=True)

    def test_reading_deficit(self):
        subtitle = sub(*[cue(i * 1000, i * 1000 + 1000, "가나다라마바사아자차카타파하") for i in range(5)])
        assert "reading-deficit" in found(subtitle)

    def test_cue_long_text(self):
        text = "가나다라마바사아자차카타파하" * 3  # 45음절
        assert "cue-long-text" in found(sub(cue(0, 5000, text)))

    def test_cue_short_text(self):
        assert "cue-short-text" in found(sub(cue(0, 3000, "네")))

    def test_wpm_over(self):
        assert "wpm-over" in found(sub(cue(0, 1000, "one two three four")))

    def test_wpm_ok(self):
        assert "wpm-over" not in found(sub(cue(0, 2000, "one two three four")))

    def test_wpm_skipped_for_korean(self):
        assert "wpm-over" not in found(sub(cue(0, 1000, "가나다")))


class TestLineRules:
    def test_line_count_over_film(self):
        assert "line-count-over" in found(sub(cue(0, 2000, "가.", "나.", "다.")))

    def test_line_count_ok_vertical(self):
        assert "line-count-over" not in found(sub(cue(0, 2000, "가.", "나.", "다.")), profile=VERTICAL)

    def test_line_over(self):
        assert "line-over" in found(sub(cue(0, 3000, "가나다라마바사아자차카타파하거너더")))

    def test_line_over_not_for_shorts_25(self):
        text = "가나다라마바사아자차카타파하거너더러머버서어저"
        assert "line-over" in found(sub(cue(0, 3000, text)), profile=SHORTS)

    def test_line_unbalanced(self):
        assert "line-unbalanced" in found(sub(cue(0, 2000, "가나다라마바사아자차", "네.")))

    def test_line_single_char(self):
        assert "line-single-char" in found(sub(cue(0, 3000, "그래서", "다")))

    def test_line_single_char_needs_two_lines(self):
        assert "line-single-char" not in found(sub(cue(0, 3000, "다")))

    def test_line_starts_punct(self):
        assert "line-starts-punct" in found(sub(cue(0, 3000, "갔다", ", 그리고 왔다.")))

    def test_line_break_number(self):
        assert "line-break-number" in found(sub(cue(0, 3000, "무게는 3", "kg 이다.")))

    def test_line_trailing_space(self):
        assert "line-trailing-space" in found(sub(cue(0, 1000, " 간다.")))

    def test_line_blank_inner(self):
        assert "line-blank-inner" in found(sub(cue(0, 1000, "간다.", "", "온다.")))


class TestTextRules:
    def test_double_space(self):
        assert "double-space" in found(sub(cue(0, 1000, "가  나.")))

    def test_no_final_punct(self):
        assert "no-final-punct" in found(sub(cue(0, 2000, "자막은 읽히게 넣어야 한다")))

    def test_no_final_punct_skipped_in_shorts(self):
        assert "no-final-punct" not in found(sub(cue(0, 2000, "자막은 읽히게 넣어야 한다")), profile=SHORTS)

    def test_ellipsis_ascii(self):
        assert "ellipsis-ascii" in found(sub(cue(0, 1000, "기다려...")))

    def test_punctuation_run(self):
        assert "punctuation-run" in found(sub(cue(0, 1000, "진짜?!")))

    def test_speaker_label(self):
        subtitle = sub(cue(0, 1000, "[민수] 안녕."), cue(1000, 2000, "지수: 안녕."))
        assert "speaker-label" in found(subtitle)

    def test_speaker_label_single_style_ok(self):
        subtitle = sub(cue(0, 1000, "[민수] 안녕."), cue(1000, 2000, "[지수] 안녕."))
        assert "speaker-label" not in found(subtitle)

    def test_paren_sound(self):
        assert "paren-sound" in found(sub(cue(0, 1000, "(웃음) 안녕.")))

    def test_allcaps(self):
        assert "allcaps-latin" in found(sub(cue(0, 1000, "NASA 발표.")))

    def test_mixed_script(self):
        assert "mixed-script" in found(sub(cue(0, 1000, "漢字 자막.")))

    def test_emoji(self):
        assert "emoji" in found(sub(cue(0, 1000, "좋아 😀")))

    def test_unit_spacing(self):
        assert "unit-spacing" in found(sub(cue(0, 1000, "무게 3kg."), cue(1000, 2000, "무게 3 kg.")))

    def test_space_before_punct(self):
        assert "space-before-punct" in found(sub(cue(0, 1000, "안녕 , 간다.")))


class TestSceneRules:
    def test_scene_cross(self):
        scenes = (Scene(start=1500, end=3000, text="장면2"),)
        subtitle = sub(cue(0, 3000, "가."), scenes=scenes)
        assert "scene-cross" in found(subtitle)

    def test_scene_cross_none(self):
        scenes = (Scene(start=3000, end=4000, text="장면2"),)
        subtitle = sub(cue(0, 3000, "가."), scenes=scenes)
        assert "scene-cross" not in found(subtitle)

    def test_scene_text_duplicate(self):
        scenes = (Scene(start=0, end=3000, text="조회수 두 배"),)
        subtitle = sub(cue(0, 3000, "조회수 두 배"), scenes=scenes)
        assert "scene-text-duplicate" in found(subtitle)

    def test_scene_text_different(self):
        scenes = (Scene(start=0, end=3000, text="다른 문구"),)
        subtitle = sub(cue(0, 3000, "조회수 두 배"), scenes=scenes)
        assert "scene-text-duplicate" not in found(subtitle)


def test_findings_sorted_by_cue():
    subtitle = sub(cue(5000, 6000, "나."), cue(1000, 2000, "가."))
    context = Context(subtitle=subtitle, profile=FILM)
    findings = all_findings(context)
    cues = [finding.cue for finding in findings]
    assert cues == sorted(cues)
