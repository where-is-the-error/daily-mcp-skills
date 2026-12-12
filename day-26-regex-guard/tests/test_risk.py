"""정적 후보 — '같은 글자를 두 번 세는가'를 구조로 판정한다."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import ast, risk  # noqa: E402


def kinds(pattern: str, flags: int = 0) -> list[str]:
    return [candidate.kind for candidate in risk.candidates(ast.parse(pattern, flags))]


def test_nested_repeat_same_char():
    assert "nested-repeat" in kinds(r"(a+)+")


def test_nested_repeat_class():
    assert "nested-repeat" in kinds(r"([a-z]+)*")


def test_nested_repeat_word_space():
    assert "nested-repeat" in kinds(r"(\w+\s?)+")


def test_no_nested_when_inner_is_other_char():
    # `(ab+)+` 는 안쪽이 b, 바깥은 다시 a 로 시작 — 겹치지 않는다
    assert "nested-repeat" not in kinds(r"(ab+)+")


def test_identical_branches_collapse_to_one():
    # `(a|a)*` 는 엔진이 `a*` 로 접는다 — 겹침이 사라지므로 후보도 없다
    assert kinds(r"(a|a)*") == []


def test_ambiguous_alternation_prefix():
    assert "ambiguous-alternation" in kinds(r"(a|aa)+$")


def test_no_ambiguity_for_disjoint_branches():
    assert "ambiguous-alternation" not in kinds(r"(cat|dog)+")


def test_nullable_repeat():
    assert "nullable-repeat" in kinds(r"(\s?)*")


def test_adjacent_repeat():
    assert "adjacent-repeat" in kinds(r"\d+\d+")


def test_adjacent_repeat_not_flagged_when_separated():
    assert "adjacent-repeat" not in kinds(r"[a-z]+(?:-[a-z]+)*")


def test_optional_chain():
    assert "optional-chain" in kinds("a?a?a?a?a?b")


def test_huge_bounded_repeat():
    assert "huge-bounded-repeat" in kinds(r"(a{1,1000}){1,1000}")


def test_backref_repeat():
    assert "backref-repeat" in kinds(r"(\w+)\1+")


def test_dotstar_gap():
    assert "dotstar-gap" in kinds(r".*\.com")


def test_dotstar_gap_needs_literal_after():
    assert "dotstar-gap" not in kinds(r".*")


def test_atomic_group_protects_inner():
    assert "nested-repeat" not in kinds(r"((?>[a-z]+))+")


def test_possessive_repeat_protects():
    assert kinds(r"(a++)+") == []


def test_possessive_itself_is_not_candidate():
    assert kinds(r"[a-z]++") == []


def test_simple_patterns_have_no_candidates():
    for pattern in (r"\A[a-z]+\Z", r"^[0-9]{4}$", r"cat|dog", r"a+b+c"):
        assert kinds(pattern) == []


def test_risk_level_order():
    block = [risk.Candidate("x", "warn", "", "", ast.first(ast.parse("a").root), 0, "")]
    assert risk.risk_level(block) == "warn"
    assert risk.risk_level([]) == "none"


def test_candidate_as_dict_shape():
    candidate = risk.candidates(ast.parse(r"(a+)+"))[0]
    data = candidate.as_dict()
    assert set(data) == {"kind", "severity", "label", "body", "loop", "index", "note", "nested"}


def test_loop_charset_is_intersection():
    candidate = risk.candidates(ast.parse(r"(\d+\w+)+"))[0]
    assert candidate.loop.sample() in "0123456789"


def test_killer_char_avoids_loop():
    parsed = ast.parse(r"(a+)+$")
    killer = risk.killer_char(parsed, ast.CharSet.text("a"))
    assert killer != "a"


def test_method_for():
    assert risk.method_for("fullmatch") == "fullmatch"
    assert risk.method_for("unknown") == "search"


def test_star_height_helper():
    assert risk.star_height(ast.parse(r"(a+)+")) == 2
