"""자동 수정 — 뜻이 보존되는 것만 새 파일에 쓰고 다시 잰다."""

from __future__ import annotations

import json

import pytest

from helpers import ACCOUNT, BUCKET_ARN, OBJECT_ARN, ROLE_ARN, allow, policy
from iam_guard.audit import audit_policy
from iam_guard.fix import meaning_fingerprint, plan_fixes, write_fixed
from iam_guard.policy import load_text


def _doc(*statements, **kw):
    return load_text(policy(*statements, **kw), name="fixme.json")


def test_plan_normalizes_case_whitespace_and_duplicates():
    doc = _doc({"Effect": "allow",
                "Action": [" s3:GetObjct ", "s3:GetObject", "s3:getobject", " s3:GetObject"],
                "Resource": [" arn:aws:s3:::b/* ", "arn:aws:s3:::b/*"]},
               version="2008-10-17")
    plan = plan_fixes(doc)
    rules = [c.rule for c in plan.changes]
    assert "stmt-effect-case" in rules
    assert "act-whitespace" in rules and "act-action-case" in rules and "act-duplicate" in rules
    assert "res-whitespace" in rules and "res-duplicate" in rules
    assert plan.meaning_preserved and plan.new_text is not None
    data = json.loads(plan.new_text)
    stmt = data["Statement"][0]
    assert stmt["Effect"] == "Allow"
    assert stmt["Action"] == ["s3:GetObjct", "s3:GetObject"]
    assert stmt["Resource"] == ["arn:aws:s3:::b/*"]


def test_plan_fixes_operator_case_and_service_case():
    doc = _doc(allow(action="S3:GetObject",
                     Condition={"stringequals": {"aws:PrincipalAccount": ACCOUNT}}))
    plan = plan_fixes(doc)
    data = json.loads(plan.new_text)
    stmt = data["Statement"][0]
    assert stmt["Action"] == "s3:GetObject"
    assert "StringEquals" in stmt["Condition"]
    assert {c.rule for c in plan.changes} >= {"act-service-case", "cond-operator-case"}


def test_meaning_fingerprint_survives_fix():
    doc = _doc(allow(action=[" s3:getobject ", "s3:GetObject"], resource=[" arn:aws:s3:::b/* ", "arn:aws:s3:::b/*"]))
    plan = plan_fixes(doc)
    fixed = load_text(plan.new_text, name="fixed.json", kind=doc.kind_declared, context=doc.context_resolved)
    assert meaning_fingerprint(doc, __import__("iam_guard.actions", fromlist=["get_db"]).get_db()) == \
        meaning_fingerprint(fixed, __import__("iam_guard.actions", fromlist=["get_db"]).get_db())


def test_plan_returns_none_when_nothing_to_fix():
    doc = _doc(allow())
    plan = plan_fixes(doc)
    assert plan.changes == [] and plan.new_text is None and plan.meaning_preserved


def test_plan_refuses_broken_json():
    with pytest.raises(ValueError):
        plan_fixes(load_text('{"Version": ', name="broken.json"))
    with pytest.raises(ValueError):
        plan_fixes(load_text("[]", name="array.json"))


def test_write_fixed_writes_new_file_and_reaudits(tmp_path):
    doc = _doc({"Effect": "allow", "Action": ["s3:getobject", " s3:GetObject "],
                "Resource": [" arn:aws:s3:::b/* ", "arn:aws:s3:::b/*"]})
    before = audit_policy(doc)
    out = tmp_path / "fixed.json"
    res = write_fixed(doc, out)
    assert out.is_file() and json.loads(out.read_text(encoding="utf-8"))["Statement"][0]["Effect"] == "Allow"
    assert res.after.score >= before.score
    assert "act-duplicate" in res.comparison.resolved_rules
    assert res.comparison.new_rules == []
    # 원본 텍스트는 그대로
    assert '"allow"' in doc.text


def test_write_fixed_refuses_existing_target(tmp_path):
    doc = _doc({"Effect": "allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN})
    out = tmp_path / "exists.json"
    out.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_fixed(doc, out)
    assert out.read_text(encoding="utf-8") == "keep"


def test_write_fixed_with_no_changes_copies_normalized(tmp_path):
    doc = _doc(allow())
    out = tmp_path / "copy.json"
    res = write_fixed(doc, out)
    assert res.changes == []
    assert json.loads(out.read_text(encoding="utf-8"))["Statement"][0]["Action"] == "s3:GetObject"


def test_write_fixed_bom_removed(tmp_path):
    doc = load_text("\ufeff" + policy(allow()), name="bom.json")
    out = tmp_path / "nobom.json"
    res = write_fixed(doc, out)
    assert [c.rule for c in res.changes] == ["doc-bom"]
    assert not out.read_text(encoding="utf-8").startswith("\ufeff")


def test_fix_does_not_touch_unflagged_first_letter_case():
    doc = _doc(allow(action="glue:getPartition",
                     resource="arn:aws:glue:ap-northeast-2:123456789012:table/db/t"))
    plan = plan_fixes(doc)
    assert plan.changes == []


def test_fix_is_idempotent(tmp_path):
    doc = _doc({"Effect": "allow", "Action": [" s3:getobject ", "s3:GetObject"],
                "Resource": [" arn:aws:s3:::b/* ", "arn:aws:s3:::b/*"]})
    out = tmp_path / "once.json"
    res = write_fixed(doc, out)
    res2 = write_fixed(res.fixed_doc, tmp_path / "twice.json")
    assert res2.changes == []
    assert json.loads(out.read_text()) == json.loads((tmp_path / "twice.json").read_text())


def test_write_fixed_returns_trust_doc(tmp_path):
    doc = load_text(policy({"Effect": "Allow", "Principal": {"AWS": ROLE_ARN},
                            "Action": "sts:AssumeRole"}, version="2012-10-17"),
                    name="trust.json", kind="trust", context="trust")
    res = write_fixed(doc, tmp_path / "trust-fixed.json")
    assert res.after.kind == "trust" and res.after.verdict == "pass"
