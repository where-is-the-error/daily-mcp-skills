"""보고서 — 사람이 읽는 글, JSON, SARIF."""

from __future__ import annotations

import json

import pytest

from ci_guard import report, rules
from ci_guard.audit import audit_text

PR = """
name: PR labeler
on: pull_request_target
jobs:
  label:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Read
        run: echo "${{ github.event.pull_request.title }}"
"""

CLEAN = """
on: push
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
        with:
          persist-credentials: false
      - run: pytest
"""


@pytest.fixture
def pr_audit():
    return audit_text(PR, "pr.yml")


@pytest.fixture
def clean_audit():
    return audit_text(CLEAN, "clean.yml")


def test_header_has_facts(pr_audit):
    text = report.header(pr_audit)
    assert "pr.yml" in text
    assert "PR labeler" in text
    assert "pull_request_target" in text
    assert "잡 1" in text


def test_render_audit(pr_audit):
    text = report.render_audit(pr_audit)
    assert "판정 보류" in text
    assert "/100" in text
    assert "규칙 62종" in text
    assert "pr-target" in text
    assert "고치기:" in text


def test_render_audit_severity_filter(pr_audit):
    only_block = report.render_audit(pr_audit, severity="block")
    assert "unpinned-tag" not in only_block
    assert "pr-target" in only_block


def test_render_audit_limit(pr_audit):
    text = report.render_audit(pr_audit, limit=1)
    assert "그 밖에" in text


def test_render_clean(clean_audit):
    assert "걸린 규칙이 없습니다" in report.render_audit(clean_audit)


def test_render_summary(pr_audit, clean_audit):
    text = report.render_summary([pr_audit, clean_audit])
    assert "pr.yml" in text and "clean.yml" in text
    assert "파일 2개" in text
    assert "평균 점수" in text


def test_render_summary_empty():
    assert "찾지 못했습니다" in report.render_summary([])


def test_render_jobs(pr_audit):
    text = report.render_jobs(pr_audit)
    assert "■ label" in text
    assert "ubuntu-latest" in text
    assert "시간 없음" in text
    assert "남의 값" in text


def test_render_uses(pr_audit):
    text = report.render_uses(pr_audit)
    assert "actions/checkout" in text
    assert "태그(옮겨질 수 있음)" in text
    assert "고정 0개" in text


def test_render_uses_when_none(clean_audit):
    assert "부르는 액션이 없습니다" not in report.render_uses(clean_audit)


def test_render_injection(pr_audit):
    text = report.render_injection(pr_audit)
    assert "github.event.pull_request.title" in text
    assert "큰따옴표" in text


def test_render_injection_none():
    audit = audit_text("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n")
    assert "표현식이 없습니다" in report.render_injection(audit)


def test_render_secrets(pr_audit):
    audit = audit_text("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ${{ secrets.A }}\n")
    assert "A" in report.render_secrets(audit)


def test_render_secrets_none(clean_audit):
    assert "secrets.NAME 이 없습니다" in report.render_secrets(clean_audit)


def test_render_secrets_pr_notes():
    audit = audit_text("on: pull_request\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ${{ secrets.A }}\n")
    assert "포크 PR 에서는 시크릿이 빈 값" in report.render_secrets(audit)


def test_render_compare(pr_audit, clean_audit):
    text = report.render_compare(pr_audit, clean_audit)
    assert "→" in text
    assert "사라진 규칙" in text
    assert "새로 걸린 규칙" in text


def test_render_catalog_all():
    text = report.render_catalog()
    assert "규칙 62종" in text
    assert "pr-target" in text
    assert "── 트리거" in text


def test_render_catalog_domain():
    text = report.render_catalog(domain="주입")
    assert "inject-title" in text
    assert "pr-target" not in text


def test_render_rule():
    text = report.render_rule(rules.BY_ID["pr-target"])
    assert "왜:" in text and "문제 아닌 때:" in text and "고치기:" in text


def test_to_dict(pr_audit):
    data = report.to_dict(pr_audit)
    assert data["file"] == "pr.yml"
    assert data["verdict"] == "보류"
    assert data["counts"]["block"] >= 1
    assert data["findings"][0]["rule"]
    assert data["stats"]["jobs"] == 1


def test_to_json_single(pr_audit):
    data = json.loads(report.to_json([pr_audit]))
    assert isinstance(data, dict)
    assert data["score"] == pr_audit.score


def test_to_json_many(pr_audit, clean_audit):
    data = json.loads(report.to_json([pr_audit, clean_audit]))
    assert isinstance(data, list) and len(data) == 2


def test_to_sarif(pr_audit, clean_audit):
    data = json.loads(report.to_sarif([pr_audit, clean_audit]))
    assert data["version"] == "2.1.0"
    run = data["runs"][0]
    assert run["tool"]["driver"]["name"] == "ci-guard"
    assert run["results"]
    levels = {result["level"] for result in run["results"]}
    assert levels <= {"error", "warning", "note"}
    result = run["results"][0]
    assert result["locations"][0]["physicalLocation"]["region"]["startLine"] >= 1
    rule_ids = {rule["id"] for rule in run["tool"]["driver"]["rules"]}
    assert {item["ruleId"] for item in run["results"]} <= rule_ids


def test_to_sarif_only_used_rules(clean_audit):
    data = json.loads(report.to_sarif([clean_audit]))
    assert data["runs"][0]["results"] == []
    assert data["runs"][0]["tool"]["driver"]["rules"] == []


def test_limits_mention_no_execution():
    assert "실행하지 않습니다" in report.LIMITS
    assert "네트워크를 쓰지 않습니다" in report.LIMITS
