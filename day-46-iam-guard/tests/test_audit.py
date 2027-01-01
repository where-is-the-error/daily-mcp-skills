"""채점 — 점수·판정·통계·전후 비교."""

from __future__ import annotations

import json

from helpers import ACCOUNT, OBJECT_ARN, allow, doc, policy
from iam_guard.audit import (
    audit_file,
    audit_policy,
    audit_text,
    compare_audits,
    score_of,
    verdict_of,
)
from iam_guard.policy import load_text


def test_score_formula_and_verdicts():
    assert score_of({"block": 0, "warn": 0, "note": 3, "hold": 0}) == 100
    assert score_of({"block": 1, "warn": 0, "note": 0, "hold": 0}) == 75
    assert score_of({"block": 0, "warn": 2, "note": 0, "hold": 0}) == 84
    assert score_of({"block": 10, "warn": 0, "note": 0, "hold": 0}) == 0
    assert verdict_of({"block": 0, "warn": 0, "note": 5, "hold": 0}) == "pass"
    assert verdict_of({"block": 0, "warn": 1, "note": 0, "hold": 0}) == "warn"
    assert verdict_of({"block": 1, "warn": 0, "note": 0, "hold": 0}) == "hold"
    assert verdict_of({"block": 0, "warn": 0, "note": 0, "hold": 1}) == "hold"


def test_stats_counts_actions_resources_conditions():
    _, result = audit_text(policy(
        allow(action=["s3:GetObject", "s3:Put*"], resource=["arn:aws:s3:::b/a", "arn:aws:s3:::b/b"]),
        allow(action="s3:ListBucket", resource="arn:aws:s3:::b",
              Condition={"StringLike": {"s3:prefix": ["app/*"]}}),
        {"Effect": "Deny", "Action": "s3:*", "Resource": "arn:aws:s3:::b/*"},
    ), name="stats.json")
    s = result.stats
    assert s["statements"] == 3 and s["allow"] == 2 and s["deny"] == 1
    assert s["action_entries"] == 4
    assert s["wildcard_entries"] >= 2
    assert s["service_count"] == 1 and s["services"] == ["s3"]
    assert s["resources"] == 4 and s["star_resources"] == 0
    assert s["condition_statements"] == 1 and s["condition_keys"] == ["s3:prefix"]
    assert s["expanded_allow_actions"] > 0
    assert s["access_levels"].get("R", 0) > 0
    assert s["size_chars"] == len("".join(policy(
        allow(action=["s3:GetObject", "s3:Put*"], resource=["arn:aws:s3:::b/a", "arn:aws:s3:::b/b"]),
        allow(action="s3:ListBucket", resource="arn:aws:s3:::b",
              Condition={"StringLike": {"s3:prefix": ["app/*"]}}),
        {"Effect": "Deny", "Action": "s3:*", "Resource": "arn:aws:s3:::b/*"},
    ).split()))


def test_clean_and_dirty_verdicts():
    clean = audit_policy(load_text(policy(allow()), name="clean.json"))
    assert clean.score == 100 and clean.verdict == "pass" and clean.exit_code() == 0
    warn = audit_policy(load_text(policy(allow(action="s3:Get*")), name="warn.json"))
    assert warn.verdict == "warn" and warn.exit_code() == 1 and 0 < warn.score < 100
    block = audit_policy(load_text(policy(allow(action="iam:*", resource="*")), name="block.json"))
    assert block.verdict == "hold" and block.exit_code() == 2
    broken = audit_policy(load_text("{", name="broken.json"))
    assert broken.verdict == "hold" and broken.counts["block"] == 1
    assert "점수" in broken.summary_line() and "판정" in broken.summary_line()


def test_audit_file_and_text(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(policy(allow()), encoding="utf-8")
    d, r = audit_file(path, context="user-inline")
    assert d.name == "p.json" and r.context == "user-inline"
    d2, r2 = audit_text(policy(allow()), name="inline.json")
    assert d2.name == "inline.json" and r2.score == 100


def test_compare_audits_resolved_new_remaining():
    before = audit_policy(load_text(policy({"Effect": "allow", "Action": ["s3:getobject", "s3:GetObject"],
                                            "Resource": OBJECT_ARN}), name="b.json"))
    after = audit_policy(load_text(policy({"Effect": "Allow", "Action": "s3:GetObject",
                                           "Resource": "*"}), name="a.json"))
    cmp = compare_audits(before, after)
    assert "stmt-effect-case" in cmp.resolved_rules
    assert "act-action-case" in cmp.resolved_rules or "act-duplicate" in cmp.resolved_rules
    assert "res-star-allow" in cmp.new_rules
    assert cmp.new_findings >= 1 and cmp.resolved_findings >= 1
    assert cmp.before_score == before.score and cmp.after_score == after.score


def test_stats_json_serializable():
    _, result = audit_text(policy(allow()), name="s.json")
    payload = {"score": result.score, "verdict": result.verdict, "counts": result.counts,
               "stats": result.stats}
    assert json.loads(json.dumps(payload, ensure_ascii=False))["stats"]["statements"] == 1
