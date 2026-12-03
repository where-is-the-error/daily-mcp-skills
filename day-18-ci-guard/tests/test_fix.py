"""고치기 — 기계적으로 바꿔도 뜻이 안 바뀌는 것만, 새 파일에만."""

from __future__ import annotations

from pathlib import Path

import pytest

from ci_guard import fix
from ci_guard.parse import parse_text

MISSING = """name: CI
on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
"""

WRITE_ALL = """name: CI
on: push
permissions: write-all
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
"""

JOB_WRITE_ALL = """on: push
permissions:
  contents: read
jobs:
  a:
    permissions: write-all
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
"""


class TestPlan:
    def test_add_default_permissions(self):
        proposals = fix.plan(parse_text(MISSING, "ci.yml"))
        kinds = [p.kind for p in proposals]
        assert "add-default-permissions" in kinds
        proposal = [p for p in proposals if p.kind == "add-default-permissions"][0]
        assert proposal.automatic
        assert "contents: read" in proposal.after

    def test_no_permission_proposal_when_present(self):
        kinds = [p.kind for p in fix.plan(parse_text(
            "on: push\npermissions:\n  contents: read\njobs: {}\n", "x.yml"))]
        assert "add-default-permissions" not in kinds

    def test_drop_write_all(self):
        proposals = fix.plan(parse_text(WRITE_ALL, "ci.yml"))
        proposal = [p for p in proposals if p.kind == "drop-write-all"][0]
        assert proposal.after == "permissions:\n  contents: read"

    def test_drop_job_level_write_all_keeps_indent(self):
        proposals = fix.plan(parse_text(JOB_WRITE_ALL, "ci.yml"))
        proposal = [p for p in proposals if p.kind == "drop-write-all"][0]
        assert proposal.after == "    permissions:\n      contents: read"

    def test_pin_is_manual_with_command(self):
        proposals = fix.plan(parse_text(MISSING, "ci.yml"))
        pin = [p for p in proposals if p.kind == "pin-action"][0]
        assert not pin.automatic
        assert pin.command == "gh api repos/actions/checkout/commits/v4 --jq .sha"

    def test_pin_skipped_when_already_sha(self):
        text = MISSING.replace("@v4", "@0123456789abcdef0123456789abcdef01234567")
        assert not [p for p in fix.plan(parse_text(text, "x.yml")) if p.kind == "pin-action"]

    def test_render_plan(self):
        text = fix.render_plan(fix.plan(parse_text(MISSING, "ci.yml")))
        assert "[자동]" in text and "[수동]" in text
        assert "gh api" in text

    def test_render_plan_empty(self):
        clean = "on: push\npermissions:\n  contents: read\njobs:\n  a:\n    runs-on: ubuntu-latest\n" \
                "    timeout-minutes: 5\n    steps:\n      - run: echo hi\n"
        assert "기계적으로 바꿀 것이 없습니다" in fix.render_plan(fix.plan(parse_text(clean, "x.yml")))


class TestApply:
    def test_prepends_permissions(self):
        text = fix.apply_text(parse_text(MISSING, "ci.yml"), fix.plan(parse_text(MISSING, "ci.yml")))
        assert text.startswith("# ci-guard")
        assert "permissions:\n  contents: read" in text
        assert "name: CI" in text

    def test_replaces_write_all(self):
        workflow = parse_text(WRITE_ALL, "ci.yml")
        text = fix.apply_text(workflow, fix.plan(workflow))
        assert "write-all" not in text
        assert "contents: read" in text

    def test_file_writes_new_and_keeps_original(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(MISSING, encoding="utf-8")
        out = tmp_path / "ci.fixed.yml"
        result = fix.apply_file(source, out)
        assert out.exists()
        assert source.read_text(encoding="utf-8") == MISSING
        assert result.before.score < result.after.score
        assert "permissions" in out.read_text(encoding="utf-8")

    def test_file_refuses_overwrite(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(MISSING, encoding="utf-8")
        out = tmp_path / "ci.fixed.yml"
        out.write_text("precious", encoding="utf-8")
        with pytest.raises(fix.FixError):
            fix.apply_file(source, out)
        assert out.read_text(encoding="utf-8") == "precious"

    def test_file_refuses_when_nothing_to_change(self, tmp_path):
        text = "on: push\npermissions:\n  contents: read\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
        source = tmp_path / "ci.yml"
        source.write_text(text, encoding="utf-8")
        with pytest.raises(fix.FixError):
            fix.apply_file(source, tmp_path / "out.yml")

    def test_result_render(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(WRITE_ALL, encoding="utf-8")
        result = fix.apply_file(source, tmp_path / "out.yml")
        text = result.render()
        assert "원본은 그대로" in text
        assert "사라진 규칙 permissions-write-all" in text

    def test_only_filter_leaves_other_kinds(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(WRITE_ALL, encoding="utf-8")
        with pytest.raises(fix.FixError):
            fix.apply_file(source, tmp_path / "out.yml", only=["add-default-permissions"])

    def test_only_filter_applies_matching_kind(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(WRITE_ALL, encoding="utf-8")
        result = fix.apply_file(source, tmp_path / "out.yml", only=["drop-write-all"])
        assert [p.kind for p in result.applied] == ["drop-write-all"]

    def test_output_reparses_with_same_jobs(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(JOB_WRITE_ALL, encoding="utf-8")
        out = tmp_path / "out.yml"
        fix.apply_file(source, out)
        after = parse_text(out.read_text(encoding="utf-8"), "out.yml")
        assert list(after.jobs) == ["a"]
        assert len(after.jobs["a"].steps) == 1

    def test_score_never_drops(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(MISSING, encoding="utf-8")
        result = fix.apply_file(source, tmp_path / "out.yml")
        assert result.after.score >= result.before.score

    def test_skipped_listed(self, tmp_path):
        source = tmp_path / "ci.yml"
        source.write_text(MISSING, encoding="utf-8")
        result = fix.apply_file(source, tmp_path / "out.yml")
        assert any(p.kind == "pin-action" for p in result.skipped)
