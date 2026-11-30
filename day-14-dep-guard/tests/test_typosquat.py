"""이름 유사성 — 편집 거리·구분자·닮은꼴 글자."""

from __future__ import annotations

import pytest

from dep_guard import typosquat


class TestDistance:
    def test_identical(self):
        assert typosquat.distance("lodash", "lodash") == 0

    def test_substitution(self):
        assert typosquat.distance("lodash", "lodahs") == 1

    def test_transposition(self):
        assert typosquat.distance("lodash", "lodahs") == 1

    def test_insertion(self):
        assert typosquat.distance("express", "expresss") == 1

    def test_deletion(self):
        assert typosquat.distance("express", "expres") == 1

    def test_cap_returns_more_than_cap(self):
        assert typosquat.distance("aaa", "zzzzzz", cap=2) == 3

    def test_length_gap_fast_path(self):
        assert typosquat.distance("a", "abcdef", cap=1) == 2

    def test_case_sensitive_by_design(self):
        assert typosquat.distance("MIT", "mit") == 3


class TestSuspects:
    def test_exact_popular_not_flagged(self):
        assert typosquat.suspects("lodash", "npm") == []

    def test_one_edit(self):
        found = typosquat.suspects("lodahs", "npm")
        assert found and found[0][0] == "lodash"

    def test_separator_only(self):
        found = typosquat.suspects("node_sass", "npm")
        assert any(name == "node-sass" and "구분자" in reason for name, reason in found)

    def test_homoglyph_digit(self):
        found = typosquat.suspects("1odash", "npm")
        assert any(name == "lodash" for name, _ in found)

    def test_unknown_far_name(self):
        assert typosquat.suspects("zzzqxv", "npm") == []

    def test_short_names_need_care(self):
        # 4자 미만은 편집 거리 1로 인기 이름을 흉내내기 쉽다 — 규칙이 조용하다
        assert typosquat.suspects("pypi", "pypi") == []

    def test_pypi_list(self):
        found = typosquat.suspects("reqeusts", "pypi")
        assert any(name == "requests" for name, _ in found)

    def test_pill_is_near_pillow(self):
        found = typosquat.suspects("pill", "pypi")
        assert not found  # 4자 미만은 거리 1 규칙에서 뺀다 — 규칙의 한계

    def test_case_folded_match(self):
        assert typosquat.suspects("Lodash", "npm") == []

    def test_result_limited_to_three(self):
        assert len(typosquat.suspects("react-dom-domain", "npm")) <= 3


class TestScope:
    def test_scope_confusion(self):
        assert typosquat.scope_confusion("@evil/react", "npm") == "react"

    def test_unscoped_is_none(self):
        assert typosquat.scope_confusion("react", "npm") is None

    def test_unknown_bare_name(self):
        assert typosquat.scope_confusion("@scope/whatever-xyz", "npm") is None

    def test_types_scope_is_exempt(self):
        assert typosquat.scope_confusion("@types/react", "npm") is None

    def test_pypi_never(self):
        assert typosquat.scope_confusion("@a/requests", "pypi") is None
