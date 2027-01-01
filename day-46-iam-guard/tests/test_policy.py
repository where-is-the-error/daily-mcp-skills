"""정책 문서 모델 — 읽기·종류 추정·문장 나누기·크기."""

from __future__ import annotations

import json

import pytest

from helpers import ACCOUNT, BUCKET_ARN, OBJECT_ARN, ROLE_ARN, allow, policy
from iam_guard.policy import (
    CONTEXT_LIMITS,
    KIND_LABEL,
    load_file,
    load_text,
    resolve_context,
    resolve_kind,
)


def test_load_text_identity_detection():
    doc = load_text(policy(allow()))
    assert doc.parse_error is None
    assert doc.kind == "identity" and doc.kind_detected == "identity"
    assert doc.version == "2012-10-17"
    assert len(doc.statements) == 1
    st = doc.statements[0]
    assert st.effect == "Allow" and st.action_values() == ["s3:GetObject"]
    assert st.resource_values() == [OBJECT_ARN]
    assert st.principal_key is None
    assert doc.statement_is_array is True


def test_trust_detection_and_resource_detection():
    trust = load_text(policy({"Effect": "Allow", "Principal": {"AWS": ROLE_ARN},
                              "Action": "sts:AssumeRole"}))
    assert trust.kind == "trust"
    res = load_text(policy({"Effect": "Allow", "Principal": {"AWS": ROLE_ARN},
                            "Action": "s3:GetObject", "Resource": OBJECT_ARN}))
    assert res.kind == "resource"
    scp = load_text(policy({"Effect": "Allow", "Action": "s3:GetObject"}))
    assert scp.kind == "scp"
    mixed = load_text(policy(allow(), {"Effect": "Allow", "Principal": "*", "Action": "sts:AssumeRole"}))
    assert mixed.kind_detected == "mixed"
    assert load_text("", name="empty.json").parse_error is not None


def test_single_object_statement():
    text = json.dumps({"Version": "2012-10-17",
                       "Statement": {"Effect": "Allow", "Action": "s3:GetObject", "Resource": OBJECT_ARN}})
    doc = load_text(text)
    assert len(doc.statements) == 1 and doc.statement_is_array is False


def test_explicit_kind_and_context():
    doc = load_text(policy(allow()), kind="identity", context="user-inline")
    assert doc.context_resolved == "user-inline" and doc.limit == 2048
    assert load_text(policy(allow()), kind="trust").kind == "trust"
    with pytest.raises(ValueError):
        load_text("{}", kind="nope")
    with pytest.raises(ValueError):
        load_text("{}", context="nope")


def test_resolve_aliases():
    assert resolve_context("managed-policy") == "managed"
    assert resolve_context("trust-policy") == "trust"
    assert resolve_context("s3") == "bucket"
    assert resolve_kind("AUTO") == "auto"
    assert set(CONTEXT_LIMITS) >= {"managed", "user-inline", "role-inline", "trust", "bucket", "scp"}
    assert KIND_LABEL["trust"] == "신뢰 정책"


def test_size_chars_ignores_whitespace_and_bom():
    doc = load_text("\ufeff" + policy(allow()))
    assert doc.had_bom is True
    assert doc.size_chars == len("".join(policy(allow()).split()))


def test_principal_shapes():
    doc = load_text(policy({"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                            "Resource": OBJECT_ARN}))
    st = doc.statements[0]
    assert st.principals == [("*", "*", st.principal_node.line)]
    doc2 = load_text(policy({"Effect": "Allow", "Principal": {"AWS": ["a", "b"], "Service": "lambda.amazonaws.com"},
                             "Action": "sts:AssumeRole"}))
    entries = doc2.statements[0].principals
    assert ("AWS", "a", 1) in entries and ("Service", "lambda.amazonaws.com", 1) in entries
    doc3 = load_text(policy({"Effect": "Allow", "Principal": {"Foo": "bar"}, "Action": "sts:AssumeRole"}))
    assert doc3.statements[0].principals[0][0] == "unknown:Foo"


def test_type_errors_are_recorded_not_raised():
    doc = load_text(policy({"Effect": "Allow", "Action": 5, "Resource": 7,
                            "Principal": 9}, kind="resource"))
    st = doc.statements[0]
    assert st.action_type_error == "type"
    assert st.resource_type_error == "type"
    assert st.principal_type_error == "type"
    doc2 = load_text(policy({"Effect": "Allow", "Action": ["s3:GetObject", 5], "Resource": OBJECT_ARN}))
    assert doc2.statements[0].action_type_error == "item"


def test_load_file_and_errors(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(policy(allow()), encoding="utf-8")
    doc = load_file(path)
    assert doc.name == "p.json" and doc.kind == "identity"
    with pytest.raises(FileNotFoundError):
        load_file(tmp_path / "missing.json")
    with pytest.raises(ValueError):
        load_file(tmp_path)


def test_statements_with_condition_node():
    doc = load_text(policy(allow(Condition={"StringEquals": {"aws:PrincipalAccount": ACCOUNT}})))
    st = doc.statements[0]
    assert st.condition_node is not None and st.condition_node.kind == "object"
