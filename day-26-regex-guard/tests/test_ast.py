"""AST — 파싱·성질(비어도 되는가·길이·받는 문자·반복 겹침)·축약 출력."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import ast  # noqa: E402


def p(pattern: str, flags: int = 0) -> ast.Parsed:
    return ast.parse(pattern, flags)


def test_literal_and_seq():
    parsed = p("abc")
    assert isinstance(parsed.root, ast.Seq)
    assert len(parsed.root.items) == 3
    assert ast.min_len(parsed.root) == 3


def test_single_literal_is_not_seq():
    assert isinstance(p("a").root, ast.Lit)


def test_char_class():
    parsed = p("[a-c]")
    lit = parsed.root
    assert isinstance(lit, ast.Lit)
    assert lit.cs.size() == 3


def test_negated_class_size():
    parsed = p("[^a]")
    assert parsed.root.cs.size() > 1_000_000


def test_category_digit_is_unicode_by_default():
    lit = p(r"\d").root
    assert lit.cs.contains(ord("٣"))


def test_ascii_flag_narrows_category():
    lit = p(r"\d", re.ASCII).root
    assert not lit.cs.contains(ord("٣"))
    assert lit.cs.size() == 10


def test_dot_and_dotall():
    assert not p(".").root.cs.contains(ord("\n"))
    assert p(".", re.DOTALL).root.cs.contains(ord("\n"))


def test_alternation_and_branch_count():
    parsed = p("ab|cd|ef")
    assert isinstance(parsed.root, ast.Alt)
    assert len(parsed.root.branches) == 3


def test_single_char_alternation_collapses_to_class():
    # 엔진이 `a|b|c` 를 문자 집합으로 접는다 — 그 사실도 그대로 본다
    assert isinstance(p("a|b|c").root, ast.Lit)


def test_repeat_bounds():
    parsed = p("a{2,5}")
    rep = parsed.root
    assert (rep.min, rep.max) == (2, 5)
    assert rep.greedy


def test_lazy_repeat():
    assert not p("a*?").root.greedy


def test_possessive_repeat():
    assert p("a*+").root.possessive


def test_atomic_group():
    parsed = p("(?>a+)")
    group = parsed.root
    assert isinstance(group, ast.Group) and group.atomic


def test_group_and_backref():
    parsed = p(r"(a)\1")
    assert ast.group_count(parsed.root) == 1
    assert ast.has_backref(parsed.root)


def test_named_group():
    parsed = p(r"(?P<word>[a-z]+)")
    names = [node.name for node in ast.walk(parsed.root) if isinstance(node, ast.Group)]
    assert names == ["word"]


def test_lookahead_and_lookbehind():
    ahead = p(r"(?=abc)")
    assert isinstance(ahead.root, ast.Look) and ahead.root.direction == 1
    behind = p(r"(?<=abc)")
    assert behind.root.direction == -1


def test_negative_lookahead():
    assert p(r"(?!abc)").root.negative


def test_anchor_kinds():
    assert ast.anchors(p(r"^a$").root) == ["start", "end"]
    assert ast.anchors(p(r"\Aa\Z").root) == ["start_str", "end_str"]
    assert ast.anchors(p(r"\ba\b").root) == ["word", "word"]


def test_conditional():
    parsed = p(r"(a)(?(1)b|c)")
    assert any(isinstance(node, ast.Cond) for node in ast.walk(parsed.root))


def test_nested_group_count():
    assert ast.group_count(p(r"((a)(b))").root) == 3


def test_nullable():
    assert ast.nullable(p(r"a?").root)
    assert ast.nullable(p(r"a*").root)
    assert not ast.nullable(p(r"a+").root)
    assert ast.nullable(p(r"(?:)").root)


def test_nullable_backref_is_true():
    assert ast.nullable(p(r"(a)?\1").root)


def test_can_be_empty_only():
    assert ast.can_be_empty_only(p(r"^$").root)
    assert not ast.can_be_empty_only(p(r"a?").root)


def test_min_max_len():
    parsed = p("a{2,4}b?")
    assert ast.min_len(parsed.root) == 2
    assert ast.max_len(parsed.root) == 5


def test_max_len_none_for_unbounded():
    assert ast.max_len(p("a+").root) is None


def test_max_len_alt():
    assert ast.max_len(p("a|abc").root) == 3


def test_first_and_last():
    parsed = p("ab+")
    assert ast.first(parsed.root).contains(ord("a"))
    assert ast.last(parsed.root).contains(ord("b"))


def test_first_skips_nullable_prefix():
    parsed = p(r"\d*[a-z]")
    assert ast.first(parsed.root).contains(ord("a"))
    assert ast.first(parsed.root).contains(ord("1"))


def test_first_of_anchor_only_is_empty():
    assert ast.first(p("^").root).is_empty()


def test_alphabet_union():
    alphabet = ast.alphabet(p("[ab]c").root)
    assert alphabet.size() == 3


def test_star_height():
    assert ast.star_height(p(r"(a+)+").root) == 2
    assert ast.star_height(p("abc").root) == 0
    assert ast.star_height(p(r"((a*)*)*").root) == 3


def test_example_generation():
    assert ast.example(p(r"[a-c]{2}").root) == "aa"


def test_followers_inside_sequence():
    parsed = p("ab+c")
    rep = next(node for node in ast.walk(parsed.root) if isinstance(node, ast.Rep))
    after = ast.followers(parsed.root, rep)
    assert after.contains(ord("c"))


def test_followers_include_loop_back():
    parsed = p(r"(a+)+")
    inner = [node for node in ast.walk(parsed.root) if isinstance(node, ast.Rep)][1]
    after = ast.followers(parsed.root, inner)
    assert after.contains(ord("a"))


def test_prefix_example():
    parsed = p(r"^ab(c+)+d")
    rep = [node for node in ast.walk(parsed.root) if isinstance(node, ast.Rep)][0]
    assert ast.prefix_example(parsed.root, rep) == "ab"


def test_top_level_anchored():
    assert ast.top_level_anchored(p(r"\Aa\Z").root) == (True, True)
    assert ast.top_level_anchored(p(r"^a$").root) == (True, True)
    assert ast.top_level_anchored(p("a").root) == (False, False)


def test_render_roundtrip_shape():
    assert ast.render(p(r"(a+)+$").root) == "(a+)+$"
    assert ast.render(p(r"\d+").root) == "[…]+"


def test_parse_error_is_captured():
    parsed = p("(a")
    assert not parsed.ok
    assert "unterminated" in parsed.error or "missing" in parsed.error


def test_parse_warning_is_captured():
    parsed = p("[[]")
    assert parsed.ok
    assert any("Possible nested set" in message for message in parsed.warnings)


def test_flag_names():
    parsed = p("a", re.IGNORECASE | re.MULTILINE)
    assert parsed.flag_names() == ["IGNORECASE", "MULTILINE"]


def test_inline_global_flag_is_effective():
    parsed = p("(?i)abc")
    assert parsed.flags & re.IGNORECASE


def test_empty_pattern():
    assert isinstance(p("").root, ast.Empty)
    assert ast.nullable(p("").root)


def test_walk_visits_every_node():
    parsed = p(r"(a|b)+c")
    parsed = p(r"(ab|cd)+c")
    kinds = {type(node).__name__ for node in ast.walk(parsed.root)}
    assert {"Seq", "Rep", "Group", "Alt", "Lit"} <= kinds


def test_has_lookaround_and_atomic():
    assert ast.has_lookaround(p(r"(?=a)b").root)
    assert ast.has_atomic(p(r"(?>a)b").root)
    assert not ast.has_atomic(p("ab").root)


@pytest.mark.parametrize("pattern,expected", [
    (r"\w+", 1), (r"[a-z]{3}", 0), (r"(ab|cd)*", 1), (r"((a?)+)", 1), (r"((a*)*)*", 3),
])
def test_star_height_parametrized(pattern, expected):
    assert ast.star_height(p(pattern).root) == expected
