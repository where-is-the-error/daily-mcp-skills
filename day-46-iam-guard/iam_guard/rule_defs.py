"""iam-guard 규칙 정의 — AWS IAM 정책 JSON 을 붙이기 전에 읽는 규칙들.

영역(area): doc · stmt · act · res · prin · trust · cond · risk
심각도:
  block(막음) — AWS 가 거부하거나, 이대로 붙이면 의도보다 넓게 열린다(공개·관리자·권한 상승)
  warn(주의)  — 최소권한·품질 위험
  note(참고)  — 스타일·정본 표기
  hold(확인)  — 오프라인으로 판정하지 못하는 것 (통과로 바꾸지 않는다)
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCK, WARN, NOTE, HOLD = "block", "warn", "note", "hold"
SEVERITY_LABEL = {BLOCK: "막음", WARN: "주의", NOTE: "참고", HOLD: "확인"}
SEVERITY_ORDER = (BLOCK, WARN, NOTE, HOLD)

AREA_ORDER = ["doc", "stmt", "act", "res", "prin", "trust", "cond", "risk"]
AREA_TITLE = {
    "doc": "문서",
    "stmt": "문장",
    "act": "액션",
    "res": "리소스",
    "prin": "주체",
    "trust": "신뢰 정책",
    "cond": "조건",
    "risk": "위험 조합",
}


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    fixable: bool = False


def _r(rule_id: str, area: str, severity: str, title: str, fixable: bool = False) -> Rule:
    return Rule(rule_id, area, severity, title, fixable)


_RULE_LIST = [
    # ------------------------------------------------------------------ doc
    _r("doc-empty", "doc", BLOCK, "파일이 비었다"),
    _r("doc-json-invalid", "doc", BLOCK, "JSON 문법이 깨졌다"),
    _r("doc-trailing-content", "doc", BLOCK, "JSON 값 뒤에 다른 내용이 붙었다"),
    _r("doc-root-not-object", "doc", BLOCK, "최상위가 JSON 객체가 아니다"),
    _r("doc-duplicate-key", "doc", WARN, "같은 키가 한 객체에 두 번 나온다 — 뒤 값이 이긴다"),
    _r("doc-bom", "doc", NOTE, "UTF-8 BOM 이 앞에 붙어 있다", True),
    _r("doc-version-missing", "doc", WARN, "Version 이 없다 — 2008-10-17 로 읽힌다"),
    _r("doc-version-invalid", "doc", BLOCK, "Version 이 2008-10-17·2012-10-17 이 아니다"),
    _r("doc-version-legacy", "doc", WARN, "Version 2008-10-17 — 정책 변수(${aws:username})를 쓰지 못한다"),
    _r("doc-statement-missing", "doc", BLOCK, "Statement 가 없다"),
    _r("doc-statement-empty", "doc", BLOCK, "Statement 가 빈 배열이다"),
    _r("doc-statement-not-array", "doc", NOTE, "Statement 가 배열이 아니라 문장 하나다 (AWS 는 둘 다 받는다)"),
    _r("doc-unknown-top-key", "doc", WARN, "모르는 최상위 키다 (Version·Id·Statement 외)"),
    _r("doc-id-invalid", "doc", WARN, "Id 에 허용 밖 문자가 있다"),
    _r("doc-size-over-limit", "doc", BLOCK, "정책 크기가 이 용도의 상한을 넘는다"),
    _r("doc-size-near-limit", "doc", WARN, "정책 크기가 상한의 90% 를 넘는다"),
    _r("doc-mixed-principal", "doc", BLOCK, "Principal 이 있는 문장과 없는 문장이 섞였다 — 한 정책에 둘을 섞을 수 없다"),
    _r("doc-deny-only", "doc", NOTE, "Allow 문장이 없고 Deny 만 있다"),
    _r("doc-action-db-missing", "doc", HOLD, "액션 목록을 읽지 못해 액션 이름을 확인하지 못했다"),
    # ------------------------------------------------------------------ stmt
    _r("stmt-not-object", "stmt", BLOCK, "Statement 항목이 JSON 객체가 아니다"),
    _r("stmt-empty", "stmt", BLOCK, "빈 문장 {} 이다"),
    _r("stmt-effect-missing", "stmt", BLOCK, "Effect 가 없다"),
    _r("stmt-effect-invalid", "stmt", BLOCK, "Effect 가 Allow·Deny 가 아니다"),
    _r("stmt-effect-case", "stmt", WARN, "Effect 표기가 소문자·혼합이다 (정본 Allow·Deny)", True),
    _r("stmt-no-action", "stmt", BLOCK, "Action 도 NotAction 도 없다"),
    _r("stmt-action-and-notaction", "stmt", BLOCK, "Action 과 NotAction 을 한 문장에 같이 썼다"),
    _r("stmt-action-type-invalid", "stmt", BLOCK, "Action·NotAction 이 문자열이나 배열이 아니다"),
    _r("stmt-action-empty", "stmt", BLOCK, "Action·NotAction 이 빈 문자열이거나 빈 배열이다"),
    _r("stmt-action-item-type", "stmt", BLOCK, "Action 배열 안에 문자열이 아닌 값이 있다"),
    _r("stmt-resource-and-notresource", "stmt", BLOCK, "Resource 와 NotResource 를 한 문장에 같이 썼다"),
    _r("stmt-resource-type-invalid", "stmt", BLOCK, "Resource·NotResource 가 문자열이나 배열이 아니다"),
    _r("stmt-resource-missing", "stmt", BLOCK, "신원 정책 문장에 Resource 도 NotResource 도 없다"),
    _r("stmt-resource-empty", "stmt", BLOCK, "Resource·NotResource 가 빈 문자열이거나 빈 배열이다"),
    _r("stmt-principal-and-notprincipal", "stmt", BLOCK, "Principal 과 NotPrincipal 을 한 문장에 같이 썼다"),
    _r("stmt-principal-in-identity", "stmt", BLOCK, "신원 정책에는 Principal 을 쓸 수 없다"),
    _r("stmt-principal-missing", "stmt", BLOCK, "리소스·신뢰 정책 문장에 Principal 도 NotPrincipal 도 없다"),
    _r("stmt-principal-type-invalid", "stmt", BLOCK, "Principal·NotPrincipal 이 문자열이나 객체가 아니다"),
    _r("stmt-sid-invalid-char", "stmt", WARN, "Sid 에 영문·숫자 밖의 문자가 있다"),
    _r("stmt-sid-duplicate", "stmt", WARN, "같은 Sid 가 두 번 나온다"),
    _r("stmt-unknown-key", "stmt", WARN, "문장에 모르는 키가 있다"),
    _r("stmt-resource-in-trust", "stmt", WARN, "신뢰 정책 문장에 Resource 가 있다 — 신뢰 정책은 Resource 를 쓰지 않는다"),
    # ------------------------------------------------------------------ act
    _r("act-whitespace", "act", WARN, "액션 문자열 앞뒤에 공백이 있다", True),
    _r("act-syntax-invalid", "act", BLOCK, "Action 이 service:Action 꼴이 아니다"),
    _r("act-invalid-char", "act", BLOCK, "Action 에 허용 밖 문자가 있다"),
    _r("act-service-unknown", "act", BLOCK, "모르는 서비스 접두사다"),
    _r("act-action-unknown", "act", BLOCK, "그 서비스에 없는 액션 이름이다"),
    _r("act-action-case", "act", NOTE, "액션 이름 대소문자가 정본과 다르다 (액션 이름은 대소문자를 가리지 않는다)", True),
    _r("act-service-case", "act", WARN, "서비스 접두사에 대문자가 있다 (정본 소문자)", True),
    _r("act-star", "act", WARN, "Action 이 \"*\" 다 — 전체 서비스의 전체 액션"),
    _r("act-service-wildcard", "act", WARN, "서비스 전체를 허용한다 (service:*)"),
    _r("act-sensitive-service-wildcard", "act", BLOCK, "권한·비밀 서비스 전체를 Resource \"*\" 에 조건 없이 허용한다"),
    _r("act-partial-wildcard", "act", WARN, "액션 이름 일부에 와일드카드가 있다 (service:Get*)"),
    _r("act-wildcard-no-match", "act", WARN, "와일드카드가 어떤 액션과도 맞지 않는다"),
    _r("act-duplicate", "act", NOTE, "같은 액션이 한 문장에 두 번 있다", True),
    _r("act-s3-object-vs-bucket", "act", WARN, "S3 객체 액션에 버킷 ARN, 또는 ListBucket 에 객체 ARN 을 줬다"),
    _r("act-notaction-star", "act", NOTE, "NotAction \"*\" 은 아무 액션도 맞지 않는다 — 이 문장은 아무것도 허용하지 않는다"),
    # ------------------------------------------------------------------ res
    _r("res-whitespace", "res", WARN, "리소스 문자열 앞뒤에 공백이 있다", True),
    _r("res-star-allow", "res", WARN, "Allow 문장의 Resource 가 \"*\" 다 — 모든 리소스"),
    _r("res-syntax-invalid", "res", BLOCK, "Resource 가 \"*\" 도 ARN 도 아니다"),
    _r("res-arn-partition-unknown", "res", BLOCK, "ARN 파티션을 모른다 (aws·aws-cn·aws-us-gov 등)"),
    _r("res-arn-service-unknown", "res", WARN, "ARN 서비스 이름을 모른다"),
    _r("res-arn-service-wildcard", "res", WARN, "ARN 서비스 자리에 와일드카드가 있다"),
    _r("res-arn-account-invalid", "res", BLOCK, "ARN 계정이 12자리 숫자·빈 값·* 가 아니다"),
    _r("res-arn-account-wildcard", "res", WARN, "ARN 계정 자리에 * 가 있다"),
    _r("res-arn-region-invalid", "res", WARN, "ARN 리전 표기가 리전 꼴이 아니다"),
    _r("res-arn-region-global-service", "res", WARN, "전역 서비스인데 ARN 에 리전이 붙었다"),
    _r("res-arn-region-missing", "res", WARN, "리전 서비스인데 ARN 리전이 비었다"),
    _r("res-arn-account-missing", "res", WARN, "계정이 필요한 서비스인데 ARN 계정이 비었다"),
    _r("res-arn-s3-shaped", "res", WARN, "S3 ARN 은 arn:aws:s3:::bucket 꼴이다 — 리전·계정이 붙었다"),
    _r("res-arn-resource-empty", "res", BLOCK, "ARN 리소스 부분이 비었다"),
    _r("res-variable-malformed", "res", WARN, "정책 변수 ${...} 표기가 깨졌다"),
    _r("res-variable-unknown", "res", WARN, "모르는 aws: 정책 변수다 (오타면 글자 그대로 읽힌다)"),
    _r("res-variable-service", "res", NOTE, "서비스 고유 정책 변수다 — 그 서비스 문서에서 확인해야 한다"),
    _r("res-variable-legacy-version", "res", WARN, "Version 2008-10-17 에서는 정책 변수가 글자 그대로 읽힌다"),
    _r("res-duplicate", "res", NOTE, "같은 리소스가 한 문장에 두 번 있다", True),
    # ------------------------------------------------------------------ prin
    _r("prin-star-unconditional", "prin", BLOCK, "Allow + Principal \"*\" 에 조건이 없다 — 누구나 쓸 수 있다"),
    _r("prin-star-conditional", "prin", WARN, "Allow + Principal \"*\" — 조건이 있지만 모두에게 열려 있다"),
    _r("prin-service-not-aws-domain", "prin", BLOCK, "Service 주체가 AWS 서비스 도메인(.amazonaws.com)이 아니다"),
    _r("prin-service-star", "prin", WARN, "Service 주체가 \"*\" 다"),
    _r("prin-aws-invalid", "prin", WARN, "AWS 주체가 12자리 계정·ARN·* 가 아니다"),
    _r("prin-account-invalid", "prin", BLOCK, "AWS 주체 계정이 12자리 숫자가 아니다"),
    _r("prin-arn-invalid", "prin", BLOCK, "AWS 주체 ARN 이 깨졌다"),
    _r("prin-arn-wildcard", "prin", BLOCK, "주체 ARN 에 와일드카드는 허용되지 않는다"),
    _r("prin-type-unknown", "prin", BLOCK, "Principal 종류가 AWS·Service·Federated·CanonicalUser 가 아니다"),
    _r("prin-value-type-invalid", "prin", BLOCK, "Principal 값이 문자열이나 배열이 아니다"),
    _r("prin-empty", "prin", BLOCK, "Principal 값이 빈 문자열이거나 빈 배열이다"),
    _r("prin-federated-invalid", "prin", WARN, "Federated 주체가 ARN·도메인이 아니다"),
    _r("prin-canonical-id-format", "prin", WARN, "CanonicalUser 는 64자리 16진수다"),
    _r("prin-notprincipal-allow", "prin", WARN, "NotPrincipal + Allow — 누구를 빼려는지가 아니라 누가 들어오는지 본다"),
    _r("prin-root-account-note", "prin", NOTE, "특정 계정 root 에게 열었다 — 그 계정 전체가 쓸 수 있다"),
    # ------------------------------------------------------------------ trust
    _r("trust-action-not-sts", "trust", WARN, "신뢰 정책에 sts:AssumeRole 계열이 아닌 액션이 있다"),
    _r("trust-action-star", "trust", WARN, "신뢰 정책의 Action 이 \"*\" 또는 sts:* 다"),
    _r("trust-service-confused-deputy", "trust", WARN, "서비스 주체 + AssumeRole 에 aws:SourceAccount·aws:SourceArn 조건이 없다 (혼동된 대리인)"),
    _r("trust-federated-no-condition", "trust", BLOCK, "Federated 주체로 AssumeRole 하는데 조건이 없다 — 그 IdP 의 누구나 들어온다"),
    _r("trust-federated-no-aud", "trust", WARN, "Federated 주체 조건에 :aud (대상) 가 없다"),
    _r("trust-oidc-no-sub", "trust", NOTE, "Federated 주체 조건에 :sub (주체) 가 없다 — 테넌트 전체가 들어온다"),
    _r("trust-account-root-unconditional", "trust", NOTE, "계정 root 위임에 조건이 없다 — 계정 전체에 열린다"),
    # ------------------------------------------------------------------ cond
    _r("cond-not-object", "cond", BLOCK, "Condition 이 JSON 객체가 아니다"),
    _r("cond-empty", "cond", WARN, "Condition 이 빈 객체다"),
    _r("cond-operator-unknown", "cond", BLOCK, "모르는 조건 연산자다"),
    _r("cond-operator-case", "cond", NOTE, "조건 연산자 대소문자가 정본과 다르다", True),
    _r("cond-key-empty", "cond", BLOCK, "조건 키가 빈 문자열이다"),
    _r("cond-key-no-prefix", "cond", WARN, "조건 키에 접두사(service:key)가 없다"),
    _r("cond-key-aws-unknown", "cond", WARN, "모르는 aws: 전역 조건 키다 (오타면 조건이 아무것도 막지 않는다)"),
    _r("cond-value-type-invalid", "cond", BLOCK, "조건 값이 문자열·숫자·불리언·배열이 아니다"),
    _r("cond-value-empty-list", "cond", WARN, "조건 값 배열이 비었다"),
    _r("cond-value-empty-string", "cond", WARN, "조건 값이 빈 문자열이다"),
    _r("cond-stringlike-any", "cond", WARN, "StringLike·ArnLike 값이 \"*\" 뿐이다 — 모든 값과 맞는다"),
    _r("cond-bool-invalid", "cond", BLOCK, "Bool 조건 값이 true·false 가 아니다"),
    _r("cond-null-invalid", "cond", BLOCK, "Null 조건 값이 true·false 가 아니다"),
    _r("cond-date-invalid", "cond", WARN, "Date 조건 값을 날짜로 읽을 수 없다"),
    _r("cond-ip-invalid", "cond", WARN, "IpAddress 조건 값이 IP·CIDR 이 아니다"),
    _r("cond-ip-any", "cond", WARN, "IpAddress Allow 조건에 0.0.0.0/0·::/0 이 있다"),
    _r("cond-sourceaccount-invalid", "cond", WARN, "aws:SourceAccount 값이 12자리 계정이 아니다"),
    _r("cond-sourcearn-wildcard", "cond", WARN, "aws:SourceArn 값이 \"*\" 거나 계정·리소스가 없는 와일드카드다"),
    _r("cond-mfa-false-allow", "cond", WARN, "Allow 문장이 aws:MultiFactorAuthPresent=false 를 조건으로 건다 — MFA 없이 허용"),
    _r("cond-foranyvalue-multi-key", "cond", NOTE, "ForAnyValue·ForAllValues 를 한 키에만 쓰는 게 보통이다 — 여러 키를 묶었다"),
    # ------------------------------------------------------------------ risk
    _r("risk-admin-star", "risk", BLOCK, "Allow Action \"*\" + Resource \"*\" — 관리자와 같다"),
    _r("risk-notaction-allow-star", "risk", BLOCK, "Allow NotAction + Resource \"*\" — 몇 개만 빼고 전부 허용한다"),
    _r("risk-notaction-allow", "risk", WARN, "Allow NotAction — 빼려던 것이 아니라 나머지 전부를 준다"),
    _r("risk-notresource-allow", "risk", WARN, "Allow NotResource — 그 리소스 밖 전부를 준다"),
    _r("risk-passrole-unscoped", "risk", WARN, "iam:PassRole 을 Resource \"*\" 에 조건 없이 허용한다 — 아무 역할이나 넘길 수 있다"),
    _r("risk-privesc-iam-write", "risk", WARN, "IAM 을 스스로 고쳐 권한을 올릴 수 있는 액션을 Resource \"*\" 에 허용한다"),
    _r("risk-privesc-passrole-chain", "risk", WARN, "PassRole + 컴퓨트 생성 — 역할을 붙여 코드를 실행할 수 있다"),
    _r("risk-sts-assumerole-star", "risk", WARN, "sts:AssumeRole 을 Resource \"*\" 에 허용한다 — 아무 역할이나 맡을 수 있다"),
    _r("risk-sensitive-read-star", "risk", WARN, "비밀·데이터 읽기 액션을 Resource \"*\" 에 허용한다"),
    _r("risk-permission-management-wildcard", "risk", WARN, "와일드카드가 권한 관리(Permissions management) 액션을 포함하고 Resource 가 \"*\" 다"),
    _r("risk-allow-deny-overlap", "risk", NOTE, "Allow 로 준 액션을 조건 없이 Deny 한다 — Deny 가 이긴다"),
]

RULES: dict[str, Rule] = {r.id: r for r in _RULE_LIST}
RULE_COUNT = len(RULES)

assert RULE_COUNT == len({r.id for r in _RULE_LIST}), "중복 규칙 id"


def counts_by_severity() -> dict[str, int]:
    out = {s: 0 for s in SEVERITY_ORDER}
    for r in RULES.values():
        out[r.severity] += 1
    return out


def counts_by_area() -> dict[str, int]:
    out = {a: 0 for a in AREA_ORDER}
    for r in RULES.values():
        out[r.area] += 1
    return out


def fixable_rules() -> list[str]:
    return [r.id for r in RULES.values() if r.fixable]
