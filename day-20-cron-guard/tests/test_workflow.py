"""GitHub Actions 워크플로 읽기 — on.schedule·concurrency·jobs."""

from __future__ import annotations

import pytest

from cron_guard import workflow as workflowmod
from conftest import audit_wf, ids


def parse(text: str, path: str = "nightly.yml"):
    return workflowmod.parse_workflow(text, path)


SCHEDULE = """name: {name}
on:
  schedule:
    - cron: '{cron}'
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
"""


class TestParse:
    def test_basic(self):
        workflow = parse(SCHEDULE.format(name="nightly", cron="0 9 * * *"))
        assert workflow.name == "nightly"
        assert len(workflow.crons) == 1
        assert workflow.crons[0].expression == "0 9 * * *"
        assert workflow.crons[0].line == 4
        assert workflow.events == ["schedule"]

    def test_on_as_list(self):
        workflow = parse("name: a\non: [push, schedule]\njobs: {}\n")
        assert workflow.events == ["push", "schedule"]

    def test_yaml_boolean_on_key(self):
        # PyYAML 은 YAML 1.1 이라 `on` 을 True 로 읽는다 — 그래도 찾아야 한다
        import yaml
        data = yaml.safe_load(SCHEDULE.format(name="a", cron="0 9 * * *"))
        assert True in data
        workflow = parse(SCHEDULE.format(name="a", cron="0 9 * * *"))
        assert len(workflow.crons) == 1

    def test_multiple_schedules(self):
        text = """name: a
on:
  schedule:
    - cron: '0 9 * * *'
    - cron: '*/30 * * * *'
jobs:
  build:
    runs-on: ubuntu-latest
"""
        workflow = parse(text)
        assert [item.expression for item in workflow.crons] == ["0 9 * * *", "*/30 * * * *"]
        assert [item.line for item in workflow.crons] == [4, 5]

    def test_concurrency_string(self):
        text = SCHEDULE.format(name="a", cron="0 9 * * *") + "concurrency: nightly\n"
        assert parse(text).has_concurrency

    def test_concurrency_dict(self):
        text = SCHEDULE.format(name="a", cron="0 9 * * *") + "concurrency:\n  group: nightly\n"
        assert parse(text).has_concurrency

    def test_jobs_without_timeout(self):
        workflow = parse(SCHEDULE.format(name="a", cron="0 9 * * *"))
        assert workflow.jobs == ["build"]
        assert workflow.jobs_without_timeout == 1

    def test_jobs_with_timeout(self):
        text = SCHEDULE.format(name="a", cron="0 9 * * *").replace(
            "    runs-on", "    timeout-minutes: 20\n    runs-on")
        workflow = parse(text)
        assert workflow.jobs_without_timeout == 0

    def test_no_schedule(self):
        workflow = parse("name: a\non: push\njobs:\n  b:\n    runs-on: ubuntu-latest\n")
        assert workflow.crons == []
        assert any(issue.kind == "no-schedule" for issue in workflow.issues)

    def test_schedule_not_list(self):
        workflow = parse("name: a\non:\n  schedule: 5\njobs: {}\n")
        assert any(issue.kind == "schedule-shape" for issue in workflow.issues)

    def test_empty_schedule(self):
        workflow = parse("name: a\non:\n  schedule: []\njobs: {}\n")
        assert any(issue.kind == "empty-schedule" for issue in workflow.issues)

    def test_item_without_cron(self):
        workflow = parse("name: a\non:\n  schedule:\n    - every: day\njobs: {}\n")
        assert any(issue.kind == "schedule-item" for issue in workflow.issues)

    def test_invalid_cron_is_copied(self):
        workflow = parse(SCHEDULE.format(name="a", cron="0 0 9 * * *"))
        assert any(issue.kind == "six-fields" for issue in workflow.issues)
        assert workflow.issues[0].line == 4

    def test_yaml_error(self):
        workflow = parse("name: [unclosed\n")
        assert any(issue.kind == "yaml-error" for issue in workflow.issues)

    def test_non_mapping(self):
        workflow = parse("- a\n- b\n")
        assert any(issue.kind == "yaml-shape" for issue in workflow.issues)


class TestAudit:
    def test_utc_warning(self):
        result = audit_wf(SCHEDULE.format(name="a", cron="0 9 * * *"))
        assert "gha-utc" in ids(result)
        assert "18:00" in result.findings[0].detail or any("18:00" in item.detail for item in result.findings)

    def test_under_five_minutes(self):
        result = audit_wf(SCHEDULE.format(name="a", cron="*/2 * * * *"))
        assert "gha-under-5min" in ids(result)

    def test_five_minutes_is_allowed(self):
        result = audit_wf(SCHEDULE.format(name="a", cron="*/5 * * * *"))
        assert "gha-under-5min" not in ids(result)

    def test_no_concurrency_and_60_days(self):
        result = audit_wf(SCHEDULE.format(name="a", cron="0 9 * * *"))
        assert {"gha-no-concurrency", "gha-60-days"} <= ids(result)

    def test_timeout_rule(self):
        result = audit_wf(SCHEDULE.format(name="a", cron="0 9 * * *"))
        assert "gha-timeout" in ids(result)

    def test_many_schedules(self):
        text = """name: a
on:
  schedule:
    - cron: '0 9 * * *'
    - cron: '0 10 * * *'
jobs:
  b:
    timeout-minutes: 5
    runs-on: ubuntu-latest
"""
        assert "gha-many-schedules" in ids(audit_wf(text))

    def test_no_schedule_reported(self):
        result = audit_wf("name: a\non: push\njobs: {}\n")
        assert "gha-no-schedule" in ids(result)

    def test_yaml_error_reported(self):
        assert "yaml-error" in ids(audit_wf("name: [unclosed\n"))

    def test_read_missing(self):
        with pytest.raises(workflowmod.GuardError):
            workflowmod.read_workflow("/nope/x.yml")

    def test_looks_like(self, tmp_path):
        path = tmp_path / "a.yml"
        path.write_text(SCHEDULE.format(name="a", cron="0 9 * * *"), encoding="utf-8")
        assert workflowmod.looks_like_workflow(path)
        path2 = tmp_path / "b.yml"
        path2.write_text("name: b\non: push\njobs: {}\n", encoding="utf-8")
        assert not workflowmod.looks_like_workflow(path2)
