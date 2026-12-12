"""원문 훑기 — 클래스 안/밖, 이스케이프, 끝의 `$`, 인라인 전역 플래그."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from regex_guard import textscan  # noqa: E402


def kinds(pattern: str, ignore_space: bool = False) -> list[str]:
    return [token.kind for token in textscan.tokens(pattern, ignore_space)]


def test_simple_tokens():
    assert kinds("a.b") == ["literal", "dot", "literal"]


def test_escape_token():
    tokens = textscan.tokens(r"\d")
    assert tokens[0].kind == "escape" and tokens[0].text == r"\d"


def test_class_token_swallows_inner():
    tokens = textscan.tokens("[a-z]+")
    assert tokens[0].kind == "class"
    assert tokens[1].kind == "quant"


def test_class_with_leading_close_bracket():
    tokens = textscan.tokens("[]a]")
    assert tokens[0].kind == "class" and tokens[0].text == "[]a]"


def test_negated_class():
    assert textscan.tokens("[^a]")[0].text == "[^a]"


def test_escaped_bracket_inside_class():
    tokens = textscan.tokens(r"[a\]b]")
    assert tokens[0].kind == "class"


def test_anchor_tokens():
    tokens = textscan.tokens("^a$")
    assert tokens[0].kind == "anchor" and tokens[-1].kind == "anchor"


def test_group_and_alt_tokens():
    assert kinds("(a|b)") == ["group", "literal", "alt", "literal", "group"]


def test_quantifier_variants():
    for pattern in ("a*", "a+?", "a{2,3}", "a*+"):
        assert textscan.tokens(pattern)[1].kind == "quant"


def test_brace_literal_is_not_quantifier():
    assert textscan.tokens("a{x}")[1].kind == "literal"


def test_comment_group():
    tokens = textscan.tokens("(?#note)a")
    assert tokens[0].kind == "comment"


def test_verbose_comment_and_space():
    tokens = textscan.tokens("a # 주석\n b", ignore_space=True)
    assert any(token.kind == "comment" for token in tokens)
    assert any(token.kind == "space" for token in tokens)


def test_class_spans_and_inside_class():
    pattern = "a[bc]d"
    spans = textscan.class_spans(pattern)
    assert spans == [(1, 5)]
    assert textscan.inside_class(pattern, 2)
    assert not textscan.inside_class(pattern, 0)


def test_escapes_list():
    assert textscan.escapes(r"\d\w\-") == [r"\d", r"\w", r"\-"]


def test_unescaped_dots():
    assert textscan.unescaped_dots("a.b.c") == 2
    assert textscan.unescaped_dots(r"a\.b") == 0
    assert textscan.unescaped_dots("a[.]b") == 0


def test_ends_with_dollar():
    assert textscan.ends_with_dollar("abc$")
    assert not textscan.ends_with_dollar("abc\\$")
    assert not textscan.ends_with_dollar("a$b")


def test_ends_with_dollar_verbose_trailing_space():
    assert textscan.ends_with_dollar("abc$ # 끝", ignore_space=True)


def test_anchor_positions_outside_class():
    found = textscan.anchors_outside_class("[^$]^a")
    assert [token.text for token in found] == ["^"]


def test_inline_global_flags():
    found = textscan.inline_global_flags("(?i)abc")
    assert found == [(0, "i")]
    assert textscan.inline_global_flags("a(?m)b") == [(1, "m")]


def test_inline_group_flags_are_not_global():
    assert textscan.inline_global_flags("(?i:abc)") == []


def test_group_open_positions():
    assert textscan.group_open_positions("(a)(?:b)") == [0, 3]


def test_has_unescaped_positions():
    assert textscan.has_unescaped("a-b-c", "-") == [1, 3]


def test_tokens_preserve_offsets():
    tokens = textscan.tokens("[ab]c")
    assert (tokens[0].start, tokens[0].end) == (0, 4)
    assert (tokens[1].start, tokens[1].end) == (4, 5)


def test_posix_class_shape():
    tokens = textscan.tokens("[[:alpha:]]")
    # Python 은 `]` 를 먼저 만나 `[[:alpha:]` 를 클래스로 읽는다 — 그 사실을 그대로 본다
    assert tokens[0].kind == "class"
