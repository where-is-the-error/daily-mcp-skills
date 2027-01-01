"""규칙 128종 배터리 — 규칙마다 실제로 걸리는 정책을 하나씩 둔다.

규칙이 늘면 여기 빠진 규칙이 실패한다 (`test_every_rule_has_a_case`).
"""

from __future__ import annotations

import re

import pytest

from helpers import ACCOUNT, BUCKET_ARN, OBJECT_ARN, ROLE_ARN, allow, doc, findings, policy, raw_rules, rules
from iam_guard import actions as actions_mod
from iam_guard.audit import audit_policy
from iam_guard.policy import load_text
from iam_guard.rule_defs import RULES

CASES: dict = {}


def case(rule: str):
    def deco(fn):
        CASES[rule] = fn
        return fn
    return deco


def _sized_text(limit: int, target: int) -> str:
    resources = []
    index = 0
    while True:
        resources.append(f"arn:aws:s3:::bucket-{index:04d}/obj/*")
        text = policy({"Effect": "Allow", "Action": "s3:GetObject", "Resource": list(resources)})
        size = len(re.sub(r"\s", "", text))
        if size >= target:
            assert size <= limit if target < limit else size > limit
            return text
        index += 1


# ------------------------------------------------------------------ doc


@case("doc-empty")
def _():
    return [f.rule for f in audit_policy(load_text("", name="x")).findings]


@case("doc-json-invalid")
def _():
    return [f.rule for f in audit_policy(load_text('{"Version": ', name="x")).findings]


@case("doc-trailing-content")
def _():
    return raw_rules("{} {}")


@case("doc-root-not-object")
def _():
    return raw_rules("[]")


@case("doc-duplicate-key")
def _():
    return raw_rules('{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:GetObject",'
                     '"Action":"s3:GetObject","Resource":"arn:aws:s3:::b/*"}]}')


@case("doc-bom")
def _():
    return raw_rules("\ufeff" + policy(allow()))


@case("doc-version-missing")
def _():
    return rules([allow()], version=None)


@case("doc-version-invalid")
def _():
    return rules([allow()], version="2010-01-01")


@case("doc-version-legacy")
def _():
    return rules([allow()], version="2008-10-17")


@case("doc-statement-missing")
def _():
    return raw_rules('{"Version":"2012-10-17"}')


@case("doc-statement-empty")
def _():
    return raw_rules('{"Version":"2012-10-17","Statement":[]}')


@case("doc-statement-not-array")
def _():
    return raw_rules('{"Version":"2012-10-17","Statement":{"Effect":"Allow","Action":"s3:GetObject",'
                     '"Resource":"arn:aws:s3:::b/*"}}')


@case("doc-unknown-top-key")
def _():
    return rules([allow()], Foo="bar")


@case("doc-id-invalid")
def _():
    return rules([allow()], Id="bad id!")


@case("doc-size-over-limit")
def _():
    return raw_rules(_sized_text(6144, 6500))


@case("doc-size-near-limit")
def _():
    return raw_rules(_sized_text(6144, 5830))


@case("doc-mixed-principal")
def _():
    return rules([allow(), {"Effect": "Allow", "Principal": "*", "Action": "sts:AssumeRole"}])


@case("doc-deny-only")
def _():
    return rules([{"Effect": "Deny", "Action": "s3:GetObject", "Resource": OBJECT_ARN}])


@case("doc-action-db-missing")
def _():
    import os

    old = os.environ.get("IAM_GUARD_ACTION_DB")
    os.environ["IAM_GUARD_ACTION_DB"] = "/nonexistent/actions.tsv.gz"
    actions_mod.reset_cache()
    try:
        return rules([allow()])
    finally:
        if old is None:
            os.environ.pop("IAM_GUARD_ACTION_DB", None)
        else:
            os.environ["IAM_GUARD_ACTION_DB"] = old
        actions_mod.reset_cache()


