"""점수·판정·여러 파일 — 무엇이 걸렸나로 매긴다."""

from __future__ import annotations

from pathlib import Path

import pytest

from ci_guard import rules
from ci_guard.audit import audit, audit_file, audit_text, compare, find_workflows, scan_paths

from conftest import ids, result

CLEAN = """
on: push
permissions:
  contents: read
concurrency: ci
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
        with:
          persist-credentials: false
      - run: python -m pytest
"""

WARN_ONLY = """
on: push
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
"""

INFO_ONLY = """
on: push
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
"""

BLOCK = """
on: pull_request_target
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo "${{ github.event.pull_request.title }}"
"""


class TestScore:
    def test_clean_is_100(self):
        audit = result(CLEAN)
        assert audit.score == 100
        assert audit.verdict == "통과"
        assert audit.exit_code == 0

    def test_warn_only(self):
        audit = result(WARN_ONLY)
        assert audit.score == 92
        assert audit.verdict == "주의"
        assert audit.exit_code == 1

    def test_info_only(self):
        audit = result(INFO_ONLY)
        assert audit.score == 98
        assert audit.verdict == "통과"
        assert audit.exit_code == 0

    def test_block_holds_even_with_high_score(self):
        audit = result(BLOCK)
        assert audit.verdict == "보류"
        assert audit.exit_code == 2
        assert audit.score < 100

    def test_floor_is_zero(self):
        audit = result("on: pull_request_target\nenv:\n  T: ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"
                       "jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
                       "      - run: echo \"${{ github.event.pull_request.title }}\"\n"
                       "      - run: echo \"${{ github.head_ref }}\"\n")
        assert audit.score == 0

    def test_parse_error_scores_zero(self):
        audit = result("on: [push\n")
        assert audit.score == 0
        assert audit.verdict == "보류"

    def test_weights(self):
        assert rules.SEVERITY_WEIGHT == {"block": 25, "warn": 8, "info": 2}


class TestCounts:
    def test_counts_and_domains(self):
        audit = result(BLOCK)
        counts = audit.counts()
        assert counts["block"] >= 2
        assert dict(audit.by_domain())

    def test_stats(self):
        stats = result(CLEAN).stats()
        assert stats["jobs"] == 1
        assert stats["steps"] == 2
        assert stats["uses"] == 1
        assert stats["pinned"] == 1
        assert stats["runs"] == 1

    def test_triggered_unique(self):
        audit = result(WARN_ONLY)
        assert len(audit.triggered()) == len(set(audit.triggered()))


class TestAuditEntryPoints:
    def test_audit_text(self):
        assert audit_text("on: push\njobs: {}\n").verdict == "보류"

    def test_audit_file(self, repo):
        path = repo / ".github" / "workflows" / "ci.yml"
        path.write_text(CLEAN, encoding="utf-8")
        assert audit_file(path).score == 100

    def test_audit_file_missing(self, tmp_path):
        audit = audit_file(tmp_path / "nope.yml")
        assert audit.verdict == "보류"
        assert "unparsable" in ids(audit)


class TestFindingWorkflows:
    def test_dir_with_github_workflows(self, repo):
        (repo / ".github" / "workflows" / "a.yml").write_text(CLEAN, encoding="utf-8")
        (repo / ".github" / "workflows" / "b.yaml").write_text(WARN_ONLY, encoding="utf-8")
        names = sorted(p.name for p in find_workflows(repo))
        assert names == ["a.yml", "b.yaml"]

    def test_single_file(self, repo):
        path = repo / ".github" / "workflows" / "a.yml"
        path.write_text(CLEAN, encoding="utf-8")
        assert find_workflows(path) == [path]

    def test_missing_path(self, tmp_path):
        assert find_workflows(tmp_path / "nope") == []

    def test_scan_paths(self, repo):
        (repo / ".github" / "workflows" / "a.yml").write_text(CLEAN, encoding="utf-8")
        (repo / ".github" / "workflows" / "b.yml").write_text(WARN_ONLY, encoding="utf-8")
        audits = scan_paths([repo])
        assert len(audits) == 2
        assert {a.workflow.filename() for a in audits} == {"a.yml", "b.yml"}

    def test_scan_root_guess(self, repo):
        path = repo / ".github" / "workflows" / "a.yml"
        path.write_text("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: ./tools/hello\n",
                        encoding="utf-8")
        audits = scan_paths([repo])
        assert "local-action-missing" not in ids(audits[0])


class TestCompare:
    def test_compare(self):
        before = audit_text("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n")
        after = audit_text("on: push\npermissions:\n  contents: read\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
                           "    timeout-minutes: 5\n    steps:\n      - run: echo hi\n")
        diff = compare(before, after)
        assert diff["after_score"] > diff["before_score"]
        assert "permissions-missing" in diff["lost_rules"]
        assert "timeout-missing" in diff["lost_rules"]

    def test_compare_identical(self):
        audit = audit_text(CLEAN)
        diff = compare(audit, audit)
        assert diff["lost_rules"] == [] and diff["new_rules"] == []
