"""파서 — 한 줄이 몇 개의 명령이고, 어느 자리에서 도는가."""

from __future__ import annotations

from shell_guard.parser import parse


def segs(src: str):
    return parse(src).segments


def commands(src: str):
    return [(seg.command, seg.arg_texts) for seg in parse(src).segments]


def test_simple_command():
    assert commands("ls -l /tmp\n") == [("ls", ["-l", "/tmp"])]


def test_two_lines_two_commands():
    assert [seg.line for seg in segs("echo a\necho b\n")] == [1, 2]


def test_semicolon_splits():
    assert commands("cd /tmp; ls\n") == [("cd", ["/tmp"]), ("ls", [])]


def test_and_or_connectors():
    parsed = parse("make && make test || echo failed\n")
    assert [seg.connector_before for seg in parsed.segments] == [None, "&&", "||"]
    assert [seg.connector_after for seg in parsed.segments] == ["&&", "||", None]


def test_pipeline_grouping():
    parsed = parse("cat file | grep x | wc -l\n")
    assert [seg.pipeline_pos for seg in parsed.segments] == [0, 1, 2]
    assert {seg.pipeline_len for seg in parsed.segments} == {3}
    assert {seg.pipeline for seg in parsed.segments} == {0}


def test_two_pipelines_are_different_ids():
    parsed = parse("a | b\nc | d\n")
    ids = {seg.pipeline for seg in parsed.segments}
    assert len(ids) == 2


def test_assignment_is_separate_from_command():
    seg = segs("DIR=/tmp ls\n")[0]
    assert [name for name, _ in seg.assigns] == ["DIR"]
    assert seg.command == "ls"


def test_assignment_only_segment():
    seg = segs("DIR=/tmp\n")[0]
    assert seg.argv == []
    assert seg.line == 1


def test_redirects_are_not_argv():
    seg = segs("echo hi > out.txt 2>&1\n")[0]
    assert [w.text for w in seg.argv] == ["echo", "hi"]
    assert [r.op for r in seg.redirects] == [">", ">&"]
    assert seg.redirects[1].fd == "2"


def test_if_condition_context():
    parsed = parse("if [ -f x ]; then echo yes; fi\n")
    assert parsed.segments[0].contexts == ["if-cond"]
    assert parsed.segments[1].contexts == ["if-body"]


def test_while_condition_and_body():
    parsed = parse("while read -r l; do echo \"$l\"; done < f\n")
    assert parsed.segments[0].contexts == ["while-cond"]
    assert parsed.segments[1].contexts == ["while-body"]


def test_for_body_is_not_while_body():
    parsed = parse("for f in *.txt; do cat \"$f\"; done\n")
    assert parsed.segments[0].keyword == "for"
    assert parsed.segments[0].contexts == ["for-words"]
    assert parsed.segments[1].contexts == ["for-body"]


def test_subshell_context():
    parsed = parse("( cd /tmp && ls )\n")
    assert all("subshell" in seg.contexts for seg in parsed.segments)
    assert parsed.segments[0].command == "cd"


def test_function_body_context():
    parsed = parse("go() {\n  cd /tmp\n  ls\n}\ngo\n")
    inside = [seg for seg in parsed.segments if seg.command in ("cd", "ls")
              and seg.line in (2, 3)]
    assert all(seg.in_function for seg in inside)
    assert parsed.functions[0][0] == "go"
    assert not parsed.segments[-1].in_function


def test_function_keyword_form():
    parsed = parse("function go {\n  echo x\n}\n")
    assert parsed.functions[0][0] == "go"
    assert parsed.segments[0].in_function


def test_case_contexts():
    parsed = parse("case $x in\n  a) echo a ;;\n  *) echo b ;;\nesac\n")
    assert any("case-pattern" in seg.contexts for seg in parsed.segments)


def test_set_flags_bundled_with_o():
    parsed = parse("set -euo pipefail\n")
    flags = {(f.flag, f.on) for f in parsed.set_flags}
    assert flags == {("errexit", True), ("nounset", True), ("pipefail", True)}


def test_set_flags_plus_disables():
    parsed = parse("set -e\nset +e\n")
    assert parsed.has_set("errexit") is False


def test_first_set_line():
    assert parse("\nset -u\n").first_set_line("nounset") == 2


def test_shebang_detection():
    parsed = parse("#!/usr/bin/env bash\necho hi\n")
    assert parsed.shebang == "#!/usr/bin/env bash"
    assert parsed.shebang_interp == "/usr/bin/env bash"


def test_no_shebang():
    assert parse("echo hi\n").shebang == ""


def test_effective_skips_prefix_commands():
    parsed = parse("sudo -u root rm -rf /tmp/x\n")
    assert parsed.segments[0].effective()[0] == "rm"


def test_effective_skips_timeout_duration():
    parsed = parse("timeout 5 sleep 1\n")
    assert parsed.segments[0].effective() == ("sleep", [parsed.segments[0].argv[-1]])


def test_heredoc_redirect_is_attached():
    seg = segs("cat <<EOF\nhi\nEOF\n")[0]
    assert [r.op for r in seg.redirects] == ["<<"]
    assert seg.redirects[0].target.text == "EOF"


def test_heredoc_body_is_not_a_segment():
    assert len(segs("cat <<EOF\nrm -rf /\nEOF\n")) == 1


def test_line_text_and_count():
    parsed = parse("a\nb\nc\n")
    assert parsed.line_count == 3
    assert parsed.line_text(2) == "b"


def test_parse_error_is_recorded_not_raised():
    parsed = parse("echo 'unterminated\n")
    assert parsed.errors
    assert parsed.segments == []


def test_keyword_only_segments_are_dropped():
    parsed = parse("if true; then\n  :\nfi\n")
    assert [seg.command for seg in parsed.segments] == ["true", ":"]


def test_control_segment_is_marked():
    parsed = parse("for f in a b; do echo \"$f\"; done\n")
    assert parsed.segments[0].is_control
    assert not parsed.segments[1].is_control


def test_keyword_prefix_keeps_command():
    parsed = parse("if ! grep -q x f; then echo no; fi\n")
    assert parsed.segments[0].command == "!"
    assert parsed.segments[0].contexts == ["if-cond"]


def test_brace_group_context():
    parsed = parse("{ echo a; echo b; }\n")
    assert [seg.command for seg in parsed.segments] == ["echo", "echo"]