# ------------------------------------------------------------------ stmt


@case("stmt-not-object")
def _():
    return raw_rules('{"Version":"2012-10-17","Statement":["x"]}')


@case("stmt-empty")
def _():
    return rules([{}])


@case("stmt-effect-missing")
def _():
    return rules([{"Action": "s3:GetObject", "Resource": OBJECT_ARN}])


@case("stmt-effect-invalid")
def _():
    return rules([{"Effect": "Permit", "Action": "s3:GetObject", "Resource": OBJECT_ARN}])


@case("stmt-effect-case")
def _():
    return rules([{"Effect": "allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN}])


@case("stmt-no-action")
def _():
    return rules([{"Effect": "Allow", "Resource": OBJECT_ARN}])


@case("stmt-action-and-notaction")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject", "NotAction": "s3:PutObject",
                   "Resource": OBJECT_ARN}])


@case("stmt-action-type-invalid")
def _():
    return rules([{"Effect": "Allow", "Action": 5, "Resource": OBJECT_ARN}])


@case("stmt-action-empty")
def _():
    return rules([{"Effect": "Allow", "Action": [], "Resource": OBJECT_ARN}])


@case("stmt-action-item-type")
def _():
    return rules([{"Effect": "Allow", "Action": ["s3:GetObject", 5], "Resource": OBJECT_ARN}])


@case("stmt-resource-and-notresource")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN,
                   "NotResource": BUCKET_ARN}])


@case("stmt-resource-type-invalid")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject", "Resource": 5}])


@case("stmt-resource-missing")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject"}], kind="identity")


@case("stmt-resource-empty")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject", "Resource": ""}])


@case("stmt-principal-and-notprincipal")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN,
                   "Principal": "*", "NotPrincipal": {"AWS": ROLE_ARN}}], kind="resource")


@case("stmt-principal-in-identity")
def _():
    return rules([{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                   "Resource": OBJECT_ARN}], kind="identity")


@case("stmt-principal-missing")
def _():
    return rules([allow()], kind="resource")


@case("stmt-principal-type-invalid")
def _():
    return rules([{"Effect": "Allow", "Principal": 5, "Action": "s3:GetObject",
                   "Resource": OBJECT_ARN}], kind="resource")


@case("stmt-sid-invalid-char")
def _():
    return rules([allow(Sid="bad sid!")])


@case("stmt-sid-duplicate")
def _():
    return rules([allow(Sid="Same"), allow(Sid="Same")])


@case("stmt-unknown-key")
def _():
    return rules([allow(Foo="bar")])


@case("stmt-resource-in-trust")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": ROLE_ARN},
                   "Action": "sts:AssumeRole", "Resource": "*"}], kind="trust")


# ------------------------------------------------------------------ act


@case("act-whitespace")
def _():
    return rules([allow(action=" s3:GetObject")])


@case("act-syntax-invalid")
def _():
    return rules([allow(action="s3GetObject")])


@case("act-invalid-char")
def _():
    return rules([allow(action="s3:Get$Object")])


@case("act-service-unknown")
def _():
    return rules([allow(action="s4:ListBuckets")])


@case("act-action-unknown")
def _():
    return rules([allow(action="s3:GetObjct")])


@case("act-action-case")
def _():
    return rules([allow(action="s3:getobject")])


@case("act-service-case")
def _():
    return rules([allow(action="S3:GetObject")])


@case("act-star")
def _():
    return rules([allow(action="*")])


@case("act-service-wildcard")
def _():
    return rules([allow(action="s3:*")])


@case("act-sensitive-service-wildcard")
def _():
    return rules([allow(action="iam:*", resource="*")])


@case("act-partial-wildcard")
def _():
    return rules([allow(action="s3:Get*")])


@case("act-wildcard-no-match")
def _():
    return rules([allow(action="s3:Zzz*")])


