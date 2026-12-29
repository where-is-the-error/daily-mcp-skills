"""렉서 — 토큰·주석·문자열·숫자."""

from __future__ import annotations

import pytest

from proto_guard.errors import ParseError
from proto_guard.lexer import leading_comment, tokenize


def kinds(src: str):
    tokens, _ = tokenize(src)
    return [(t.kind, t.value) for t in tokens if t.kind != "eof"]


def test_basic_tokens_and_positions():
    tokens, _ = tokenize('syntax = "proto3";\nmessage A {}')
    first = tokens[0]
    assert (first.kind, first.value, first.line, first.col) == ("ident", "syntax", 1, 1)
    assert tokens[1].value == "="
    assert tokens[2].value == "proto3"
    msg = next(t for t in tokens if t.value == "message")
    assert msg.line == 2 and msg.col == 1


def test_line_comment_is_collected_and_skipped():
    tokens, comments = tokenize("// hello\nmessage A {}\n")
    assert [c.text for c in comments] == ["hello"]
    assert comments[0].line == 1
    assert tokens[0].value == "message"
    assert tokens[0].line == 2


def test_block_comment_multiline():
    tokens, comments = tokenize("/* first\n * second\n */\nmessage A {}")
    assert comments[0].text == "first second"
    assert (comments[0].line, comments[0].end_line) == (1, 3)
    assert tokens[0].line == 4


def test_leading_comment_attaches_only_when_adjacent():
    _, comments = tokenize("// doc\n\nmessage A {}\n// doc2\nmessage B {}")
    assert leading_comment(comments, 3) == ""
    assert leading_comment(comments, 5) == "doc2"


def test_string_escapes_and_quotes():
    tokens, _ = tokenize(r'"a\n\t\"\\b" ' + "'x\\x41\\101'")
    assert tokens[0].kind == "string" and tokens[0].value == 'a\n\t"\\b'
    assert tokens[1].value == "xA" + "A"


def test_adjacent_strings_are_separate_tokens():
    tokens, _ = tokenize('"a" "b"')
    assert [t.value for t in tokens if t.kind == "string"] == ["a", "b"]


def test_unicode_escape():
    tokens, _ = tokenize(r'"\u0041\U00000042"')
    assert tokens[0].value == "AB"


def test_integer_forms():
    tokens, _ = tokenize("0 7 0x1F 010 123")
    assert [t.value for t in tokens if t.kind == "int"] == [0, 7, 31, 8, 123]


def test_float_forms():
    tokens, _ = tokenize("1.5 .25 1e3 2.5E-2")
    assert [t.kind for t in tokens if t.kind == "float"] == ["float"] * 4
    assert [t.value for t in tokens if t.kind == "float"] == [1.5, 0.25, 1000.0, 0.025]


def test_symbols():
    tokens, _ = tokenize("{}[]()<>=,;.:+-/")
    assert [t.value for t in tokens if t.kind == "sym"] == list("{}[]()<>=,;.:+-/")


def test_identifier_with_digits_and_underscore():
    tokens, _ = tokenize("foo_bar2 _x")
    assert [t.value for t in tokens if t.kind == "ident"] == ["foo_bar2", "_x"]


@pytest.mark.parametrize("src", ['"unterminated', "/* open", "foo @ bar", '"\\xZZ"'])
def test_lexer_errors(src):
    with pytest.raises(ParseError):
        tokenize(src)


def test_error_carries_line_and_col():
    with pytest.raises(ParseError) as exc:
        tokenize("a\n  @")
    assert exc.value.line == 2 and exc.value.col == 3
