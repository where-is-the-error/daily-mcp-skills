"""examples/ 의 워크플로가 문서에 적은 그대로 판정되는지 (README 와 코드가 갈라지지 않게)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ci_guard.audit import scan_paths

from conftest import ids

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture(scope="module")
def audits():
    return {audit.workflow.filename(): audit for audit in scan_paths([EXAMPLES])}


def test_examples_exist(audits):
    assert {"good.yml", "fixable.yml", "pr-target-pwn.yml",
            "pr-before.yml", "pr-after.yml"} <= set(audits)


def test_good_is_clean(audits):
    audit = audits["good.yml"]
    assert audit.score == 100
    assert audit.verdict == "통과"
    assert ids(audit) == set()


def test_fixable_is_warn(audits):
    audit = audits["fixable.yml"]
    assert audit.verdict == "주의"
    assert ids(audit) == {"permissions-missing", "unpinned-tag", "timeout-missing"}


def test_pwn_is_held(audits):
    audit = audits["pr-target-pwn.yml"]
    assert audit.verdict == "보류"
    assert audit.score == 0
    assert {"pr-target", "pr-target-secrets", "pr-target-head",
            "inject-title", "inject-env-file"} <= ids(audit)


def test_pwn_line_points_at_real_expression(audits):
    audit = audits["pr-target-pwn.yml"]
    finding = [f for f in audit.findings if f.rule.id == "inject-title"][0]
    lines = (EXAMPLES / "pr-target-pwn.yml").read_text(encoding="utf-8").splitlines()
    assert "github.event.pull_request.title" in lines[finding.line - 1]


def test_before_is_held(audits):
    audit = audits["pr-before.yml"]
    assert audit.score == 49
    assert audit.verdict == "보류"
    assert "inject-title" in ids(audit)


def test_after_is_clean(audits):
    audit = audits["pr-after.yml"]
    assert audit.score == 100
    assert audit.verdict == "통과"


def test_good_file_is_pinned(audits):
    stats = audits["good.yml"].stats()
    assert stats["pinned"] == stats["uses"] == 2
