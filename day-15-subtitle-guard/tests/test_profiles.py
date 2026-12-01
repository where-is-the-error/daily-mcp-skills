"""기준 세 가지 — 숫자와 출처, auto 가 고르는 방식."""

from __future__ import annotations

import pytest

from conftest import cue
from subtitle_guard import profiles


class TestProfiles:
    def test_film_numbers(self):
        film = profiles.FILM
        assert (film.line_units, film.max_lines) == (16.0, 2)
        assert (film.cps, film.cps_children) == (12.0, 9.0)
        assert (film.min_ms, film.max_ms, film.min_gap_ms) == (833, 7000, 83)

    def test_vertical_numbers(self):
        vertical = profiles.VERTICAL
        assert (vertical.line_units, vertical.max_lines) == (25.0, 3)

    def test_shorts_numbers(self):
        shorts = profiles.SHORTS
        assert (shorts.line_units, shorts.max_lines) == (14.0, 2)
        assert shorts.min_ms == 800

    @pytest.mark.parametrize("profile", [profiles.FILM, profiles.VERTICAL, profiles.SHORTS])
    def test_source_is_url(self, profile):
        assert profile.source.startswith("http")

    @pytest.mark.parametrize("profile", [profiles.FILM, profiles.VERTICAL, profiles.SHORTS])
    def test_overview_mentions_numbers(self, profile):
        text = profile.overview()
        assert profile.key in text
        assert "자/초" in text

    def test_children_limit(self):
        assert profiles.FILM.limit(children=True) == 9.0

    def test_with_children(self):
        profile = profiles.with_children(profiles.FILM)
        assert profile.cps == 9.0
        assert profiles.FILM.cps == 12.0

    def test_get(self):
        assert profiles.get("film") is profiles.FILM

    def test_get_unknown(self):
        with pytest.raises(KeyError):
            profiles.get("cinema")

    def test_get_auto_raises(self):
        with pytest.raises(ValueError):
            profiles.get("auto")

    def test_registry_keys(self):
        assert set(profiles.PROFILES) == {"film", "vertical", "shorts"}


class TestDetect:
    def test_short_cues_become_shorts(self):
        cues = [cue(0, 1500, "가"), cue(1500, 3000, "나"), cue(3000, 4500, "다")]
        profile, reason = profiles.detect(cues)
        assert profile is profiles.SHORTS
        assert "세로" in reason

    def test_long_cues_become_film(self):
        cues = [cue(0, 4000, "가"), cue(4000, 8000, "나")]
        profile, reason = profiles.detect(cues)
        assert profile is profiles.FILM
        assert "영화" in reason

    def test_no_cues(self):
        profile, reason = profiles.detect([])
        assert profile is profiles.FILM
        assert "큐가 없어" in reason

    def test_resolve_auto(self):
        profile, reason = profiles.resolve("auto", [cue(0, 1000, "가")])
        assert profile is profiles.SHORTS

    def test_resolve_named(self):
        profile, reason = profiles.resolve("vertical", [cue(0, 1000, "가")])
        assert profile is profiles.VERTICAL
        assert reason == "프로필을 직접 지정"

    def test_zero_durations_ignored(self):
        profile, reason = profiles.detect([cue(0, 0, "가"), cue(0, 5000, "나")])
        assert profile is profiles.FILM
