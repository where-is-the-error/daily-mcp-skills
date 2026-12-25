"""예제 before → after 실측 — 숫자가 바뀌면 테스트도 같이 본다."""

from __future__ import annotations

import json
from pathlib import Path

from playbook_guard import audit, model as M, report, rules as R
from testkit import EXAMPLES, load_example


def test_before_example_numbers():
    project = load_example("before")
    result = audit.audit_project(project)
    assert len(project.plays) == 1
    assert len(project.all_tasks()) == 16 and len(project.all_handlers()) == 1
    assert result.score == 0 and result.verdict == "hold"
    assert result.counts == {R.BLOCK: 21, R.WARN: 34, R.NOTE: 31, R.HOLD: 0}
    assert len(result.rules_hit) == 48
    for must in ("play-remote-user-root", "module-user-password-plain", "yaml11-mode-bare-int",
                 "module-tls-verify-off", "module-command-metachar", "secret-debug-secret",
                 "cfg-host-key-checking-off", "inv-plaintext-password", "handler-notify-missing",
                 "module-template-no-validate" if False else "module-copy-no-validate"):
        assert must in result.rules_hit, must


def test_after_example_numbers():
    project = load_example("after")
    result = audit.audit_project(project)
    assert result.score == 100 and result.verdict == "pass"
    assert result.counts == {R.BLOCK: 0, R.WARN: 0, R.NOTE: 18, R.HOLD: 0}
    assert len(result.rules_hit) == 7


def test_before_to_after_resolves_41_rules_without_new():
    before = audit.audit_project(load_example("before"))
    after = audit.audit_project(load_example("after"))
    diff = audit.compare_audits(before, after)
    assert len(diff["resolved"]) == 41
    assert diff["new"] == []
    assert diff["before_score"] == 0 and diff["after_score"] == 100
    assert diff["before_verdict"] == "보류" and diff["after_verdict"] == "통과"


def test_examples_have_expected_files():
    for name in ("before", "after"):
        root = EXAMPLES / name
        for rel in ("ansible.cfg", "site.yml", "requirements.yml", "inventory/hosts.ini",
                    "group_vars/all.yml", "roles/webapp/tasks/main.yml",
                    "roles/webapp/handlers/main.yml", "roles/webapp/meta/main.yml"):
            assert (root / rel).exists(), f"{name}: {rel}"
    for rel in ("roles/webapp/defaults/main.yml", "roles/webapp/meta/argument_specs.yml"):
        assert (EXAMPLES / "after" / rel).exists()
        assert not (EXAMPLES / "before" / rel).exists()


def test_examples_readme_exists():
    text = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    assert "before" in text and "after" in text and "playbook-guard" in text
    assert "0/100" in text and "100/100" in text


def test_no_secret_value_leaks_in_any_report():
    project = load_example("before")
    result = audit.audit_project(project)
    blob = json.dumps(result.as_dict(), ensure_ascii=False)
    for secret in ("S3cr3t-Pa55!", "AdminPass!234", "PlaintextPass123", "SuperSecret123", "tok_live_9f8e7d6c5b4a"):
        assert secret not in blob, secret
    texts = [report.audit_text(project, result, limit=200), report.secret_report_text(project),
             report.yaml_report_text(project), report.config_report_text(project)]
    for secret in ("S3cr3t-Pa55!", "PlaintextPass123", "SuperSecret123"):
        assert all(secret not in t for t in texts)
