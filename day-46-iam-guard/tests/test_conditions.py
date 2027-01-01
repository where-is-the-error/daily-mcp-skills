"""조건 블록 — 연산자·키·값."""

from __future__ import annotations

from iam_guard.conditions import check_key, check_value, parse_date, parse_operator, split_condition


def rules_of(op_raw, key, value, effect="Allow"):
    op = parse_operator(op_raw)
    if not op.valid:
        return ["cond-operator-unknown"]
    out = [r for r, _d in check_key(key)]
    out += [r for r, _d in check_value(op, key, value, effect)]
    return out


def test_operator_parsing_and_case():
    op = parse_operator("StringEquals")
    assert op.valid and op.canonical == "StringEquals" and op.case_ok
    lower = parse_operator("stringequals")
    assert lower.valid and lower.canonical == "StringEquals" and not lower.case_ok
    forall = parse_operator("ForAllValues:StringLike")
    assert forall.valid and forall.set_op == "ForAllValues" and forall.base == "StringLike"
    anyv = parse_operator("ForAnyValue:StringEqualsIfExists")
    assert anyv.valid and anyv.set_op == "ForAnyValue" and anyv.if_exists
    assert not parse_operator("Nope:X").valid
    assert not parse_operator("StringEquls").valid
    assert not parse_operator("NullIfExists").valid
    assert not parse_operator("StringEquals:Extra").valid


def test_unparseable_operator_rules():
    assert rules_of("Nope", "a:b", "c") == ["cond-operator-unknown"]
    assert rules_of("ForAllValues:Nope", "a:b", "c") == ["cond-operator-unknown"]


def test_keys():
    assert check_key("") == [("cond-key-empty", "조건 키가 빈 문자열이다")]
    assert [r for r, _ in check_key("SecureTransport")] == ["cond-key-no-prefix"]
    assert check_key("s3:prefix") == []
    assert check_key("aws:SecureTransport") == []
    assert check_key("aws:MultiFactorAuthPresent") == []
    assert check_key("aws:PrincipalTag/team") == []
    assert check_key("aws:ResourceTag/env") == []
    assert [r for r, _ in check_key("aws:SecureTransprot")] == ["cond-key-aws-unknown"]
    assert [r for r, _ in check_key(" aws:SourceIp ")] == ["cond-key-no-prefix"]


def test_bool_and_null_values():
    assert rules_of("Bool", "aws:MultiFactorAuthPresent", "true") == []
    assert rules_of("Bool", "aws:MultiFactorAuthPresent", True) == []
    assert "cond-bool-invalid" in rules_of("Bool", "aws:MultiFactorAuthPresent", "yes")
    assert "cond-mfa-false-allow" in rules_of("Bool", "aws:MultiFactorAuthPresent", "false")
    assert "cond-mfa-false-allow" not in rules_of("Bool", "aws:MultiFactorAuthPresent", "false", "Deny")
    assert rules_of("Null", "aws:TokenIssueTime", "true") == []
    assert "cond-null-invalid" in rules_of("Null", "aws:TokenIssueTime", "maybe")


def test_date_ip_numeric_values():
    assert rules_of("DateGreaterThan", "aws:CurrentTime", "2027-01-01T00:00:00Z") == []
    assert rules_of("DateEquals", "aws:CurrentTime", 1700000000) == []
    assert "cond-date-invalid" in rules_of("DateLessThan", "aws:CurrentTime", "soon")
    assert rules_of("IpAddress", "aws:SourceIp", "203.0.113.0/24") == []
    assert "cond-ip-invalid" in rules_of("IpAddress", "aws:SourceIp", "999.1.1.1/33")
    assert "cond-ip-any" in rules_of("IpAddress", "aws:SourceIp", "0.0.0.0/0")
    assert "cond-ip-any" not in rules_of("NotIpAddress", "aws:SourceIp", "0.0.0.0/0")
    assert rules_of("NumericLessThan", "s3:max-keys", "10") == []
    assert "cond-value-type-invalid" in rules_of("NumericLessThan", "s3:max-keys", "ten")


def test_string_like_and_source_keys():
    assert "cond-stringlike-any" in rules_of("StringLike", "aws:PrincipalArn", "*")
    assert "cond-stringlike-any" in rules_of("ArnLike", "aws:SourceArn", "*")
    assert "cond-stringlike-any" not in rules_of("StringLike", "aws:PrincipalArn", "arn:aws:iam::*:role/x")
    assert "cond-sourceaccount-invalid" in rules_of("StringEquals", "aws:SourceAccount", "1234")
    assert rules_of("StringEquals", "aws:SourceAccount", "123456789012") == []
    assert "cond-sourcearn-wildcard" in rules_of("ArnLike", "aws:SourceArn", "arn:aws:s3:::*")
    assert "cond-sourcearn-wildcard" in rules_of("ArnLike", "aws:SourceArn", "arn:aws:lambda:ap-northeast-2:123456789012:function:*")
    assert rules_of("ArnLike", "aws:SourceArn", "arn:aws:s3:::bucket/*") == []
    assert rules_of("ArnLike", "aws:SourceArn", "arn:aws:lambda:ap-northeast-2:123456789012:function:a") == []


def test_value_shape_rules():
    assert "cond-value-type-invalid" in rules_of("StringEquals", "a:b", {"x": 1})
    assert "cond-value-type-invalid" in rules_of("StringEquals", "a:b", None)
    assert "cond-value-empty-list" in rules_of("StringEquals", "a:b", [])
    assert "cond-value-empty-string" in rules_of("StringEquals", "a:b", "")
    assert rules_of("StringEquals", "a:b", ["x", "y"]) == []
    assert "cond-value-type-invalid" in rules_of("StringEquals", "a:b", [{"x": 1}])


def test_split_condition_rows():
    rows = split_condition({"StringEquals": {"a:b": "c", "d:e": ["f"]}, "Bool": "bad"})
    assert ("StringEquals", "a:b", "c") in rows
    assert len(rows) == 2  # Bool 아래가 객체가 아니면 펼치지 않는다


def test_parse_date_variants():
    assert parse_date("2027-01-01T00:00:00Z") is not None
    assert parse_date("2027-01-01T09:00:00+09:00") is not None
    assert parse_date(1700000000) is not None
    assert parse_date(True) is None
    assert parse_date("not a date") is None
    assert parse_date(None) is None
