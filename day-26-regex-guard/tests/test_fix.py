"""고치기 — 원본을 건드리지 않고 후보를 만들고 샘플로 대조한다."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import ast, fix, risk  # noqa: E402
from regex_guard.model import PatternUnit  # noqa: E402


def unit(pattern: str, where: str = "match", flags: int = 0, name: str = "t") -> PatternUnit:
    return PatternUnit(name=name, pattern=pattern, where=where, flags=flags)


def suggest(pattern: str, where: str = "match", flags: int = 0) -> list[fix.Fix]:
    item = unit(pattern, where, flags)
    parsed = ast.parse(pattern, flags)
    return fix.suggest(item, parsed, risk.candidates(parsed))


def kinds(fixes: list[fix.Fix]) -> set[str]:
    return {item.kind for item in fixes}


def test_group_spans_find_quantified_group():
    spans = fix.group_spans("(a+)+b")
    assert len(spans) == 1
    assert spans[0].body("(a+)+b") == "a+"
    assert spans[0].quant("(a+)+b") == "+"


def test_group_spans_non_capturing():
    spans = fix.group_spans("(?:ab)*")
    assert spans[0].body_start == 3


def test_group_spans_named():
    spans = fix.group_spans("(?P<x>a+)+")
    assert spans[0].body("(?P<x>a+)+") == "a+"


def test_group_spans_nested():
    assert len(fix.group_spans("(a(b)c)+")) == 2


def test_dollar_fix():
    fixes = suggest("^[a-z]+$")
    assert "dollar-to-Z" in kinds(fixes)
    dollar = next(item for item in fixes if item.kind == "dollar-to-Z")
    assert dollar.pattern.endswith(r"\Z")


def test_fullmatch_fix_for_match_where():
    fixes = suggest("[a-z]+", where="match")
    assert "fullmatch" in kinds(fixes)
    full = next(item for item in fixes if item.kind == "fullmatch")
    assert full.where == "fullmatch" and full.pattern == "[a-z]+"


def test_no_fullmatch_fix_when_already_fullmatch():
    assert "fullmatch" not in kinds(suggest("[a-z]+", where="fullmatch"))


def test_possessive_fix_for_nested_repeat():
    fixes = suggest(r"(a+)+$")
    assert "possessive" in kinds(fixes)
    possessive = next(item for item in fixes if item.kind == "possessive")
    assert "(a+)++" in possessive.pattern


def test_possessive_equivalence_checked():
    possessive = next(item for item in suggest(r"(a+)+$") if item.kind == "possessive")
    assert possessive.checked > 0
    assert possessive.equivalent is True


def test_possessive_that_changes_matches_is_marked():
    # `(a+)+a` 는 원자/소유로 바꾸면 'aaa' 에서 결과가 달라진다
    fixes = suggest(r"(a+)+a")
    possessive = [item for item in fixes if item.kind == "possessive"]
    assert possessive and possessive[0].equivalent is False
    assert possessive[0].differences


def test_atomic_fix_requires_311():
    fixes = [item for item in suggest(r"(a+)+$") if item.kind == "atomic"]
    if fixes:
        assert fixes[0].needs_python == "3.11"
        assert "(?>" in fixes[0].pattern


def test_ascii_class_fix():
    fixes = suggest(r"\d+")
    ascii_fix = next(item for item in fixes if item.kind == "ascii-classes")
    assert "[0-9]" in ascii_fix.pattern
    assert ascii_fix.flags & re.ASCII


def test_negated_newline_fix():
    fixes = suggest(r"[^,]+")
    negated = next(item for item in fixes if item.kind == "negated-newline")
    assert negated.pattern.startswith(r"[^\n")


def test_wrap_anchors_fix():
    fixes = suggest("[a-z]+", where="search")
    wrap = next(item for item in fixes if item.kind == "wrap-anchors")
    assert wrap.pattern.startswith(r"\A(?:") and wrap.pattern.endswith(r")\Z")


def test_no_wrap_when_already_anchored():
    assert "wrap-anchors" not in kinds(suggest(r"\A[a-z]+\Z", where="search"))


def test_fixes_are_unique():
    fixes = suggest(r"(a+)+$")
    keys = [(item.kind, item.pattern) for item in fixes]
    assert len(keys) == len(set(keys))


def test_fix_as_dict():
    data = suggest(r"(a+)+$")[0].as_dict()
    assert set(data) >= {"kind", "pattern", "flags", "equivalent", "checked"}


def test_best_prefers_possessive():
    fixes = suggest(r"(a+)+$")
    chosen = fix.best(fixes)
    assert chosen is not None and chosen.kind in ("possessive", "atomic")


def test_best_returns_none_without_equivalent_fix():
    assert fix.best([fix.Fix("ascii-classes", "a", 0, "search", "x", equivalent=False)]) is None


def test_original_unit_is_not_modified():
    item = unit("(a+)+$")
    before = (item.pattern, item.flags, item.where)
    fix.suggest(item, ast.parse(item.pattern, 0), [])
    assert (item.pattern, item.flags, item.where) == before


def test_broken_pattern_has_no_fix():
    item = unit("(", where="search")
    assert fix.suggest(item, ast.parse("(", 0), []) == []


def test_equivalence_uses_samples():
    possessive = next(item for item in suggest(r"([a-z]+)*$") if item.kind == "possessive")
    assert possessive.checked >= 10
