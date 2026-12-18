"""필드 나누기 — POSIX 규칙을 구현했는지, 그리고 **진짜 bash 와 같은 답인지**.

`test_bash_agrees_*` 는 셸을 자식 프로세스로 띄워 `printf '<%s>'` 로 인자를 세고,
같은 단어를 이 모듈이 어떻게 나누는지와 맞춘다. 값은 테스트가 정한 상수만 쓴다 —
검사 대상 스크립트는 실행하지 않는다.
"""

from __future__ import annotations

import subprocess

import pytest

from shell_guard.expand import (
    DEFAULT_IFS, UNKNOWN, argv_of, field_split, predict, quote_word, split_risk,
)
from shell_guard.lexer import tokenize, words_only


def word_of(src: str, values: dict[str, str] | None = None):
    words = words_only(tokenize(src))
    assert len(words) == 1, [w.raw for w in words]
    return predict(words[0], values)


# ------------------------------------------------------------ 필드 나누기
def test_default_ifs_collapses_runs():
    assert field_split("  a   b  ") == ["a", "b"]


def test_newlines_are_separators():
    assert field_split("a\nb\tc") == ["a", "b", "c"]


def test_empty_text_has_no_fields():
    assert field_split("") == []


def test_non_whitespace_ifs_keeps_empty_field():
    assert field_split("a::b", ":") == ["a", "", "b"]


def test_non_whitespace_ifs_leading_delimiter():
    assert field_split(":a", ":") == ["", "a"]


def test_empty_ifs_means_no_splitting():
    assert field_split("a b", "") == ["a b"]


def test_custom_ifs_mixes_space_and_colon():
    assert field_split(" a : b ", " :") == ["a", "", "b"]


# ------------------------------------------------------------ 예측
def test_literal_word_is_one_field():
    assert word_of("hello").fields == ["hello"]


def test_quoted_literal_word_is_one_field():
    assert word_of("'hello world'").fields == ["hello world"]


def test_quoted_expansion_is_one_field():
    prediction = word_of('"$X"', {"X": "a b"})
    assert prediction.fields == ["a b"]
    assert not prediction.splittable


def test_unquoted_expansion_splits():
    prediction = word_of("$X", {"X": "/tmp/my build"})
    assert prediction.fields == ["/tmp/my", "build"]
    assert prediction.splittable


def test_empty_value_removes_the_argument():
    prediction = word_of("$X", {"X": ""})
    assert prediction.fields == []
    assert prediction.empty_removed


def test_quoted_empty_keeps_an_empty_argument():
    prediction = word_of('"$X"', {"X": ""})
    assert prediction.fields == [""]
    assert not prediction.empty_removed


def test_prefix_with_empty_value_stays():
    assert word_of("pre$X", {"X": ""}).fields == ["pre"]


def test_adjacent_expansions_join_then_split():
    assert word_of("$X$Y", {"X": "a b", "Y": "c"}).fields == ["a", "bc"]


def test_default_expansion_uses_value():
    assert word_of("${X:-/tmp}", {"X": "/var"}).fields == ["/var"]


def test_trim_expansion_is_honestly_unknown():
    prediction = word_of("${X#*/}", {"X": "a/b/c"})
    assert prediction.unknown          # 패턴 트림은 적용하지 않는다 — 모른다고 말한다


def test_unknown_value_is_reported_not_invented():
    prediction = word_of("$DIR/x")
    assert prediction.unknown
    assert prediction.unknown_names == ["$DIR"]
    assert "x" in prediction.fields[0]


def test_glob_is_flagged_for_unquoted_expansion_value():
    assert word_of("$PAT", {"PAT": "*.log"}).glob
    assert not word_of('"$PAT"', {"PAT": "*.log"}).glob


def test_glob_risk_is_separate_from_glob():
    word = words_only(tokenize("$PAT"))[0]
    assert word.glob_risk and not word.has_glob


def test_glob_is_flagged_for_literal_star():
    assert word_of("*.log").glob


def test_arithmetic_result_is_one_field():
    prediction = word_of("$((1 + 2))")
    assert prediction.fields == [UNKNOWN]
    assert not prediction.splittable


def test_at_expands_to_list_when_known():
    prediction = word_of('"$@"', {"@": "a b"})
    assert prediction.fields == ["a", "b"]


def test_argv_of_mixes_words():
    words = words_only(tokenize("cp -r $SRC/* $DST\n"))
    argv, unknown = argv_of(words, {"SRC": "/a b", "DST": "/out"})
    assert argv == ["cp", "-r", "/a", "b/*", "/out"]
    assert unknown == []
    argv2, unknown2 = argv_of(words)
    assert unknown2 == ["$SRC", "$DST"]


def test_split_risk_flags_both():
    word = words_only(tokenize("$DIR/x"))[0]
    assert split_risk(word) == (True, False)


# ------------------------------------------------------------ 진짜 bash 와 대조
BASH_CASES: list[tuple[str, dict[str, str]]] = [
    ("$X", {"X": "a b"}),
    ("$X", {"X": "  a   b  "}),
    ("$X", {"X": ""}),
    ('"$X"', {"X": "a b"}),
    ('"$X"', {"X": ""}),
    ("pre$X", {"X": ""}),
    ("pre$X", {"X": "a b"}),
    ("$X$Y", {"X": "a b", "Y": "c"}),
    ("$X-$Y", {"X": "a b", "Y": "c d"}),
    ("${X:-/tmp}", {"X": ""}),
    ("${X:-/tmp}", {"X": "/var"}),
    ("${X:-a b}", {"X": ""}),
    ("${#X}", {"X": "a b"}),
    ("$X/", {"X": ""}),
    ('"$X"/', {"X": "a b"}),
    ("$X/*", {"X": ""}),
    ("$1", {"1": "a b"}),
    ("$?", {"?": "0"}),
    ("${X:+set}", {"X": "v"}),
    ("${X:+set}", {"X": ""}),
    ("a${X}b", {"X": "  "}),
    ('"a b"', {}),
    ("'a b'", {}),
    (r"a\ b", {}),
    ("$X", {"X": "a\tb"}),
    ("$X", {"X": "a\nb"}),
]


def _bash_fields(word: str, values: dict[str, str]) -> list[str]:
    import shlex

    prelude = ["set -f"]
    if "1" in values:
        prelude.append("set -- " + shlex.quote(values["1"]))
    if "?" in values:
        prelude.append("true")            # $? = 0
    for name, value in values.items():
        if name in ("1", "?", "@", "*", "#", "$", "!") or name.isdigit():
            continue
        prelude.append(f"{name}={shlex.quote(value)}")
    program = "\n".join(prelude + [
        "set -- " + word,
        'printf "%s\\n" "$#"',
        'for a in "$@"; do printf "[%s]\\n" "$a"; done',
    ])
    result = subprocess.run(["bash", "-c", program], capture_output=True, text=True,
                            timeout=10)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    count = int(lines[0])
    fields = [line[1:-1] for line in lines[1:]]
    assert len(fields) == count, result.stdout
    return fields


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


@pytest.mark.parametrize("word,values", BASH_CASES)
def test_bash_agrees_on_field_splitting(word, values):
    expected = _bash_fields(word, values)
    prediction = predict(words_only(tokenize(word))[0], values)
    assert prediction.fields == expected
