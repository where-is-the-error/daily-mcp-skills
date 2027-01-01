"""ARN 읽기 — 파티션·서비스·리전·계정·리소스와 S3 액세스 포인트."""

from __future__ import annotations

from iam_guard.arn import analyze_arn, parse_arn, variables_in

SERVICES = {"s3", "kms", "iam", "lambda", "secretsmanager", "ec2", "ssm", "apigateway", "bedrock"}


def rules_of(text: str) -> list[str]:
    return [r for r, _d in analyze_arn(text, SERVICES)]


def test_parse_arn_basic():
    p = parse_arn("arn:aws:s3:::example-bucket/app/*")
    assert p.ok and p.partition == "aws" and p.service == "s3"
    assert p.region == "" and p.account == "" and p.resource == "example-bucket/app/*"
    assert not p.has_variable
    bad = parse_arn("arn:aws:s3")
    assert not bad.ok and "조각" in bad.reason
    assert parse_arn("not-an-arn").ok is False


def test_variables_are_masked():
    text = "arn:aws:s3:::bucket/${aws:username}/file"
    assert variables_in(text) == ["aws:username"]
    p = parse_arn(text)
    assert p.ok and p.has_variable
    assert rules_of(text) == []


def test_good_arns_have_no_finding():
    for text in (
        "arn:aws:s3:::bucket/*",
        "arn:aws:kms:ap-northeast-2:123456789012:key/1234",
        "arn:aws:lambda:ap-northeast-2:123456789012:function:app",
        "arn:aws:secretsmanager:ap-northeast-2:123456789012:secret:app-AbCdEf",
        "arn:aws:iam::123456789012:role/app",
        "arn:aws:kms:ap-northeast-2:123456789012:alias/aws/s3",
    ):
        assert analyze_arn(text, SERVICES) == [], text


def test_partition_and_service_rules():
    assert "res-arn-partition-unknown" in rules_of("arn:awz:s3:::bucket/*")
    assert "res-arn-partition-unknown" in rules_of("arn::s3:::bucket/*")
    assert "res-arn-partition-unknown" not in rules_of("arn:*:ssm:*:*:opsitem/*")
    assert rules_of("arn:*:ssm:*:*:opsitem/*") == ["res-arn-account-wildcard"]
    assert "res-arn-service-unknown" in rules_of("arn:aws:zzz:ap-northeast-2:123456789012:x/y")
    assert "res-arn-service-wildcard" in rules_of("arn:aws:*:ap-northeast-2:123456789012:x/y")


def test_non_arn_is_syntax_invalid():
    assert analyze_arn("example-bucket", SERVICES) == [
        ("res-syntax-invalid", "'example-bucket' — arn: 으로 시작하지 않는다")]


def test_region_rules():
    assert "res-arn-region-invalid" in rules_of("arn:aws:kms:nowhere:123456789012:key/abc")
    assert "res-arn-region-global-service" in rules_of("arn:aws:iam:us-east-1:123456789012:role/x")
    assert "res-arn-region-missing" in rules_of("arn:aws:kms::123456789012:key/abc")
    assert rules_of("arn:aws:kms:*:123456789012:key/abc") == []
    assert rules_of("arn:aws:kms:us-gov-west-1:123456789012:key/abc") == []


def test_account_rules():
    assert "res-arn-account-invalid" in rules_of("arn:aws:kms:ap-northeast-2:12345:key/abc")
    assert "res-arn-account-wildcard" in rules_of("arn:aws:kms:ap-northeast-2:*:key/abc")
    assert "res-arn-account-missing" in rules_of("arn:aws:kms:ap-northeast-2::key/abc")
    # 의사 계정 aws (AWS 관리형 정책의 role-template) 는 통과
    assert rules_of("arn:aws:iam::aws:role-template/x") == []
    # 공개 리소스 ARN — 계정이 비어도 정상
    assert rules_of("arn:aws:ssm:*::automation-definition/AWS-*:*") == []
    assert rules_of("arn:aws:apigateway:*::/apis") == []
    assert rules_of("arn:aws:bedrock:*::foundation-model/amazon.nova-*") == []


def test_s3_bucket_vs_access_point():
    assert "res-arn-s3-shaped" in rules_of("arn:aws:s3:ap-northeast-2:123456789012:bucket/*")
    assert "res-arn-s3-shaped" in rules_of("arn:aws:s3::123456789012:bucket/*")
    assert rules_of("arn:aws:s3:::bucket-name/*") == []
    # 액세스 포인트 ARN 은 리전·계정을 쓴다
    assert rules_of("arn:aws:s3:ap-northeast-2:123456789012:accesspoint/my-ap") == []
    assert "res-arn-account-wildcard" in rules_of("arn:aws:s3:*:*:accesspoint/*")


def test_empty_resource_part():
    assert "res-arn-resource-empty" in rules_of("arn:aws:kms:ap-northeast-2:123456789012:")
    assert "res-arn-resource-empty" in rules_of("arn:aws:s3:::")
