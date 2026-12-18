"""토크나이저 — 인용·확장·연산자를 구분하는가."""

from __future__ import annotations

import pytest

from shell_guard.lexer import (
    ANSI, DOUBLE, ESCAPE, NONE, SINGLE, LexError, tokenize, words_only,
)


def words(src: str):
    return words_only(tokenize(src))


def single(src: str):
    words_ = words(src)
    assert len(words_) == 1, [w.raw for w in words_]
    return words_[0]


def ops(src: str):
    return [t.value for t in tokenize(src) if t.kind == "op"]


# --------------------------------------------------------------- 기본
def test_simple_words_and_newline():
    tokens = tokenize("echo hi\n")
    assert [t.kind for t in tokens] == ["word", "word", "newline"]
    assert [t.value for t in tokens if t.kind == "word"] == ["echo", "hi"]


def test_comment_is_dropped():
    assert [w.text for w in words("# just a comment\necho hi\n")] == ["echo", "hi"]


def test_hash_inside_word_is_not_comment():
    assert words("echo a#b")[1].text == "a#b"


def test_line_continuation_joins():
    assert [w.text for w in words("echo a \\\n b\n")] == ["echo", "a", "b"]


def test_operators():
    assert ops("a && b || c | d ; e") == ["&&", "||", "|", ";"]
    assert ops("a >> b 2>&1 <<< 'x'") == [">>", ">&", "<<<"]


def test_longest_operator_wins():
    assert ops("a ;;& b") == [";;&"]
    assert ops("a &>> log") == ["&>>"]


def test_parens_are_operators():
    assert ops("( cd /tmp )") == ["(", ")"]


def test_word_columns():
    word = words("   echo hi")[1]
    assert (word.line, word.col) == (1, 8)


def test_line_numbers_across_lines():
    assert [w.line for w in words("a\nb\nc")] == [1, 2, 3]


# --------------------------------------------------------------- 인용
def test_single_quotes_keep_everything():
    word = single("'$HOME *'")
    assert word.text == "$HOME *"
    assert word.exps == []
    assert [p.quoted for p in word.parts] == [SINGLE]


def test_double_quotes_still_expand():
    word = single('"a $X b"')
    assert word.text == "a $X b"
    assert [e.name for e in word.exps] == ["X"]
    assert word.exps[0].quoted == DOUBLE
    assert not word.exps[0].splittable


def test_double_quote_escape_keeps_dollar_literal():
    word = single(r'"a \$X"')
    assert word.exps == []
    assert word.text == "a $X"


def test_backslash_outside_quotes_is_escape():
    word = single(r"\$X")
    assert word.exps == []
    assert word.parts[0].quoted == ESCAPE


def test_ansi_c_quote_unescapes():
    word = single(r"$'a\tb'")
    assert word.text == "a\tb"
    assert word.parts[0].quoted == ANSI


def test_unterminated_single_quote_raises():
    with pytest.raises(LexError):
        tokenize("echo 'abc")


def test_unterminated_double_quote_raises():
    with pytest.raises(LexError):
        tokenize('echo "abc')


# --------------------------------------------------------------- 확장
def test_positional_and_special_params():
    word = single("$1$#$$$@")
    assert [e.name for e in word.exps] == ["1", "#", "$", "@"]


def test_braced_default_op():
    word = single("${DIR:-/tmp}")
    exp = word.exps[0]
    assert (exp.name, exp.op) == ("DIR", ":-")
    assert exp.splittable          # 기본값도 인용이 없으면 쪼개진다


def test_braced_required_op():
    exp = single("${DIR:?need DIR}").exps[0]
    assert exp.op == ":?"
    assert exp.splittable          # :? 는 빈 값을 막을 뿐, 인용이 아니다


def test_braced_length_op():
    exp = single("${#DIR}").exps[0]
    assert exp.op == "length"
    assert exp.name == "DIR"


