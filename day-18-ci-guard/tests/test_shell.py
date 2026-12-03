"""셸 주입 엔진 — 표현식의 출처, 따옴표 상태, 나가는 곳(env-file·eval), 오염 전파."""

from __future__ import annotations

import pytest

from ci_guard import shell


class TestClassify:
    @pytest.mark.parametrize("expr,category", [
        ("github.event.pull_request.title", "title"),
        ("github.event.issue.title", "title"),
        ("github.event.pull_request.body", "body"),
        ("github.event.comment.body", "body"),
        ("github.event.review_comment.body", "body"),
        ("github.event.commits[0].message", "body"),
        ("github.event.head_commit.author.name", "body"),
        ("github.head_ref", "branch"),
        ("github.event.pull_request.head.ref", "branch"),
        ("github.event.workflow_run.head_branch", "body"),
        ("github.event.client_payload.name", "dispatch"),
        ("inputs.name", "input"),
        ("github.event.inputs.name", "input"),
        ("steps.build.outputs.version", "output"),
        ("matrix.os", "matrix"),
        ("env.TITLE", "env"),
        ("secrets.TOKEN", "secret"),
        ("github.sha", "trusted"),
        ("github.event.repository.name", "trusted"),
        ("github.ref_name", "trusted"),
        ("vars.REGION", "trusted"),
        ("github.event.repository.default_branch", "trusted"),
        ("github.event_name", "trusted"),
    ])
    def test_categories(self, expr, category):
        assert shell.classify(expr)[0] == category

    def test_unknown_is_not_called_trusted(self):
        assert shell.classify("some.unknown.thing")[0] == "unknown"

    def test_empty(self):
        assert shell.classify("  ")[0] == "unknown"

    def test_generic_event_field_is_event(self):
        assert shell.classify("github.event.label.name")[0] == "event"

    def test_head_sha_is_trusted(self):
        assert shell.classify("github.event.pull_request.head.sha")[0] == "trusted"

    def test_after_sha_is_trusted(self):
        assert shell.classify("github.event.after")[0] == "trusted"


class TestQuoting:
    def test_none(self):
        assert shell.quote_at("echo ${{ x }}", 8) == "none"

    def test_double(self):
        assert shell.quote_at('echo "${{ x }}"', 8) == "double"

    def test_single(self):
        assert shell.quote_at("echo '${{ x }}'", 8) == "single"

    def test_comment(self):
        assert shell.quote_at("echo hi # ${{ x }}", 12) == "comment"

    def test_closed_quote_is_none_again(self):
        assert shell.quote_at('echo "a" ${{ x }}', 11) == "none"

    def test_escaped_quote_inside_double(self):
        assert shell.quote_at('echo "a\\" ${{ x }}', 13) == "double"


class TestScan:
    def test_sites_and_offsets(self):
        text = 'echo "${{ github.event.pull_request.title }}"\necho ok\n'
        sites = shell.scan(text)
        assert len(sites) == 1
        assert sites[0].line_offset == 0
        assert sites[0].quote == "double"
        assert sites[0].untrusted

    def test_second_line_offset(self):
        text = "echo ok\necho ${{ github.head_ref }}\n"
        assert shell.scan(text)[0].line_offset == 1

    def test_env_file_sink(self):
        text = 'echo "X=${{ github.event.pull_request.title }}" >> $GITHUB_ENV'
        assert shell.scan(text)[0].sink == "env-file"

    def test_output_sink_with_braces(self):
        text = 'echo "X=${{ github.head_ref }}" >> "${GITHUB_OUTPUT}"'
        assert shell.scan(text)[0].sink == "env-file"

    def test_eval_sink(self):
        assert shell.scan('eval "${{ github.head_ref }}"')[0].sink == "eval"

    def test_bash_c_sink(self):
        assert shell.scan('bash -c "${{ github.head_ref }}"')[0].sink == "eval"

    def test_no_site(self):
        assert shell.scan("echo hi") == []

    def test_code_rendering(self):
        site = shell.scan("echo ${{   github.sha   }}")[0]
        assert site.code == "${{ github.sha }}"

    def test_multiline(self):
        text = 'echo "a ${{ github.head_ref }}"\necho "${{ github.event.issue.title }}"'
        assert len(shell.scan(text)) == 2
        assert shell.scan(text)[1].line_offset == 1

    def test_expressions(self):
        assert shell.expressions("a ${{ x }} b ${{ y }}") == ["x", "y"]


class TestTaint:
    def test_tainted_env(self):
        env = {"TITLE": "${{ github.event.pull_request.title }}", "SAFE": "${{ github.sha }}"}
        tainted = shell.tainted_env(env)
        assert "TITLE" in tainted
        assert "SAFE" not in tainted

    def test_non_string_values_ignored(self):
        assert shell.tainted_env({"N": 1}) == {}

    def test_secret_env(self):
        assert shell.secret_env({"TOKEN": "${{ secrets.A }}"}) == {"TOKEN": "A"}

    def test_references(self):
        assert shell.references("echo $TITLE", "TITLE") == "$TITLE"
        assert shell.references("echo ${TITLE}", "TITLE") == "${TITLE}"
        assert shell.references("echo $TITLES", "TITLE") == ""

    def test_reference_quote(self):
        assert shell.reference_quote('echo "$T"', "T") == "double"
        assert shell.reference_quote("echo $T", "T") == "none"
        assert shell.reference_quote("echo ${T}", "T") == "none"

    def test_reference_quote_missing(self):
        assert shell.reference_quote("echo hi", "T") == ""


class TestShellHabits:
    def test_set_x(self):
        assert shell.has_set_x("set -x\necho hi")
        assert not shell.has_set_x("echo hi")

    def test_curl_pipe_bash(self):
        assert shell.curl_pipe_shell("curl -sSL https://x/y.sh | bash")
        assert shell.curl_pipe_shell("wget -qO- https://x | sudo sh")

    def test_curl_pipe_tar_is_not_shell(self):
        assert shell.curl_pipe_shell("curl -sSL https://x.tgz | tar tz") == ""

    def test_pipes_excludes_or(self):
        assert shell.pipes("a | b") == ["a | b"]
        assert shell.pipes("a || b") == []
        assert shell.pipes("# a | b") == []

    def test_pipefail(self):
        assert shell.has_pipefail("set -o pipefail")
        assert shell.has_pipefail("set -eo pipefail")
        assert not shell.has_pipefail("set -e")

    def test_secret_echo(self):
        assert shell.secret_echo("echo ${{ secrets.TOKEN }}")
        assert shell.secret_echo("echo $MY_TOKEN")
        assert shell.secret_echo("echo hello") == ""

    def test_mask_command_is_not_echo(self):
        assert shell.secret_echo("printf '::add-mask::%s\\n' \"$COMMENT_TOKEN\"") == ""

    def test_env_file_redirect_is_not_echo(self):
        assert shell.secret_echo('echo \"token=$TOKEN\" >> \"$GITHUB_OUTPUT\"') == ""

    def test_pipe_is_not_echo(self):
        assert shell.secret_echo('echo \"${{ secrets.GITHUB_TOKEN }}\" | docker login ghcr.io -u x --password-stdin') == ""

    def test_command_substitution_is_not_echo(self):
        assert shell.secret_echo('echo \"CURRENT=$(curl -H \'x: ${{ secrets.T }}\' url)\"') == ""

    def test_echo_of(self):
        assert shell.echo_of("echo $TOKEN", "$TOKEN")
        assert not shell.echo_of("echo hi", "$TOKEN")
