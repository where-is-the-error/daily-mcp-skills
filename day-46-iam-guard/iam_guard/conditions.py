"""조건(Condition) 블록 읽기 — 연산자·키·값.

Condition 은 `{연산자: {조건 키: 값}}` 꼴이다. 연산자 이름과 접두/접미
(`ForAllValues:` · `ForAnyValue:` · `IfExists`)를 읽고, 값이 연산자와 맞는지 본다.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

BASE_OPERATORS = [
    "StringEquals", "StringNotEquals", "StringEqualsIgnoreCase", "StringNotEqualsIgnoreCase",
    "StringLike", "StringNotLike",
    "NumericEquals", "NumericNotEquals", "NumericLessThan", "NumericLessThanEquals",
    "NumericGreaterThan", "NumericGreaterThanEquals",
    "DateEquals", "DateNotEquals", "DateLessThan", "DateLessThanEquals",
    "DateGreaterThan", "DateGreaterThanEquals",
    "Bool", "BinaryEquals",
    "IpAddress", "NotIpAddress",
    "ArnEquals", "ArnLike", "ArnNotEquals", "ArnNotLike",
    "Null",
]
BASE_BY_LOWER = {op.lower(): op for op in BASE_OPERATORS}
SET_OPS = {"forallvalues": "ForAllValues", "foranyvalue": "ForAnyValue"}

STRING_LIKE_OPS = {"StringLike", "StringNotLike", "ArnLike", "ArnNotLike"}
DATE_OPS = {"DateEquals", "DateNotEquals", "DateLessThan", "DateLessThanEquals",
            "DateGreaterThan", "DateGreaterThanEquals"}
IP_OPS = {"IpAddress", "NotIpAddress"}
NUMERIC_OPS = {"NumericEquals", "NumericNotEquals", "NumericLessThan", "NumericLessThanEquals",
               "NumericGreaterThan", "NumericGreaterThanEquals"}

# aws: 전역 조건 키 (소문자 → 정본)
GLOBAL_KEYS = [
    "aws:SecureTransport", "aws:SourceIp", "aws:SourceVpc", "aws:SourceVpce",
    "aws:SourceArn", "aws:SourceAccount", "aws:SourceOrgID", "aws:SourceOrgPaths",
    "aws:PrincipalArn", "aws:PrincipalAccount", "aws:PrincipalOrgID", "aws:PrincipalOrgPaths",
    "aws:PrincipalType", "aws:PrincipalIsAWSService", "aws:PrincipalServiceName",
    "aws:PrincipalServiceNamesList", "aws:PrincipalTag", "aws:PrincipalTags",
    "aws:ResourceAccount", "aws:ResourceOrgID", "aws:ResourceOrgPaths", "aws:ResourceTag",
    "aws:RequestTag", "aws:TagKeys", "aws:MultiFactorAuthPresent", "aws:MultiFactorAuthAge",
    "aws:FederatedProvider", "aws:TokenIssueTime", "aws:userid", "aws:username",
    "aws:CurrentTime", "aws:EpochTime", "aws:RequestedRegion", "aws:UserAgent", "aws:Referer",
    "aws:CalledVia", "aws:CalledViaFirst", "aws:CalledViaLast", "aws:ViaAWSService",
    "aws:SourceIdentity", "aws:PrincipalIsAWSService", "aws:ResourceAccount",
    "aws:ChatbotSourceArn", "aws:RequestedRegion",
]
_GLOBAL_LOWER = {k.lower(): k for k in GLOBAL_KEYS}
GLOBAL_FAMILIES = ("aws:principaltag/", "aws:resourcetag/", "aws:requesttag/",
                   "aws:principalorgpaths", "aws:sourceorgpaths", "aws:resourceorgpaths")

# 정책 변수로 쓸 수 있는 키 (Resource 안 ${...})
POLICY_VARIABLE_KEYS = {
    "aws:username", "aws:userid", "aws:principalaccount", "aws:principalarn",
    "aws:principalorgid", "aws:principaltag", "aws:resourcetag", "aws:requesttag",
    "aws:tagkeys", "aws:principaltype", "aws:sourceidentity", "aws:requestedregion",
}
POLICY_VARIABLE_FAMILIES = ("aws:principaltag/", "aws:resourcetag/", "aws:requesttag/")

KEY_PRINTABLE_RE = re.compile(r"^[\x21-\x7e]+$")


@dataclass(frozen=True)
class OperatorInfo:
    raw: str
    valid: bool
    error: str
    canonical: str
    base: str
    set_op: str
    if_exists: bool
    case_ok: bool

    def is_allow_any_value(self) -> bool:
        return self.base in ("StringLike", "StringNotLike", "ArnLike", "ArnNotLike")


def parse_operator(raw: str) -> OperatorInfo:
    text = raw.strip()
    set_op = ""
    rest = text
    if ":" in text:
        prefix, maybe_rest = text.split(":", 1)
        canonical_set = SET_OPS.get(prefix.lower())
        if canonical_set is None:
            return OperatorInfo(raw, False, f"모르는 조건 연산자 접두사 {prefix!r}", "", "", "", False, False)
        set_op = canonical_set
        rest = maybe_rest
    if_exists = False
    base_text = rest
    if rest.lower().endswith("ifexists") and len(rest) > len("IfExists"):
        base_text = rest[: -len("IfExists")]
        if_exists = True
    base = BASE_BY_LOWER.get(base_text.lower())
    if base is None:
        return OperatorInfo(raw, False, f"모르는 조건 연산자 {raw!r}", "", "", set_op, if_exists, False)
    if if_exists and base == "Null":
        return OperatorInfo(raw, False, "Null 연산자에는 IfExists 를 붙일 수 없다", "", base, set_op, if_exists, False)
    canonical = f"{set_op + ':' if set_op else ''}{base}{'IfExists' if if_exists else ''}"
    case_ok = canonical == text
    return OperatorInfo(raw, True, "", canonical, base, set_op, if_exists, case_ok)


def check_key(key: str) -> list[tuple[str, str]]:
    """조건 키 하나 → (rule, detail) 목록."""
    out: list[tuple[str, str]] = []
    if key.strip() == "":
        return [("cond-key-empty", "조건 키가 빈 문자열이다")]
    if key != key.strip():
        out.append(("cond-key-no-prefix", f"조건 키 {key!r} 앞뒤에 공백이 있다"))
    if ":" not in key:
        out.append(("cond-key-no-prefix", f"조건 키 {key!r} 에 접두사가 없다 (service:key 꼴)"))
        return out
    lower = key.lower()
    if lower.startswith("aws:"):
        if lower in _GLOBAL_LOWER:
            return out
        for family in GLOBAL_FAMILIES:
            if lower.startswith(family) and len(lower) > len(family):
                return out
        out.append(("cond-key-aws-unknown", f"aws: 조건 키 {key!r} 를 모른다 — 오타면 조건이 아무것도 막지 않는다"))
    return out


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _bool_text(value: Any) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "false"):
            return low
    return None


def parse_date(value: Any) -> datetime | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            return datetime.fromisoformat(text[:-1] + "+00:00")
        dt = datetime.fromisoformat(text)
        return dt
    except ValueError:
        return None


def _ip_any(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        net = ipaddress.ip_network(value.strip(), strict=False)
    except ValueError:
        return False
    return net.prefixlen == 0


def _ip_valid(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        if "/" in value:
            ipaddress.ip_network(value.strip(), strict=False)
        else:
            ipaddress.ip_address(value.strip())
        return True
    except ValueError:
        return False


def check_value(op: OperatorInfo, key: str, value: Any, effect: str) -> list[tuple[str, str]]:
    """조건 값 하나(또는 배열) → (rule, detail) 목록."""
    out: list[tuple[str, str]] = []
    if isinstance(value, dict) or value is None:
        return [("cond-value-type-invalid", f"{key} 값이 문자열·숫자·불리언·배열이 아니다")]
    items = _as_list(value)
    if isinstance(value, list) and not value:
        out.append(("cond-value-empty-list", f"{key} 조건 값 배열이 비었다"))
        return out

    if op.base == "Bool":
        for item in items:
            if _bool_text(item) is None:
                out.append(("cond-bool-invalid", f"Bool {key} 값 {item!r} 이 true·false 가 아니다"))
            elif key.lower() == "aws:multifactorauthpresent" and _bool_text(item) == "false" \
                    and effect.lower() == "allow":
                out.append(("cond-mfa-false-allow", f"Allow 문장이 {key}=false 를 조건으로 건다"))
    elif op.base == "Null":
        for item in items:
            if _bool_text(item) is None:
                out.append(("cond-null-invalid", f"Null {key} 값 {item!r} 이 true·false 가 아니다"))
    elif op.base in DATE_OPS:
        for item in items:
            if parse_date(item) is None:
                out.append(("cond-date-invalid", f"Date 조건 {key} 값 {item!r} 을 날짜로 읽을 수 없다"))
    elif op.base in IP_OPS:
        for item in items:
            if not _ip_valid(item):
                out.append(("cond-ip-invalid", f"IpAddress 조건 {key} 값 {item!r} 이 IP·CIDR 이 아니다"))
            elif _ip_any(item) and op.base == "IpAddress" and effect.lower() == "allow":
                out.append(("cond-ip-any", f"IpAddress Allow 조건 {key} 에 {item!r} — 모든 IP"))
    elif op.base in NUMERIC_OPS:
        for item in items:
            if isinstance(item, bool) or not isinstance(item, (int, float, str)):
                out.append(("cond-value-type-invalid", f"Numeric 조건 {key} 값 {item!r}"))
                continue
            try:
                float(item)
            except (TypeError, ValueError):
                out.append(("cond-value-type-invalid", f"Numeric 조건 {key} 값 {item!r} 이 숫자가 아니다"))
    else:
        for item in items:
            if isinstance(item, (dict, list)) or item is None:
                out.append(("cond-value-type-invalid", f"{key} 조건 값 {item!r}"))
                break
            if isinstance(item, str) and item == "":
                out.append(("cond-value-empty-string", f"{key} 조건 값이 빈 문자열이다"))
                continue
            if op.base in STRING_LIKE_OPS and isinstance(item, str) and item.strip() == "*" \
                    and effect.lower() == "allow":
                out.append(("cond-stringlike-any", f"{op.canonical} {key} = \"*\" — 모든 값과 맞는다"))
            if key.lower() == "aws:sourceaccount" and isinstance(item, str) \
                    and not re.match(r"^[0-9]{12}$", item.strip()):
                out.append(("cond-sourceaccount-invalid", f"aws:SourceAccount 값 {item!r} 이 12자리 계정이 아니다"))
            if key.lower() == "aws:sourcearn" and isinstance(item, str):
                text = item.strip()
                if text == "*":
                    out.append(("cond-sourcearn-wildcard", "aws:SourceArn 값이 \"*\" 다 — 모든 출처"))
                elif text.startswith("arn:"):
                    parts = text.split(":", 5)
                    if len(parts) == 6 and (parts[4] == "*" or text.endswith(":*") or text.endswith(":/*")):
                        out.append(("cond-sourcearn-wildcard",
                                    f"aws:SourceArn 이 계정·리소스 전체 와일드카드 — {text}"))
    return out


def split_condition(condition_plain: dict) -> list[tuple[str, str, Any]]:
    """{연산자: {키: 값}} → [(연산자, 키, 값)] 목록."""
    rows: list[tuple[str, str, Any]] = []
    for op, block in condition_plain.items():
        if isinstance(block, dict):
            for key, value in block.items():
                rows.append((str(op), str(key), value))
    return rows