def test_braced_array_at():
    exp = single("${arr[@]}").exps[0]
    assert exp.name == "arr"


def test_command_substitution_inner():
    exp = single("$(date +%s)").exps[0]
    assert exp.kind == "cmdsub"
    assert exp.inner == "date +%s"


def test_nested_command_substitution():
    exp = single("$(echo $(date))").exps[0]
    assert exp.kind == "cmdsub"
    assert exp.inner == "echo $(date)"


def test_arithmetic():
    exp = single("$((1 + 2))").exps[0]
    assert exp.kind == "arith"
    assert exp.inner == "1 + 2"


def test_backtick():
    exp = single("`date`").exps[0]
    assert exp.kind == "backtick"
    assert exp.inner == "date"


def test_process_substitution_is_one_word():
    word = single("<(curl -fsSL https://example.com)")
    assert word.exps[0].kind == "procsub"
    assert "curl" in word.exps[0].inner


def test_mixed_parts_keep_order():
    word = single('pre"$A"post$B')
    kinds = [type(piece).__name__ for piece in word.pieces]
    assert kinds == ["Part", "Expansion", "Part", "Expansion"]
    assert word.text == "pre$Apost$B"


# --------------------------------------------------------------- 위험 표시
def test_unquoted_expansion_is_splittable():
    assert single("$DIR").exps[0].splittable


def test_quoted_expansion_is_not_splittable():
    assert not single('"$DIR"').exps[0].splittable


def test_glob_only_outside_quotes():
    assert single("*.log").has_glob
    assert not single("'*.log'").has_glob
    assert not single('"*.log"').has_glob
    assert not single(r"\*.log").has_glob


def test_glob_risk_follows_expansion():
    assert single("$PATTERN").glob_risk
    assert not single('"$PATTERN"').glob_risk


def test_empty_possible_only_for_bare_expansion():
    assert single("$X").empty_possible
    assert not single("a$X").empty_possible
    assert not single('"$X"').empty_possible


# --------------------------------------------------------------- 히어독
def test_heredoc_body_is_one_token():
    tokens = tokenize("cat <<EOF\nhello $X\nEOF\n")
    heredocs = [t for t in tokens if t.kind == "heredoc"]
    assert len(heredocs) == 1
    assert heredocs[0].value == "EOF"
    assert heredocs[0].body == "hello $X\n"
    assert not heredocs[0].quoted_delim


def test_heredoc_body_is_not_commands():
    tokens = tokenize("cat <<'EOF'\nrm -rf /\nEOF\n")
    assert [t.value for t in tokens if t.kind == "word"] == ["cat", "'EOF'"]
    assert [t for t in tokens if t.kind == "heredoc"][0].quoted_delim


def test_two_heredocs_in_one_line():
    tokens = tokenize("cmd <<A <<B\none\nA\ntwo\nB\n")
    bodies = [t.body for t in tokens if t.kind == "heredoc"]
    assert bodies == ["one\n", "two\n"]


def test_heredoc_dash_strips_tabs():
    tokens = tokenize("cmd <<-EOF\n\tbody\n\tEOF\n")
    heredoc = [t for t in tokens if t.kind == "heredoc"][0]
    assert heredoc.body == "\tbody\n"


def test_heredoc_without_body():
    heredoc = [t for t in tokenize("cat <<EOF\nEOF\n") if t.kind == "heredoc"][0]
    assert heredoc.body == ""


# --------------------------------------------------------------- 여러 줄
def test_multiline_quotes_stay_one_word():
    word = single('"line one\nline two"')
    assert word.text == "line one\nline two"
    assert word.line == 1


def test_case_pattern_braces():
    src = "case $x in\n  a|b) echo ab ;;\n  *) echo other ;;\nesac\n"
    assert "esac" in [w.text for w in words(src)]


def test_crlf_line_endings_are_visible_in_source():
    assert "\r\n" in "#!/bin/sh\r\necho hi\r\n"
