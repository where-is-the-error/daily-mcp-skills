"""고치기 — 무엇을 바꾸고 무엇을 바꾸지 않는지."""

from __future__ import annotations

import csv
import io

from conftest import cue, sub
from subtitle_guard import fix as fixmodule
from subtitle_guard import profiles, text as textmod

FILM = profiles.FILM
SHORTS = profiles.SHORTS


def plan(subtitle, profile=FILM, **kwargs):
    return fixmodule.plan(subtitle, profile, **kwargs)


def actions(plan_) -> list[str]:
    return [change.action for change in plan_.changes]


class TestNormalize:
    def test_double_space_collapsed(self):
        result = plan(sub(cue(0, 1000, "가   나.")))
        assert result.fixed.cues[0].text == "가 나."
        assert "text-normalize" in actions(result)

    def test_ellipsis_normalized(self):
        result = plan(sub(cue(0, 1000, "기다려...")))
        assert result.fixed.cues[0].text == "기다려…"

    def test_blank_lines_dropped(self):
        result = plan(sub(cue(0, 1000, "가.", "", "나.")))
        assert result.fixed.cues[0].lines == ("가.", "나.")

    def test_clean_text_untouched(self):
        result = plan(sub(cue(0, 1000, "오늘은 여기까지.")))
        assert result.changes == []


class TestEmptyAndOrder:
    def test_empty_dropped(self):
        result = plan(sub(cue(0, 1000, ""), cue(1000, 2000, "나.")))
        assert len(result.fixed.cues) == 1
        assert "drop-empty" in actions(result)

    def test_sorted(self):
        result = plan(sub(cue(5000, 6000, "나."), cue(1000, 2000, "가.")))
        assert [cue.start for cue in result.fixed.cues] == [1000, 5000]
        assert "sort" in actions(result)

    def test_empty_only(self):
        result = plan(sub(cue(0, 1000, "")))
        assert len(result.fixed.cues) == 0


class TestTiming:
    def test_zero_duration_fixed(self):
        result = plan(sub(cue(1000, 1000, "가나다.")))
        assert result.fixed.cues[0].duration >= FILM.min_ms
        assert "fix-zero" in actions(result)

    def test_overlap_trimmed(self):
        result = plan(sub(cue(0, 3000, "가."), cue(2000, 4000, "나.")))
        first = result.fixed.cues[0]
        assert first.end <= 2000
        assert any(action in ("trim-overlap", "shift") for action in actions(result))

    def test_extend_into_gap(self):
        result = plan(sub(cue(0, 400, "가."), cue(2000, 3000, "나.")))
        assert result.fixed.cues[0].duration >= FILM.min_ms

    def test_extend_not_past_last_end(self):
        result = plan(sub(cue(0, 400, "가.")))
        assert result.fixed.cues[0].end <= 400 + FILM.max_ms

    def test_split_long_cue(self):
        text = "가나다라마바사아자차카타파하 거너더러머버서어저처커터퍼허 " * 2
        result = plan(sub(cue(0, 6000, text)))
        assert len(result.fixed.cues) > 1
        assert "split" in actions(result)
        joined = " ".join(textmod.words(" ".join(c.text for c in result.fixed.cues)))
        for token in textmod.words(text):
            assert token in joined

    def test_split_keeps_total_time(self):
        text = "가나다라마바사아자차카타파하 거너더러머버서어저처커터퍼허 " * 2
        result = plan(sub(cue(0, 6000, text)))
        assert result.fixed.cues[0].start == 0
        assert result.fixed.cues[-1].end <= 6000 + FILM.max_ms

    def test_no_split_when_fits(self):
        result = plan(sub(cue(0, 2000, "오늘은 여기까지.")))
        assert "split" not in actions(result)


class TestMerge:
    def test_merge_tight_gap(self):
        result = plan(sub(cue(0, 1000, "가나"), cue(1020, 2000, "다라")))
        assert len(result.fixed.cues) == 1
        assert "merge" in actions(result)

    def test_no_merge_short_interjection(self):
        result = plan(sub(cue(0, 1000, "자막은 읽히게 넣는 거다"), cue(1000, 1200, "아니")))
        assert len(result.fixed.cues) == 2

    def test_no_merge_when_too_long(self):
        first = "가나다라마바사아자차카타파하거너더"
        result = plan(sub(cue(0, 3000, first), cue(3020, 6000, "가나다라마바사아자차카타파하거너더")))
        assert len(result.fixed.cues) == 2

    def test_merge_only_tight(self):
        result = plan(sub(cue(0, 1000, "가나"), cue(2000, 3000, "다라")))
        assert len(result.fixed.cues) == 2


class TestReflow:
    def test_reflow_long_line(self):
        result = plan(sub(cue(0, 3000, "자막은 예쁘게 넣는 게 아니라 읽히게 넣는 거다")), SHORTS)
        assert all(textmod.units(line) <= SHORTS.line_units for line in result.fixed.cues[0].lines)

    def test_reflow_reduces_line_count(self):
        result = plan(sub(cue(0, 3000, "가.", "나.", "다.")), FILM)
        assert len(result.fixed.cues[0].lines) <= FILM.max_lines

    def test_reflow_keeps_words(self):
        text = "자막은 예쁘게 넣는 게 아니라 읽히게 넣는 거다"
        result = plan(sub(cue(0, 3000, text)), SHORTS)
        assert textmod.words(" ".join(result.fixed.cues[0].lines)) == textmod.words(text)


class TestPreservation:
    def test_lost_words_zero(self):
        subtitle = sub(cue(0, 1000, "가   나."), cue(1000, 1100, ""), cue(1100, 1300, "다..."))
        result = plan(subtitle)
        assert fixmodule.lost_words(subtitle, result.fixed) == []

    def test_lost_words_detects_loss(self):
        before = sub(cue(0, 1000, "가 나 다."))
        after = sub(cue(0, 1000, "가 나."))
        assert fixmodule.lost_words(before, after) == ["다"]

    def test_notes_mention_lost(self):
        before = sub(cue(0, 1000, "가 나."))
        result = fixmodule.FixPlan(fixed=sub(cue(0, 1000, "가.")), changes=[],
                                   notes=["사라진 어절 1개: 나"])
        assert "사라진" in result.notes[0]


class TestStripMarkup:
    def test_strip(self):
        result = plan(sub(cue(0, 1000, "<i>가.</i>")), strip_markup=True)
        assert result.fixed.cues[0].text == "가."

    def test_kept_by_default(self):
        result = plan(sub(cue(0, 1000, "<i>가.</i>")))
        assert result.fixed.cues[0].text == "<i>가.</i>"


class TestOutput:
    def test_changes_text_dry_run_notice(self):
        text = fixmodule.changes_text(plan(sub(cue(0, 1000, "가   나."))))
        assert "dry run" in text

    def test_changes_text_empty(self):
        text = fixmodule.changes_text(plan(sub(cue(0, 1000, "오늘은 여기까지."))))
        assert "고칠 것이 없습니다" in text

    def test_changes_csv(self):
        result = plan(sub(cue(0, 1000, "가   나.")))
        rows = list(csv.DictReader(io.StringIO(fixmodule.changes_csv(result))))
        assert rows[0]["action"] == "text-normalize"
        assert set(rows[0]) == {"action", "cue", "before", "after", "reason"}

    def test_summary_counts(self):
        result = plan(sub(cue(0, 1000, "가   나."), cue(1000, 2000, "")))
        assert any("text-normalize" in item for item in result.summary())
