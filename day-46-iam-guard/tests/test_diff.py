"""두 정책 문서의 차이."""

from __future__ import annotations

from helpers import OBJECT_ARN, allow, policy
from iam_guard.diff import describe_statement, diff_documents, diff_lines, statement_view
from iam_guard.policy import load_text


def test_identical_documents_have_no_diff():
    a = load_text(policy(allow()), name="a.json")
    b = load_text(policy(allow()), name="b.json")
    result = diff_documents(a, b)
    assert result.added == [] and result.removed == [] and result.unchanged == 1


def test_action_order_and_whitespace_are_not_changes():
    a = load_text(policy(allow(action=["s3:GetObject", "s3:PutObject"])), name="a.json")
    b = load_text(policy(allow(action=[" s3:PutObject ", "s3:GetObject"])), name="b.json")
    result = diff_documents(a, b)
    assert result.added == [] and result.removed == [] and result.unchanged == 1


def test_added_and_removed_statements():
    a = load_text(policy(allow(), allow(action="s3:ListBucket")), name="a.json")
    b = load_text(policy(allow(), allow(action="s3:PutObject", resource=OBJECT_ARN)), name="b.json")
    result = diff_documents(a, b)
    assert len(result.added) == 1 and len(result.removed) == 1 and result.unchanged == 1
    assert result.statements_base == 2 and result.statements_current == 2
    text = "\n".join(diff_lines(result))
    assert "추가 1문장" in text and "삭제 1문장" in text
    assert "+ " in text and "- " in text


def test_version_and_size_difference():
    a = load_text(policy(allow(), version="2008-10-17"), name="a.json")
    b = load_text(policy(allow(), allow(action="s3:PutObject", resource="arn:aws:s3:::b/x")), name="b.json")
    result = diff_documents(a, b)
    assert result.version_base == "2008-10-17" and result.version_current == "2012-10-17"
    assert result.size_current > result.size_base
    assert diff_lines(result)[1].startswith("Version 2008-10-17 → 2012-10-17")


def test_describe_statement_and_view():
    view = statement_view({"Effect": "Allow", "Action": "s3:GetObject",
                           "Resource": OBJECT_ARN, "Condition": {"Bool": {"aws:SecureTransport": "false"}}})
    text = describe_statement(view)
    assert "Allow" in text and "s3:GetObject" in text and "Condition" in text
    assert describe_statement({"raw": ["x"]}) == '["x"]'
