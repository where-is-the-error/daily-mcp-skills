"""전/후 비교와 ref 저장소."""

from __future__ import annotations

import pytest

from conftest import cue, sub
from subtitle_guard import profiles, store as store_module
from subtitle_guard.compare import compare as run_compare

FILM = profiles.FILM


class TestCompare:
    def test_better_after(self):
        before = sub(cue(0, 3000, "가나다라마바사아자차카타파하거너더러머버서"))
        after = sub(cue(0, 3000, "가나다라."))
        result = run_compare(before, after, FILM)
        assert result.after.score >= result.before.score
        assert "line-over" in result.resolved

    def test_worse_after(self):
        before = sub(cue(0, 3000, "가나다."))
        after = sub(cue(0, 3000, "가나다라마바사아자차카타파하거너더러머버서"))
        result = run_compare(before, after, FILM)
        assert "line-over" in result.introduced

    def test_lost_words_reported(self):
        before = sub(cue(0, 1000, "가 나 다."))
        after = sub(cue(0, 1000, "가 나."))
        result = run_compare(before, after, FILM)
        assert result.lost == ["다"]
        assert "사라진 어절 1개" in result.text()

    def test_no_loss_message(self):
        before = sub(cue(0, 1000, "가 나."))
        result = run_compare(before, before, FILM)
        assert "사라진 어절 0" in result.text()

    def test_added_reported(self):
        before = sub(cue(0, 1000, "가."))
        after = sub(cue(0, 1000, "가 나."))
        result = run_compare(before, after, FILM)
        assert result.added == ["나"]

    def test_resolved_and_introduced(self):
        before = sub(cue(0, 1000, "가나다라마바사아자차"), cue(2000, 3000, "가."))
        after = sub(cue(0, 1000, "가나."), cue(1500, 3000, "나."))
        result = run_compare(before, after, FILM)
        assert isinstance(result.resolved, dict)
        assert isinstance(result.introduced, dict)

    def test_text_has_scores(self):
        result = run_compare(sub(cue(0, 1000, "가.")), sub(cue(0, 1000, "가.")), FILM)
        assert "점수" in result.text()
        assert "→" in result.text()

    def test_children_flag(self):
        subtitle = sub(cue(0, 1000, "가나다라마바사아자차"))
        strict = run_compare(subtitle, subtitle, FILM, children=True)
        assert strict.after.score <= run_compare(subtitle, subtitle, FILM).after.score


class TestStore:
    def test_put_get(self):
        store = store_module.Store()
        ref = store.put(sub(cue(0, 1000, "가.")), profile=FILM)
        assert store.get(ref).subtitle.cues[0].text == "가."

    def test_refs_increment(self):
        store = store_module.Store()
        assert store.put(sub()) == "s0001"
        assert store.put(sub()) == "s0002"

    def test_unknown_ref(self):
        store = store_module.Store()
        with pytest.raises(KeyError):
            store.get("s9999")

    def test_clear(self):
        store = store_module.Store()
        store.put(sub())
        store.clear()
        assert store.refs() == []

    def test_metadata_kept(self):
        store = store_module.Store()
        ref = store.put(sub(), profile=FILM, media_ms=1234, origin="a.srt")
        entry = store.get(ref)
        assert (entry.profile, entry.media_ms, entry.origin) == (FILM, 1234, "a.srt")