@case("act-duplicate")
def _():
    return rules([allow(action=["s3:GetObject", "s3:GetObject"])])


@case("act-s3-object-vs-bucket")
def _():
    return rules([allow(action="s3:GetObject", resource=BUCKET_ARN)])


@case("act-notaction-star")
def _():
    return rules([{"Effect": "Allow", "NotAction": "*", "Resource": "*"}])


# ------------------------------------------------------------------ res


@case("res-whitespace")
def _():
    return rules([allow(resource=f" {OBJECT_ARN} ")])


@case("res-star-allow")
def _():
    return rules([allow(resource="*")])


@case("res-syntax-invalid")
def _():
    return rules([allow(resource="example-app-bucket")])


@case("res-arn-partition-unknown")
def _():
    return rules([allow(resource="arn:awz:s3:::b/*")])


@case("res-arn-service-unknown")
def _():
    return rules([allow(resource="arn:aws:zzz:ap-northeast-2:123456789012:thing/x")])


@case("res-arn-service-wildcard")
def _():
    return rules([allow(resource="arn:aws:*:ap-northeast-2:123456789012:thing/x")])


@case("res-arn-account-invalid")
def _():
    return rules([allow(action="kms:Decrypt", resource="arn:aws:kms:ap-northeast-2:12345:key/abc")])


@case("res-arn-account-wildcard")
def _():
    return rules([allow(action="kms:Decrypt", resource="arn:aws:kms:ap-northeast-2:*:key/abc")])


@case("res-arn-region-invalid")
def _():
    return rules([allow(action="kms:Decrypt", resource="arn:aws:kms:nowhere:123456789012:key/abc")])


@case("res-arn-region-global-service")
def _():
    return rules([allow(action="iam:GetRole", resource=f"arn:aws:iam:us-east-1:{ACCOUNT}:role/x")])


@case("res-arn-region-missing")
def _():
    return rules([allow(action="kms:Decrypt", resource=f"arn:aws:kms::{ACCOUNT}:key/abc")])


@case("res-arn-account-missing")
def _():
    return rules([allow(action="kms:Decrypt", resource="arn:aws:kms:ap-northeast-2::key/abc")])


@case("res-arn-s3-shaped")
def _():
    return rules([allow(action="s3:GetObject",
                        resource="arn:aws:s3:ap-northeast-2:123456789012:bucket-name/*")])


@case("res-arn-resource-empty")
def _():
    return rules([allow(action="kms:Decrypt", resource=f"arn:aws:kms:ap-northeast-2:{ACCOUNT}:")])


@case("res-variable-malformed")
def _():
    return rules([allow(resource="arn:aws:s3:::b/${aws:username/*")])


@case("res-variable-unknown")
def _():
    return rules([allow(resource="arn:aws:s3:::b/${aws:usernam}/*")])


@case("res-variable-service")
def _():
    return rules([allow(resource="arn:aws:s3:::b/${sagemaker:DomainId}/*")])


@case("res-variable-legacy-version")
def _():
    return rules([allow(resource="arn:aws:s3:::b/${aws:username}/*")], version="2008-10-17")


@case("res-duplicate")
def _():
    return rules([allow(resource=[OBJECT_ARN, OBJECT_ARN])])


# ------------------------------------------------------------------ prin


@case("prin-star-unconditional")
def _():
    return rules([{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                   "Resource": OBJECT_ARN}])


@case("prin-star-conditional")
def _():
    return rules([{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                   "Resource": OBJECT_ARN,
                   "Condition": {"StringEquals": {"aws:PrincipalAccount": ACCOUNT}}}])


@case("prin-service-not-aws-domain")
def _():
    return rules([{"Effect": "Allow", "Principal": {"Service": "evil.example.com"},
                   "Action": "sts:AssumeRole"}], kind="trust")


@case("prin-service-star")
def _():
    return rules([{"Effect": "Allow", "Principal": {"Service": "*"},
                   "Action": "sts:AssumeRole"}], kind="trust")


