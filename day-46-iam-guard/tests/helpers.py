"""테스트 도우미 — 작은 정책 문서를 만들어 규칙을 확인한다."""

from __future__ import annotations

import json
from pathlib import Path

from iam_guard.audit import audit_policy
from iam_guard.policy import load_text

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BEFORE_ID = str(EXAMPLES / "before" / "policy.json")
AFTER_ID = str(EXAMPLES / "after" / "policy.json")
BEFORE_TRUST = str(EXAMPLES / "before" / "trust-policy.json")
AFTER_TRUST = str(EXAMPLES / "after" / "trust-policy.json")

ACCOUNT = "123456789012"
ROLE_ARN = f"arn:aws:iam::{ACCOUNT}:role/app-runner"
BUCKET_ARN = "arn:aws:s3:::example-app-bucket"
OBJECT_ARN = "arn:aws:s3:::example-app-bucket/app/*"


def policy(*statements, version="2012-10-17", **extra) -> str:
    doc: dict = {}
    if version is not None:
        doc["Version"] = version
    doc["Statement"] = list(statements)
    doc.update(extra)
    return json.dumps(doc, ensure_ascii=False)


def s(**kw) -> dict:
    return kw


def allow(action="s3:GetObject", resource=OBJECT_ARN, **kw) -> dict:
    stmt = {"Effect": "Allow", "Action": action, "Resource": resource}
    stmt.update(kw)
    return stmt


def doc(statements, kind="auto", context="managed", version="2012-10-17",
        name="test.json", **extra):
    return load_text(policy(*statements, version=version, **extra), name=name, kind=kind,
                     context=context)


def findings(statements, **kw):
    return audit_policy(doc(statements, **kw)).findings


def rules(statements, **kw) -> list[str]:
    return [f.rule for f in findings(statements, **kw)]


def raw_rules(text: str, **kw) -> list[str]:
    return [f.rule for f in audit_policy(load_text(text, name="raw.json", **kw)).findings]
