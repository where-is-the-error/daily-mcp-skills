"""린트의 세부 동작 — 중복 억제·제안·hold·조건 해석."""

from __future__ import annotations

import os

from helpers import ACCOUNT, BUCKET_ARN, OBJECT_ARN, ROLE_ARN, allow, doc, findings, policy, rules
from iam_guard import actions as actions_mod
from iam_guard.audit import audit_policy
from iam_guard.lint import lint_policy
from iam_guard.policy import load_text


def rule_list(findings_list):
    return [f.rule for f in findings_list]


def test_unknown_action_suggests_near_name():
    fs = findings([allow(action="s3:GetObjct")])
    hit = [f for f in fs if f.rule == "act-action-unknown"][0]
    assert "s3:GetObject" in hit.detail


def test_unknown_service_suggests_and_mentions_service():
    fs = findings([allow(action="s4:ListBuckets")])
    hit = [f for f in fs if f.rule == "act-service-unknown"][0]
    assert "'s4'" in hit.detail


def test_admin_star_suppresses_derived_warnings():
    fs = findings([allow(action="*", resource="*")])
    got = rule_list(fs)
    assert "risk-admin-star" in got
    assert "act-star" in got
    for suppressed in ("risk-passrole-unscoped", "risk-privesc-iam-write",
                       "risk-sensitive-read-star", "risk-sts-assumerole-star",
                       "risk-privesc-passrole-chain"):
        assert suppressed not in got


def test_everything_except_notaction_star():
    fs = findings([{"Effect": "Allow", "NotAction": ["iam:DeleteUser"], "Resource": "*"}])
    got = rule_list(fs)
    assert "risk-notaction-allow-star" in got and "risk-notaction-allow" not in got
    assert any(f.rule == "risk-notaction-allow-star" and "iam:deleteuser" in f.detail for f in fs)


def test_s3_mismatch_reported_once_per_statement():
    fs = findings([allow(action=["s3:GetObject", "s3:GetObjectAcl", "s3:GetObjectVersion"],
                         resource=BUCKET_ARN)])
    hits = [f for f in fs if f.rule == "act-s3-object-vs-bucket"]
    assert len(hits) == 1
    assert "s3:getobject" in hits[0].detail and "s3:getobjectacl" in hits[0].detail


def test_s3_bucket_action_on_object_arn():
    fs = findings([allow(action="s3:ListBucket", resource="arn:aws:s3:::bucket-name/*")])
    assert any(f.rule == "act-s3-object-vs-bucket" and "버킷 액션" in f.detail for f in fs)


def test_whitespace_is_not_a_second_unknown_error():
    fs = findings([allow(action=" s3:GetObject ")])
    got = rule_list(fs)
    assert "act-whitespace" in got and "act-action-unknown" not in got


def test_first_letter_case_note_is_skipped():
    assert "act-action-case" not in rules([allow(action="glue:getPartition",
                                                  resource="arn:aws:glue:ap-northeast-2:123456789012:table/db/t")])
    assert "act-action-case" in rules([allow(action="s3:getobject")])


def test_service_wildcard_sensitive_needs_star_resource_and_no_condition():
    with_star = rules([allow(action="iam:*", resource="*")])
    assert "act-sensitive-service-wildcard" in with_star
    with_cond = rules([allow(action="iam:*", resource="*",
                             Condition={"Bool": {"aws:MultiFactorAuthPresent": "true"}})])
    assert "act-sensitive-service-wildcard" not in with_cond
    assert "act-service-wildcard" in with_cond
    scoped = rules([allow(action="iam:*", resource=ROLE_ARN)])
    assert "act-sensitive-service-wildcard" not in scoped


def test_permission_management_wildcard_detail():
    fs = findings([allow(action="iam:Attach*", resource="*")])
    hit = [f for f in fs if f.rule == "risk-permission-management-wildcard"][0]
    assert "iam:Attach" in hit.detail and "권한 관리" in hit.detail


def test_passrole_with_condition_is_not_unscoped():
    fs = findings([allow(action="iam:PassRole", resource="*",
                         Condition={"StringEquals": {"iam:PassedToService": "lambda.amazonaws.com"}})])
    assert "risk-passrole-unscoped" not in rule_list(fs)


def test_passrole_chain_across_statements():
    fs = findings([
        allow(action="iam:PassRole", resource=ROLE_ARN),
        allow(action="lambda:CreateFunction",
              resource=f"arn:aws:lambda:ap-northeast-2:{ACCOUNT}:function:app"),
    ])
    hits = [f for f in fs if f.rule == "risk-privesc-passrole-chain"]
    assert len(hits) == 1 and "lambda:CreateFunction" in hits[0].detail


def test_deny_only_does_not_trigger_allow_risks():
    fs = findings([{"Effect": "Deny", "Action": "*", "Resource": "*"}])
    got = rule_list(fs)
    assert "risk-admin-star" not in got and "act-star" not in got
    assert "doc-deny-only" in got


def test_condition_flow_into_lint():
    fs = findings([allow(Condition={"stringequals": {"aws:PrincipalAccount": ACCOUNT,
                                                     "aws:SecurTransport": "true"}})])
    got = rule_list(fs)
    assert "cond-operator-case" in got and "cond-key-aws-unknown" in got


def test_condition_not_object_inside_operator():
    fs = findings([allow(Condition={"StringEquals": "x"})])
    assert "cond-not-object" in rule_list(fs)


def test_missing_action_db_is_hold(monkeypatch):
    monkeypatch.setenv("IAM_GUARD_ACTION_DB", "/nonexistent/actions.tsv.gz")
    actions_mod.reset_cache()
    try:
        result = audit_policy(load_text(policy(allow()), name="t.json"))
        got = [f.rule for f in result.findings]
        assert "doc-action-db-missing" in got
        assert result.verdict == "hold"
        assert all(f.severity != "block" for f in result.findings if f.rule == "doc-action-db-missing")
        # 액션 표가 없어도 문법·구조 검사는 그대로
        assert "stmt-effect-invalid" in [f.rule for f in audit_policy(
            load_text(policy({"Effect": "Permit", "Action": "s3:GetObject", "Resource": OBJECT_ARN}),
                      name="t2.json")).findings]
    finally:
        actions_mod.reset_cache()


def test_findings_have_lines_and_statement_index():
    fs = findings([allow(Sid="One"), allow(action="s3:GetObjct")])
    target = [f for f in fs if f.rule == "act-action-unknown"][0]
    assert target.stmt == 1 and target.line is not None and target.file == "test.json"
    assert "문장 #2" in target.where()


def test_duplicate_key_reported_for_statement_object():
    text = ('{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Effect":"Deny",'
            '"Action":"s3:GetObject","Resource":"arn:aws:s3:::b/*"}]}')
    fs = lint_policy(load_text(text, name="dup.json"))
    hits = [f for f in fs if f.rule == "doc-duplicate-key"]
    assert hits and "Effect" in hits[0].detail


def test_notresource_only_statement():
    fs = findings([{"Effect": "Allow", "Action": "s3:GetObject", "NotResource": OBJECT_ARN}])
    got = rule_list(fs)
    assert "risk-notresource-allow" in got and "stmt-resource-missing" not in got


def test_trust_with_resource_and_conditions_ok():
    fs = findings([{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                    "Action": "sts:AssumeRole",
                    "Condition": {"StringEquals": {"aws:SourceAccount": ACCOUNT},
                                  "ArnLike": {"aws:SourceArn": f"arn:aws:lambda:ap-northeast-2:{ACCOUNT}:function:app"}}}])
    assert fs == []
