"""Dockerfile 읽기 — 이어짐·주석·지시자·heredoc·JSON·플래그·스테이지·변수."""

from __future__ import annotations

import pytest

from docker_guard import dockerfile as d
from docker_guard.dockerfile import parse_text

from conftest import dockerfile


def test_basic_instructions():
    df = dockerfile("FROM alpine:3.20\nRUN echo hi\nCMD [\"sh\", \"-c\", \"true\"]\n")
    assert [i.keyword for i in df.instructions] == ["FROM", "RUN", "CMD"]
    assert df.instructions[1].args == "echo hi"
    assert df.instructions[2].json == ["sh", "-c", "true"]


def test_line_numbers_after_comments_and_blanks():
    df = dockerfile("# comment\n\nFROM alpine:3.20\n\n# another\nRUN true\n")
    assert df.instructions[0].line == 3
    assert df.instructions[1].line == 6


def test_continuation_joins_lines():
    df = dockerfile("FROM alpine:3.20\nRUN echo a \\\n    && echo b\n")
    assert df.instructions[1].args.strip() == "echo a \n    && echo b"
    assert df.instructions[1].line == 2
    assert df.instructions[1].end_line == 3


def test_comment_inside_continuation_is_dropped():
    df = dockerfile("FROM alpine:3.20\nRUN echo a \\\n# note\n    && echo b\n")
    assert "# note" not in df.instructions[1].raw
    assert "echo b" in df.instructions[1].raw


def test_escaped_escape_is_not_continuation():
    df = dockerfile("FROM alpine:3.20\nRUN echo a \\\\\nRUN echo b\n")
    assert [i.keyword for i in df.instructions] == ["FROM", "RUN", "RUN"]
    assert df.instructions[1].end_line == 2


def test_escape_directive_changes_continuation():
    text = "# escape=`\nFrom alpine:3.20\nRUN echo a `\n    && echo b\n"
    df = parse_text(text)
    assert df.escape == "`"
    assert len(df.instructions) == 2
    assert "echo b" in df.instructions[1].raw


def test_syntax_directive():
    df = parse_text("# syntax=docker/dockerfile:1.7\nFROM alpine:3.20\n")
    assert df.syntax == "docker/dockerfile:1.7"


def test_inline_hash_is_not_comment():
    df = dockerfile("FROM alpine:3.20\nRUN echo 'a # b'\n")
    assert df.instructions[1].args == "echo 'a # b'"


def test_lowercase_keywords_are_read():
    df = dockerfile("from alpine:3.20 as build\nrun true\n")
    assert df.instructions[0].keyword == "FROM"
    assert df.stages[0].alias == "build"


def test_unknown_keyword_is_noted():
    df = dockerfile("FROM alpine:3.20\nFROBNICATE x\n")
    assert any("FROBNICATE" in note for note in df.notes)
    assert [i.keyword for i in df.instructions] == ["FROM"]


def test_json_form_array():
    df = dockerfile('FROM alpine\nCMD ["a", "b c"]\n')
    assert df.instructions[1].json == ["a", "b c"]


def test_broken_json_is_shell_form():
    df = dockerfile('FROM alpine\nCMD ["a", \n')
    assert df.instructions[1].json is None


def test_shell_form_is_not_json():
    df = dockerfile("FROM alpine\nCMD echo hi\n")
    assert df.instructions[1].json is None


def test_flags_are_parsed():
    df = dockerfile("FROM --platform=linux/arm64 alpine:3.20 AS base\n"
                    "COPY --from=base --chmod=755 /a /b\n")
    assert df.instructions[0].flags == {"platform": "linux/arm64"}
    assert df.instructions[1].flags == {"from": "base", "chmod": "755"}


def test_bare_flag():
    df = dockerfile("FROM alpine\nCOPY --link a b\n")
    assert df.instructions[1].flags["link"] == ""


def test_heredoc_body_is_one_instruction():
    text = ("FROM alpine:3.20\nRUN <<EOF\nline one\nline two\nEOF\nCMD [\"true\"]\n")
    df = dockerfile(text)
    assert [i.keyword for i in df.instructions] == ["FROM", "RUN", "CMD"]
    run = df.instructions[1]
    assert run.heredoc == "line one\nline two"
    assert run.end_line == 5
    assert df.instructions[2].line == 6


def test_heredoc_strip_tabs():
    text = "FROM alpine\nRUN <<-EOF\n\techo hi\n\tEOF\n"
    df = dockerfile(text)
    assert df.instructions[1].heredoc == "echo hi"


def test_heredoc_quoted_word():
    text = "FROM alpine\nRUN <<'PY'\nprint(1)\nPY\n"
    df = dockerfile(text)
    assert df.instructions[1].heredoc == "print(1)"


