"""Lexer — tokens, block strings, escapes, positions and errors."""

from __future__ import annotations

import pytest

from graphql_guard.errors import LexError
from graphql_guard.lexer import Token, block_string_value, tokenize


def kinds(src: str) -> list[tuple[str, object]]:
    return [(t.kind, t.value) for t in tokenize(src) if t.kind != "EOF"]


def test_simple_tokens_and_positions():
    tokens = tokenize("query Me($id: ID!) { me { id } }")
    first = tokens[0]
    assert (first.kind, first.value, first.line, first.col) == ("NAME", "query", 1, 1)
    assert tokens[-1].kind == "EOF"
    values = [t.value for t in tokens if t.kind == "PUNCT"]
    assert values == ["(", "$", ":", "!", ")", "{", "{", "}", "}"]


def test_commas_and_comments_are_ignored():
    tokens = tokenize("# hello\nquery, A { # x\n a, b }")
    assert kinds("# hello\nquery, A { # x\n a, b }") == [
        ("NAME", "query"), ("NAME", "A"), ("PUNCT", "{"), ("NAME", "a"), ("NAME", "b"), ("PUNCT", "}")]
    assert all(t.kind != "EOF" or t.value == "" for t in tokens)


def test_ellipsis_and_invalid_dot():
    assert kinds("... on User { id }")[0] == ("PUNCT", "...")
    with pytest.raises(LexError) as exc:
        tokenize(". foo")
    assert exc.value.code == "invalid_character"


def test_numbers():
    assert kinds("0 -0 42 -12 3.14 -0.5 1e3 1.5E-2") == [
        ("INT", 0), ("INT", 0), ("INT", 42), ("INT", -12),
        ("FLOAT", 3.14), ("FLOAT", -0.5), ("FLOAT", 1000.0), ("FLOAT", 0.015)]


@pytest.mark.parametrize("src,code", [
    ("01", "invalid_number"),
    ("1.", "invalid_number"),
    ("1.2.3", "invalid_number"),
    ("- 1", "invalid_number"),
    ("1e", "invalid_number"),
    ("123abc", "invalid_number"),
    ("1_000", "invalid_number"),
])
def test_invalid_numbers(src, code):
    with pytest.raises(LexError) as exc:
        tokenize(src)
    assert exc.value.code == code


def test_strings_and_escapes():
    toks = tokenize(r'"a\nB\t\"c\" \\ \/ \u0041 \u{1F600}"')
    assert toks[0].kind == "STRING"
    assert toks[0].value == 'a\nB\t"c" \\ / A 😀'


def test_surrogate_pair_escape():
    tok = tokenize(r'"\uD83D\uDE00"')[0]
    assert tok.value == "😀"


@pytest.mark.parametrize("src,code", [
    ('"unterminated', "unterminated_string"),
    ('"line\nbreak"', "unterminated_string"),
    (r'"\q"', "invalid_escape"),
    (r'"\u12"', "invalid_escape"),
    (r'"\uD800"', "invalid_escape"),
    (r'"\uDC00"', "invalid_escape"),
    (r'"\u{110000}"', "invalid_escape"),
    ('"\x01"', "invalid_character"),
])
def test_string_errors(src, code):
    with pytest.raises(LexError) as exc:
        tokenize(src)
    assert exc.value.code == code


def test_block_string_dedent_and_edges():
    src = '"""\n    hello\n      world\n    """'
    tok = tokenize(src)[0]
    assert tok.block is True
    assert tok.value == "hello\n  world"


def test_block_string_escape_quotes():
    tok = tokenize('"""a \\""" b"""')[0]
    assert tok.value == 'a """ b'


def test_block_string_value_rules():
    # the spec dedents lines after the first by their common indent
    assert block_string_value("  one\n  two  ") == "  one\ntwo  "
    assert block_string_value("\n  one\n  two\n") == "one\ntwo"
    assert block_string_value("\n\n  x\n\n") == "x"
    assert block_string_value("") == ""


def test_unterminated_block_string():
    with pytest.raises(LexError) as exc:
        tokenize('"""abc')
    assert exc.value.code == "unterminated_block_string"


def test_bom_and_control_character_outside():
    assert kinds("\ufeffquery A") == [("NAME", "query"), ("NAME", "A")]
    with pytest.raises(LexError) as exc:
        tokenize("@\x00")
    assert exc.value.code == "invalid_character"


def test_position_after_newlines():
    tokens = tokenize("query\n  Me {\n    id\n  }")
    me = tokens[1]
    assert (me.line, me.col) == (2, 3)
    id_tok = [t for t in tokens if t.value == "id"][0]
    assert (id_tok.line, id_tok.col) == (3, 5)


def test_token_raw_and_offsets():
    toks = tokenize("abc def")
    assert toks[0].raw == "abc" and toks[0].start == 0 and toks[0].end == 3
    assert toks[1].start == 4
    assert isinstance(toks[0], Token)
