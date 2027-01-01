"""ARN 읽기 — 리소스·주체 ARN 의 모양을 본다.

`arn:partition:service:region:account:resource` 여섯 조각. 정책 변수 `${...}` 는
자리 표시자로 바꿔 모양만 본다 (변수 자체의 문법은 policy.py 가 본다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PARTITIONS = {
    "aws", "aws-cn", "aws-us-gov", "aws-iso", "aws-iso-b", "aws-iso-e", "aws-iso-f", "aws-eusc",
}

# 리전이 없는 전역 서비스 — ARN 에 리전이 붙으면 틀렸다
NO_REGION_SERVICES = {
    "iam", "sts", "organizations", "route53", "route53domains", "cloudfront", "waf",
    "waf-regional", "globalaccelerator", "support", "importexport", "health", "budgets",
    "account", "billing", "aws-portal", "pricing", "savingsplans", "ce", "cur", "artifact",
    "sso", "sso-directory", "identitystore", "cloudfront-keyvaluestore", "cloudfront-realtime",
}

# 리전이 반드시 있어야 하는 서비스 (흔한 것만 — 모르는 서비스는 말하지 않는다)
REGION_REQUIRED_SERVICES = {
    "ec2", "lambda", "sqs", "sns", "dynamodb", "kms", "rds", "ecs", "eks", "ecr", "glue",
    "athena", "firehose", "kinesis", "logs", "states", "events", "batch", "codebuild",
    "codepipeline", "codedeploy", "cloudformation", "sagemaker", "bedrock", "elasticache",
    "redshift", "emr", "autoscaling", "elasticloadbalancing", "apigateway", "execute-api",
    "es", "opensearch", "ssm", "secretsmanager", "scheduler", "pipes", "xray", "synthetics",
    "config", "cloudtrail", "guardduty", "securityhub", "inspector", "inspector2", "macie2",
    "backup", "dms", "transfer", "appsync", "iot", "cognito-idp", "cognito-identity",
    "elasticbeanstalk", "emr-containers", "elasticfilesystem", "efs", "fsx", "directconnect",
    "servicediscovery", "ecs", "mq", "kafkaconnect", "msk", "memorydb", "docdb", "neptune",
    "timestream", "iotwireless", "iottwinmaker", "greengrass", "groundstation", "mediaconvert",
    "medialive", "mediapackage", "mediastore", "ivs", "chime", "connect", "workspaces",
    "appstream", "ds", "directoryservice", "eks", "emr-serverless", "braket", "qldb",
    "lakeformation", "datazone", "cleanrooms", "omics", "healthlake", "comprehend",
    "transcribe", "translate", "polly", "rekognition", "textract", "kendra", "lex", "amplify",
    "states", "events", "execute-api", "apprunner", "lightsail", "outposts", "wavelength",
    "ram", "resource-explorer-2", "servicecatalog", "servicequotas",
}

# 계정이 반드시 있어야 하는 서비스 — 확실한 것만 (s3·apigateway·ssm 자동화 정의·ec2 공개 스냅샷·
# bedrock 파운데이션 모델은 계정 없이 쓰는 ARN 이 실제로 있다)
ACCOUNT_REQUIRED_SERVICES = {
    "iam", "sts", "organizations", "kms", "secretsmanager", "dynamodb", "sqs", "sns", "rds",
}
# AWS 관리형 정책에 나오는 의사 계정 (arn:aws:iam::aws:role-template/…)
PSEUDO_ACCOUNTS = {"aws"}

S3_SUBRESOURCE_PREFIXES = (
    "accesspoint/", "accesspointobject/", "job/", "storage-lens/", "storage-lens-group/",
    "object-lambda-access-point/", "object-lambda-access-point-object/", "mrap/",
    "access-grants/", "access-grants-instance/", "access-grants-location/",
    "bucket-metadata-table/", "bucket-metadata-configuration/",
)

REGION_RE = re.compile(r"^[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+$")
ACCOUNT_RE = re.compile(r"^[0-9]{12}$")
VARIABLE_RE = re.compile(r"\$\{([^}]*)\}")


@dataclass(frozen=True)
class ParsedArn:
    text: str
    ok: bool
    reason: str
    partition: str
    service: str
    region: str
    account: str
    resource: str
    has_variable: bool

    def is_root(self) -> bool:
        return self.ok and self.resource == "root"

    def account_kind(self) -> str:
        if self.account == "":
            return "empty"
        if self.account == "*":
            return "wildcard"
        if ACCOUNT_RE.match(self.account):
            return "account"
        if self.account.lower() in PSEUDO_ACCOUNTS:
            return "pseudo"
        return "invalid"


def replace_variables(text: str, placeholder: str = "x") -> str:
    """`${...}` 를 같은 길이의 자리 표시자로 바꾼다 (모양 검사용)."""
    return VARIABLE_RE.sub(lambda m: placeholder, text)


def variables_in(text: str) -> list[str]:
    return VARIABLE_RE.findall(text)


def parse_arn(text: str) -> ParsedArn:
    raw = text.strip()
    has_var = bool(VARIABLE_RE.search(raw))
    probe = replace_variables(raw) if has_var else raw
    if not probe.startswith("arn:"):
        return ParsedArn(raw, False, "arn: 으로 시작하지 않는다", "", "", "", "", "", has_var)
    parts = probe.split(":", 5)
    if len(parts) < 6:
        return ParsedArn(raw, False, "ARN 조각이 6개보다 적다", "", "", "", "", "", has_var)
    _arn, partition, service, region, account, resource = parts
    return ParsedArn(raw, True, "", partition, service, region, account, resource, has_var)


def analyze_arn(text: str, known_services: set[str] | None = None) -> list[tuple[str, str]]:
    """리소스 ARN 하나에서 걸리는 (rule_id, detail) 목록. resource 규칙 id 만 돌려준다."""
    out: list[tuple[str, str]] = []
    parsed = parse_arn(text)
    if not parsed.ok:
        return [("res-syntax-invalid", f"{text!r} — {parsed.reason}")]
    if parsed.partition == "":
        out.append(("res-arn-partition-unknown", f"파티션이 비었다 — {text}"))
    elif parsed.partition not in PARTITIONS and parsed.partition != "*":
        out.append(("res-arn-partition-unknown", f"모르는 파티션 {parsed.partition!r} — {text}"))

    service = parsed.service
    if service == "":
        out.append(("res-arn-service-unknown", f"서비스가 비었다 — {text}"))
    elif any(c in service for c in "*?"):
        out.append(("res-arn-service-wildcard", f"서비스 자리에 와일드카드 {service!r} — {text}"))
    elif known_services is not None and service.lower() not in known_services:
        out.append(("res-arn-service-unknown", f"모르는 ARN 서비스 {service!r} — {text}"))

    if service == "s3":
        resource = parsed.resource
        subresource = resource.startswith(S3_SUBRESOURCE_PREFIXES)
        if not subresource:
            # 버킷 ARN 은 arn:aws:s3:::bucket — 리전·계정이 붙으면 다른 서비스의 ARN 모양이다
            if parsed.region or parsed.account:
                out.append(("res-arn-s3-shaped",
                            f"S3 ARN 에 리전 {parsed.region!r}·계정 {parsed.account!r} 이 붙었다 — {text}"))
            if resource == "":
                out.append(("res-arn-resource-empty", f"리소스 부분이 비었다 — {text}"))
            return out
        # 액세스 포인트·잡·스토리지 렌즈 ARN 은 리전·계정을 쓴다 — 일반 ARN 처럼 계속 본다

    region = parsed.region
    if region not in ("", "*") and not REGION_RE.match(region):
        out.append(("res-arn-region-invalid", f"리전 표기 {region!r} — {text}"))
    if region not in ("", "*") and service.lower() in NO_REGION_SERVICES:
        out.append(("res-arn-region-global-service",
                    f"{service} 는 전역 서비스인데 리전 {region!r} 이 붙었다 — {text}"))
    if region == "" and service.lower() in REGION_REQUIRED_SERVICES:
        out.append(("res-arn-region-missing", f"{service} ARN 인데 리전이 비었다 — {text}"))

    kind = parsed.account_kind()
    if kind == "wildcard":
        out.append(("res-arn-account-wildcard", f"계정 자리에 * — {text}"))
    elif kind == "invalid":
        out.append(("res-arn-account-invalid", f"계정 {parsed.account!r} 이 12자리 숫자가 아니다 — {text}"))
    elif kind == "empty" and service.lower() in ACCOUNT_REQUIRED_SERVICES:
        out.append(("res-arn-account-missing", f"{service} ARN 인데 계정이 비었다 — {text}"))

    if parsed.resource == "":
        out.append(("res-arn-resource-empty", f"리소스 부분이 비었다 — {text}"))
    return out
