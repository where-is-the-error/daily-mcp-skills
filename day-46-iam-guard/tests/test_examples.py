"""예제 — before → after 점수·규칙 개선, 자동 수정."""

from __future__ import annotations

import re

from helpers import AFTER_ID, AFTER_TRUST, BEFORE_ID, BEFORE_TRUST
from iam_guard.audit import audit_file
from iam_guard.fix import write_fixed
from iam_guard.policy import load_file


def test_before_identity_policy_scores_zero_and_hold():
    doc, result = audit_file(BEFORE_ID, context="managed")
    assert result.score == 0 and result.verdict == "hold" and result.exit_code() == 2
    assert result.counts == {"block": 13, "warn": 30, "note": 5, "hold": 0}
    assert doc.kind_detected == "mixed" and len(doc.statements) == 10
    rules = {f.rule for f in result.findings}
    for expected in ("risk-admin-star", "act-action-unknown", "act-service-unknown",
                     "act-sensitive-service-wildcard", "prin-star-unconditional",
                     "risk-notaction-allow-star", "stmt-effect-invalid", "stmt-resource-missing",
                     "cond-bool-invalid", "cond-operator-unknown", "cond-ip-any",
                     "doc-mixed-principal", "res-arn-account-invalid"):
        assert expected in rules, expected


def test_after_identity_policy_is_clean():
    doc, result = audit_file(AFTER_ID, context="managed")
    assert result.score == 100 and result.verdict == "pass" and result.exit_code() == 0
    assert result.findings == []
    assert doc.kind == "identity" and result.stats["statements"] == 5
    assert result.stats["size_chars"] < result.stats["limit"]


def test_trust_before_and_after():
    doc, before = audit_file(BEFORE_TRUST, context="trust")
    assert before.score == 0 and before.verdict == "hold"
    assert before.counts == {"block": 3, "warn": 7, "note": 2, "hold": 0}
    assert doc.kind == "trust"
    rules = {f.rule for f in before.findings}
    assert {"prin-star-unconditional", "trust-federated-no-condition", "prin-account-invalid",
            "trust-service-confused-deputy", "trust-action-not-sts", "trust-federated-no-aud",
            "trust-account-root-unconditional"} <= rules
    doc2, after = audit_file(AFTER_TRUST, context="trust")
    assert doc2.kind == "trust"
    assert after.score == 100 and after.verdict == "pass" and after.findings == []


def test_fix_improves_before_without_breaking_meaning(tmp_path):
    doc = load_file(BEFORE_ID)
    out = tmp_path / "policy-fixed.json"
    res = write_fixed(doc, out)
    assert len(res.changes) == 9
    assert res.comparison.resolved_findings == 9
    assert set(res.comparison.resolved_rules) == {
        "stmt-effect-case", "act-action-case", "act-duplicate", "act-whitespace",
        "res-duplicate", "res-whitespace", "cond-operator-case",
    }
    assert res.comparison.new_rules == []
    assert res.after.counts["block"] == 13 and res.after.counts["note"] == 0
    assert res.after.counts["warn"] == 26
    text = out.read_text(encoding="utf-8")
    assert " s3:GetObjct " not in text and '"allow"' not in text
    # 세 번째 문장이 그대로 남아 있다 (뜻 보존)
    assert "iam:*" in text and '"*"' in text


def test_examples_do_not_contain_school_names():
    for path in (BEFORE_ID, AFTER_ID, BEFORE_TRUST, AFTER_TRUST):
        text = open(path, encoding="utf-8").read()
        assert "동양미래" not in text
        assert not re.search(r"#\w+대학교", text)