@case("prin-aws-invalid")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": "not-an-arn"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-account-invalid")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": "12345"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-arn-invalid")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:group/devs"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-arn-wildcard")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:role/*"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-type-unknown")
def _():
    return rules([{"Effect": "Allow", "Principal": {"Foo": "bar"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-value-type-invalid")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": 5},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-empty")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": []},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-federated-invalid")
def _():
    return rules([{"Effect": "Allow", "Principal": {"Federated": "not a domain!!"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-canonical-id-format")
def _():
    return rules([{"Effect": "Allow", "Principal": {"CanonicalUser": "abc"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-notprincipal-allow")
def _():
    return rules([{"Effect": "Allow", "NotPrincipal": {"AWS": ROLE_ARN},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


@case("prin-root-account-note")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:root"},
                   "Action": "s3:GetObject", "Resource": OBJECT_ARN}], kind="resource")


# ------------------------------------------------------------------ trust


@case("trust-action-not-sts")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": ROLE_ARN},
                   "Action": "s3:GetObject"}], kind="trust")


@case("trust-action-star")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": ROLE_ARN}, "Action": "*"}], kind="trust")


@case("trust-service-confused-deputy")
def _():
    return rules([{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                   "Action": "sts:AssumeRole"}], kind="trust")


@case("trust-federated-no-condition")
def _():
    return rules([{"Effect": "Allow",
                   "Principal": {"Federated": f"arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"},
                   "Action": "sts:AssumeRoleWithWebIdentity"}], kind="trust")


@case("trust-federated-no-aud")
def _():
    return rules([{"Effect": "Allow",
                   "Principal": {"Federated": f"arn:aws:iam::{ACCOUNT}:oidc-provider/accounts.google.com"},
                   "Action": "sts:AssumeRoleWithWebIdentity",
                   "Condition": {"StringEquals": {"accounts.google.com:sub": "123"}}}], kind="trust")


@case("trust-oidc-no-sub")
def _():
    return rules([{"Effect": "Allow",
                   "Principal": {"Federated": f"arn:aws:iam::{ACCOUNT}:oidc-provider/accounts.google.com"},
                   "Action": "sts:AssumeRoleWithWebIdentity",
                   "Condition": {"StringEquals": {"accounts.google.com:aud": "sts.amazonaws.com"}}}],
                 kind="trust")


@case("trust-account-root-unconditional")
def _():
    return rules([{"Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:root"},
                   "Action": "sts:AssumeRole"}], kind="trust")


# ------------------------------------------------------------------ cond


@case("cond-not-object")
def _():
    return rules([allow(Condition="x")])


@case("cond-empty")
def _():
    return rules([allow(Condition={})])


@case("cond-operator-unknown")
def _():
    return rules([allow(Condition={"Nope": {"a:b": "c"}})])


@case("cond-operator-case")
def _():
    return rules([allow(Condition={"stringequals": {"aws:PrincipalAccount": ACCOUNT}})])


@case("cond-key-empty")
def _():
    return rules([allow(Condition={"StringEquals": {"": "x"}})])


@case("cond-key-no-prefix")
def _():
    return rules([allow(Condition={"StringEquals": {"prefix": "app/*"}})])


@case("cond-key-aws-unknown")
def _():
    return rules([allow(Condition={"Bool": {"aws:SecureTransprot": "true"}})])


@case("cond-value-type-invalid")
def _():
    return rules([allow(Condition={"StringEquals": {"a:b": {"nested": 1}}})])


@case("cond-value-empty-list")
def _():
    return rules([allow(Condition={"StringEquals": {"a:b": []}})])


@case("cond-value-empty-string")
def _():
    return rules([allow(Condition={"StringEquals": {"a:b": ""}})])


@case("cond-stringlike-any")
def _():
    return rules([allow(Condition={"StringLike": {"aws:PrincipalArn": "*"}})])


@case("cond-bool-invalid")
def _():
    return rules([allow(Condition={"Bool": {"aws:MultiFactorAuthPresent": "yes"}})])


@case("cond-null-invalid")
def _():
    return rules([allow(Condition={"Null": {"aws:TokenIssueTime": "maybe"}})])


@case("cond-date-invalid")
def _():
    return rules([allow(Condition={"DateGreaterThan": {"aws:CurrentTime": "not-a-date"}})])


@case("cond-ip-invalid")
def _():
    return rules([allow(Condition={"IpAddress": {"aws:SourceIp": "999.1.1.1/33"}})])


@case("cond-ip-any")
def _():
    return rules([allow(Condition={"IpAddress": {"aws:SourceIp": "0.0.0.0/0"}})])


@case("cond-sourceaccount-invalid")
def _():
    return rules([allow(Condition={"StringEquals": {"aws:SourceAccount": "1234"}})])


@case("cond-sourcearn-wildcard")
def _():
    return rules([allow(Condition={"ArnLike": {"aws:SourceArn": "*"}})])


@case("cond-mfa-false-allow")
def _():
    return rules([allow(Condition={"Bool": {"aws:MultiFactorAuthPresent": "false"}})])


@case("cond-foranyvalue-multi-key")
def _():
    return rules([allow(Condition={"ForAnyValue:StringEquals": {
        "aws:TagKeys": "a", "aws:PrincipalTag/x": "b"}})])


# ------------------------------------------------------------------ risk


@case("risk-admin-star")
def _():
    return rules([allow(action="*", resource="*")])


@case("risk-notaction-allow-star")
def _():
    return rules([{"Effect": "Allow", "NotAction": ["iam:DeleteUser"], "Resource": "*"}])


@case("risk-notaction-allow")
def _():
    return rules([{"Effect": "Allow", "NotAction": ["iam:DeleteUser"], "Resource": OBJECT_ARN}])


@case("risk-notresource-allow")
def _():
    return rules([{"Effect": "Allow", "Action": "s3:GetObject", "NotResource": OBJECT_ARN}])


@case("risk-passrole-unscoped")
def _():
    return rules([allow(action="iam:PassRole", resource="*")])


@case("risk-privesc-iam-write")
def _():
    return rules([allow(action="iam:AttachUserPolicy", resource="*")])


@case("risk-privesc-passrole-chain")
def _():
    return rules([
        allow(action="iam:PassRole", resource=ROLE_ARN),
        allow(action="lambda:CreateFunction",
              resource=f"arn:aws:lambda:ap-northeast-2:{ACCOUNT}:function:app"),
    ])


@case("risk-sts-assumerole-star")
def _():
    return rules([allow(action="sts:AssumeRole", resource="*")])


@case("risk-sensitive-read-star")
def _():
    return rules([allow(action="secretsmanager:GetSecretValue", resource="*")])


@case("risk-permission-management-wildcard")
def _():
    return rules([allow(action="iam:Attach*", resource="*")])


@case("risk-allow-deny-overlap")
def _():
    return rules([allow(), {"Effect": "Deny", "Action": "s3:GetObject", "Resource": OBJECT_ARN}])


# ------------------------------------------------------------------ 실행


@pytest.mark.parametrize("rule", sorted(CASES))
def test_rule_triggers(rule: str) -> None:
    fired = CASES[rule]()
    assert rule in fired, f"[{rule}] 가 걸리지 않았다 — 걸린 규칙: {sorted(set(fired))}"


def test_every_rule_has_a_case() -> None:
    missing = sorted(set(RULES) - set(CASES))
    assert not missing, f"배터리에 없는 규칙: {missing}"
    extra = sorted(set(CASES) - set(RULES))
    assert not extra, f"규칙 표에 없는 배터리 항목: {extra}"


def test_rule_count_matches_catalog() -> None:
    assert len(RULES) == 128
