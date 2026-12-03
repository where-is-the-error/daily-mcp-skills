"""YAML → 워크플로 구조 — 트리거 네 모양, 잡·단계, 재사용 워크플로, 줄 번호."""

from __future__ import annotations

from pathlib import Path

import pytest

from ci_guard.parse import normalize_triggers, parse_file, parse_text


def wf(text: str, root: Path | None = None):
    return parse_text(text, "t.yml", root=root)


class TestTriggers:
    def test_string(self):
        assert wf("on: push\n").triggers == {"push": {}}

    def test_list(self):
        assert wf("on: [push, pull_request]\n").triggers == {"push": {}, "pull_request": {}}

    def test_mapping(self):
        text = "on:\n  pull_request:\n    types: [opened]\n  schedule:\n    - cron: '0 1 * * *'\n"
        triggers = wf(text).triggers
        assert triggers["pull_request"]["types"] == ["opened"]
        assert triggers["schedule"][0]["cron"] == "0 1 * * *"

    def test_mapping_with_null_value(self):
        assert wf("on:\n  push:\n").triggers == {"push": {}}

    def test_empty_on_is_noted(self):
        result = wf("on:\n")
        assert result.triggers == {}
        assert any("비어" in note for note in result.notes)

    def test_normalize_unknown_type(self):
        notes: list[str] = []
        assert normalize_triggers(42, notes) == {}
        assert notes

    def test_events_property(self):
        assert wf("on: [push, workflow_dispatch]\n").events == {"push", "workflow_dispatch"}

    def test_untrusted_and_pr_helpers(self):
        result = wf("on: pull_request_target\n")
        assert result.has_pr_trigger
        assert result.has_untrusted_trigger
        assert not wf("on: push\n").has_untrusted_trigger


class TestJobs:
    def test_basic(self):
        text = """
on: push
jobs:
  build:
    name: Build
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - name: Test
        run: pytest
"""
        result = wf(text)
        assert list(result.jobs) == ["build"]
        job = result.jobs["build"]
        assert job.name == "Build"
        assert job.timeout_minutes == 15
        assert job.runs_on == ["ubuntu-latest"]
        assert len(job.steps) == 2
        assert job.steps[0].uses == "actions/checkout@v4"
        assert job.steps[1].run == "pytest"

    def test_step_fields(self):
        text = """
on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - id: one
        name: One
        if: ${{ success() }}
        shell: bash
        working-directory: sub
        continue-on-error: true
        env:
          X: "1"
        with:
          y: 2
        run: echo hi
"""
        step = wf(text).jobs["a"].steps[0]
        assert step.id == "one"
        assert step.shell == "bash"
        assert step.working_directory == "sub"
        assert step.continue_on_error is True
        assert step.env == {"X": "1"}
        assert step.with_ == {"y": 2}
        assert step.if_ == "${{ success() }}"

    def test_runs_on_list(self):
        assert wf("on: push\njobs:\n  a:\n    runs-on: [self-hosted, linux]\n").jobs["a"].runs_on == ["self-hosted", "linux"]

    def test_runs_on_group(self):
        text = "on: push\njobs:\n  a:\n    runs-on:\n      group: big\n      labels: [linux]\n"
        assert wf(text).jobs["a"].runs_on == ["group:big", "linux"]

    def test_reusable_workflow_job(self):
        text = """
on: push
jobs:
  call:
    uses: org/repo/.github/workflows/ci.yml@v1
    with:
      env: prod
    secrets: inherit
"""
        job = wf(text).jobs["call"]
        assert job.is_call
        assert job.secrets == "inherit"
        assert job.with_ == {"env": "prod"}

    def test_needs(self):
        assert wf("on: push\njobs:\n  a:\n    needs: [x, y]\n").jobs["a"].needs == ["x", "y"]

    def test_job_permissions_kept_raw(self):
        text = "on: push\njobs:\n  a:\n    permissions: write-all\n"
        assert wf(text).jobs["a"].permissions == "write-all"

    def test_non_mapping_job_skipped_with_note(self):
        result = wf("on: push\njobs:\n  a: just-a-string\n")
        assert result.jobs == {}
        assert any("사전이 아닙니다" in note for note in result.notes)

    def test_non_mapping_step_skipped_with_note(self):
        result = wf("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - just-a-string\n")
        assert result.jobs["a"].steps == []
        assert any("steps[0]" in note for note in result.notes)

    def test_step_without_run_or_uses_noted(self):
        result = wf("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - name: nothing\n")
        assert any("uses 도 run 도" in note for note in result.notes)

    def test_line_numbers(self):
        text = "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        job = wf(text).jobs["build"]
        assert job.line == 3
        assert job.steps[0].line == 6
        assert job.steps[0].run_line == 6


class TestWorkflowMeta:
    def test_name_and_env(self):
        text = "name: CI\non: push\nenv:\n  A: 1\n"
        result = wf(text)
        assert result.name == "CI"
        assert result.env == {"A": 1}

    def test_top_keys_recorded(self):
        assert "permission" in wf("on: push\npermission:\n  contents: read\n").extras["top_keys"]

    def test_trigger_label(self):
        assert wf("on: [push, pull_request, workflow_dispatch, schedule, release]\n").trigger_label().endswith("외")
        assert wf("on: push\n").trigger_label() == "push"

    def test_filename(self):
        assert wf("on: push\n").filename() == "t.yml"

    def test_parse_error_for_scalar_root(self):
        result = wf("just a string\n")
        assert "사전이" in result.parse_error

    def test_parse_error_for_empty(self):
        assert wf("") .parse_error == "빈 파일입니다"

    def test_parse_error_for_bad_yaml(self):
        assert wf("on: [push\n").parse_error

    def test_dup_keys_propagated(self):
        result = wf("on: push\npermissions:\n  contents: read\npermissions: write-all\n")
        assert result.dup_keys

    def test_steps_property(self):
        text = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: x\n  b:\n    runs-on: ubuntu-latest\n    steps:\n      - run: y\n"
        assert len(wf(text).steps) == 2

    def test_root_kept(self, tmp_path):
        path = tmp_path / "w.yml"
        path.write_text("on: push\n", encoding="utf-8")
        assert parse_file(path).root == tmp_path

    def test_secret_refs(self):
        text = """
on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - env:
          X: ${{ secrets.ONE }}
        run: echo ${{ secrets.TWO }}
"""
        names = {name for _, name in wf(text).secret_refs()}
        assert names == {"ONE", "TWO"}

    def test_effective_permissions(self):
        text = "on: push\npermissions:\n  contents: read\njobs:\n  a:\n    permissions: write-all\n"
        result = wf(text)
        assert result.effective_permissions(result.jobs["a"]) == "write-all"