def test_stages_and_alias_base():
    df = dockerfile("FROM golang:1.23 AS build\nRUN go build ./...\n"
                    "FROM alpine:3.20\nCOPY --from=build /app /app\n")
    assert len(df.stages) == 2
    assert df.stages[0].alias == "build"
    assert df.stages[1].alias_base == -1


def test_from_alias_stage_is_resolved():
    df = dockerfile("FROM alpine:3.20 AS base\nUSER app\nFROM base\n")
    assert df.stages[1].alias_base == 0
    assert df.stages[1].user == "app"


def test_stage_instructions_grouped():
    df = dockerfile("FROM alpine AS a\nRUN one\nFROM alpine AS b\nRUN two\n")
    assert [len(stage.instructions) for stage in df.stages] == [1, 1]


def test_global_args_before_from():
    df = dockerfile("ARG BASE=alpine:3.20\nFROM ${BASE}\n")
    assert df.global_args[0].name == "BASE"
    assert df.stages[0].base == "alpine:3.20"


def test_arg_in_stage_is_expanded():
    df = dockerfile("FROM alpine\nARG VER=1.2\nLABEL version=${VER}\n")
    assert df.stages[0].args["VER"] == "1.2"


def test_env_pairs_quoted():
    df = dockerfile('FROM alpine\nENV A=1 B="two words" C=\'three\'\n')
    assert df.stages[0].env == {"A": "1", "B": "two words", "C": "three"}


def test_env_legacy_form():
    df = dockerfile("FROM alpine\nENV A one two\n")
    assert df.stages[0].env["A"] == "one two"


def test_env_expands_previous_value():
    df = dockerfile("FROM alpine\nENV BASE=/app\nENV PATH=${BASE}/bin:$PATH\n")
    assert df.stages[0].env["PATH"] == "/app/bin:$PATH"


def test_user_and_workdir():
    df = dockerfile("FROM alpine\nUSER 10001:10001\nWORKDIR /app\nWORKDIR sub\n")
    assert df.stages[0].user == "10001:10001"
    assert df.stages[0].workdir == "/app/sub"


def test_workdir_from_root():
    df = dockerfile("FROM alpine\nWORKDIR /srv\nWORKDIR /app\n")
    assert df.stages[0].workdir == "/app"


def test_expand_default_value():
    assert d.expand("${A:-fallback}", {}) == "fallback"
    assert d.expand("${A:-fallback}", {"A": "set"}) == "set"


def test_expand_plus_operator():
    assert d.expand("${A:+yes}", {"A": "1"}) == "yes"
    assert d.expand("${A:+yes}", {}) == ""


def test_expand_unknown_stays():
    assert d.expand("${NOPE}/x", {}) == "${NOPE}/x"


def test_expand_simple_variable():
    assert d.expand("$HOME/app", {"HOME": "/root"}) == "/root/app"


def test_final_stage():
    df = dockerfile("FROM a\nFROM b\n")
    assert df.final.base == "b"


def test_keywords_helper():
    df = dockerfile("FROM alpine\nRUN a\nRUN b\nCOPY x y\n")
    assert len(df.of("RUN")) == 2
    assert len(df.of("COPY", "ADD")) == 1


def test_no_from_is_noted():
    df = dockerfile("RUN true\n")
    assert any("FROM" in note for note in df.notes)


def test_filename():
    df = dockerfile("FROM alpine\n", path="/tmp/Dockerfile.prod")
    assert df.filename() == "Dockerfile.prod"


def test_copies_everything_variants():
    for text, expected in [
        ("COPY . .\n", True),
        ("COPY ./ /app\n", True),
        ("COPY src .\n", False),
        ("COPY --from=build / /app\n", True),
        ("ADD . /app\n", True),
    ]:
        df = dockerfile("FROM alpine\n" + text)
        assert d.copies_everything(df.instructions[1]) is expected, text


def test_copy_sources_and_dest():
    df = dockerfile("FROM alpine\nCOPY a b /dest\n")
    inst = df.instructions[1]
    assert d.copy_sources(inst) == ["a", "b"]
    assert d.copy_dest(inst) == "/dest"


def test_json_copy_sources():
    df = dockerfile('FROM alpine\nCOPY ["a", "b c"]\n')
    inst = df.instructions[1]
    assert d.copy_sources(inst) == ["a"]
    assert d.copy_dest(inst) == "b c"


def test_is_root_user():
    assert d.is_root_user("")
    assert d.is_root_user("root")
    assert d.is_root_user("0")
    assert d.is_root_user("0:0")
    assert not d.is_root_user("10001")
    assert not d.is_root_user("app")


def test_onbuild_is_recorded():
    df = dockerfile("FROM alpine\nONBUILD RUN echo hi\n")
    assert df.stages[0].onbuild == ["RUN echo hi"]


@pytest.mark.parametrize("severity", ["block", "warn", "info"])
def test_parse_never_raises_on_noise(severity):
    df = dockerfile("FROM alpine\nRUN echo \x00 binary-ish\n")
    assert df.instructions
