"""dotenv 파서 — 구현체마다 갈리는 자리를 flag 로 남기는지."""

from __future__ import annotations

import pytest

from conftest import env


def keys_of(layer) -> list[str]:
    return [e.key for e in layer.entries]


def test_basic_pairs():
    layer = env("A=1\nB=two\n")
    assert keys_of(layer) == ["A", "B"]
    assert layer.get("A").value == "1"
    assert layer.get("B").value == "two"


def test_comments_and_blank_lines_ignored():
    layer = env("# 설명\n\nA=1\n   # 들여쓴 주석\nB=2\n")
    assert keys_of(layer) == ["A", "B"]


def test_comment_only_file():
    assert env("# only\n").entries == []


def test_quoted_value_keeps_hash():
    layer = env('A="x # y"\n')
    assert layer.get("A").value == "x # y"
    assert not layer.get("A").has("inline-comment")


def test_unquoted_inline_comment_flagged_and_stripped():
    layer = env("A=1 # 주석\n")
    e = layer.get("A")
    assert e.value == "1"
    assert e.has("inline-comment")


def test_single_quote_flag():
    layer = env("A='1'\n")
    assert layer.get("A").has("single-quoted")


def test_double_quote_flag():
    layer = env('A="1"\n')
    assert layer.get("A").has("double-quoted")


@pytest.mark.parametrize("line", ["export A=1\n", "export\tA=1\n"])
def test_export_prefix(line):
    layer = env(line)
    assert layer.get("A").has("export")


@pytest.mark.parametrize("line", ["A = 1\n", "A= 1\n", "A =1\n"])
def test_space_around_equals(line):
    layer = env(line)
    assert layer.get("A").has("space-around")


def test_no_space_is_clean():
    layer = env("A=1\n")
    assert not layer.get("A").has("space-around")


def test_duplicate_marks_second_and_records():
    layer = env("A=1\nB=2\nA=3\n")
    assert layer.get("A").has("duplicate")
    assert layer.meta["duplicates"] == [("A", 1, 3)]
    assert len(layer.entries) == 3


def test_empty_value():
    layer = env("A=\nB=\n")
    assert layer.get("A").has("empty")


def test_lowercase_key():
    layer = env("db_url=1\n")
    assert layer.get("db_url").has("lowercase")


def test_invalid_key_with_dash():
    layer = env("MY-KEY=1\n")
    assert layer.get("MY-KEY").has("invalid-key")


def test_invalid_key_with_dot():
    layer = env("my.key=1\n")
    assert layer.get("my.key").has("invalid-key")


def test_quoted_key_stripped():
    layer = env('"A"=1\n')
    assert layer.entries[0].key == "A"
    assert layer.entries[0].has("quoted-key")


def test_bare_key_flagged():
    layer = env("SENTRY_DSN\n")
    e = layer.entries[0]
    assert e.key == "SENTRY_DSN"
    assert e.has("no-equals")


def test_crlf_meta():
    layer = env("A=1\r\nB=2\r\n")
    assert layer.meta["crlf"] is True


def test_bom_removed_and_flagged():
    layer = env("\ufeffA=1\n")
    assert layer.meta["bom"] is True
    assert keys_of(layer) == ["A"]


def test_no_final_newline_meta():
    layer = env("A=1")
    assert layer.meta["no_final_newline"] is True


def test_multiline_backslash():
    layer = env("A=one\\\ntwo\n")
    assert layer.get("A").has("multiline")
    assert layer.get("A").value == "onetwo"


def test_escaped_newline_in_double_quotes():
    layer = env('A="one\\ntwo"\n')
    assert layer.get("A").has("escaped-newline")


def test_expansion_recorded():
    layer = env("A=1\nB=${A}\nC=$A\n")
    refs = layer.meta["expansions"]
    assert (2, "B", "A") in refs
    assert (3, "C", "A") in refs


def test_multiline_values_without_quotes_end_at_newline():
    layer = env("A=one\nB=two\n")
    assert layer.get("A").value == "one"


def test_classify_example_vs_local():
    assert env("A=1\n", ".env.example").kind == "example"
    assert env("A=1\n", ".env").kind == "local"
    assert env("A=1\n", ".env.production").kind == "local"


def test_example_variants_classified():
    for name in (".env.sample", ".env.template", ".env.dist", ".env.local.example"):
        assert env("A=1\n", name).kind == "example"


def test_keys_count_meta():
    layer = env("A=1\nB=2\n")
    assert layer.meta["keys"] == 2


def test_value_with_equals_inside():
    layer = env("A=one=two\n")
    assert layer.get("A").value == "one=two"


def test_trailing_comment_after_quote_is_value():
    layer = env('A="x" tail\n')
    assert layer.get("A").value == "x"


def test_unclosed_quote_takes_rest():
    layer = env('A="x\n')
    assert layer.get("A").value == "x"
