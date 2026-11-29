"""응답 드리프트 — 실제 응답 한 건을 스펙의 스키마에 맞대어 어긋난 자리를 짚는다.

검사는 스펙의 선언과 응답의 값 사이에서만 한다. 응답이 '옳은지'는 판정하지 않는다
(서버가 스펙보다 맞을 수 있다 — 그때는 스펙을 고쳐야 한다).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .types import Finding, Shield

try:  # jsonschema 는 필수 의존성
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import best_match
except Exception:  # pragma: no cover
    Draft202012Validator = None  # type: ignore
    best_match = None  # type: ignore

DRIFT_RULES = {
    "response-missing-required": ("block", "필수 필드가 응답에 없다"),
    "response-type-mismatch": ("block", "응답 값의 타입이 스펙과 다르다"),
    "response-enum-violation": ("warn", "enum 밖의 값이 왔다"),
    "response-null-not-nullable": ("warn", "nullable 이 아닌 자리에 null 이 왔다"),
    "response-undeclared-field": ("info", "스펙에 없는 필드가 왔다"),
}

_SKIP_KEYS = {"example", "examples", "xml", "externalDocs", "deprecated", "discriminator",
              "readOnly", "writeOnly", "nullable", "$schema", "title", "summary"}


@dataclass
class DriftResult:
    findings: tuple[Finding, ...] = ()
    nodes: int = 0
    matched: int = 0
    status: str = ""
    operation: str = ""

    @property
    def clean(self) -> bool:
        return not self.findings


def to_jsonschema(schema: Any, depth: int = 0) -> Any:
    """OpenAPI 3.0 의 nullable·exclusiveMinimum(boolean) 을 JSON Schema 로 옮긴다."""
    if depth > 12 or not isinstance(schema, dict):
        return schema
    out: dict = {}
    for key, value in schema.items():
        if key in _SKIP_KEYS:
            continue
        if key == "exclusiveMinimum" and isinstance(value, bool):
            if value and "minimum" in schema:
                out["exclusiveMinimum"] = schema["minimum"]
                out.pop("minimum", None)
            continue
        if key == "exclusiveMaximum" and isinstance(value, bool):
            if value and "maximum" in schema:
                out["exclusiveMaximum"] = schema["maximum"]
                out.pop("maximum", None)
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: to_jsonschema(sub, depth + 1) for name, sub in value.items()}
        elif key in {"items", "additionalProperties", "not"} and isinstance(value, dict):
            out[key] = to_jsonschema(value, depth + 1)
        elif key in {"oneOf", "anyOf", "allOf"} and isinstance(value, list):
            out[key] = [to_jsonschema(sub, depth + 1) for sub in value]
        else:
            out[key] = value
    if schema.get("nullable") is True:
        kind = out.get("type")
        if isinstance(kind, str):
            out["type"] = [kind, "null"]
        elif isinstance(kind, list) and "null" not in kind:
            out["type"] = kind + ["null"]
        elif kind is None and "oneOf" not in out and "anyOf" not in out:
            out["type"] = ["object", "array", "string", "number", "boolean", "null"]
    return out


def _short(value: Any, limit: int = 60) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False)
    except Exception:
        text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _classify(error) -> tuple[str, str]:
    message = error.message
    path = "/" + "/".join(str(p) for p in error.absolute_path) if error.absolute_path else "(root)"
    validator = error.validator
    if validator == "required":
        return "response-missing-required", f"{path} — {message}"
    if validator == "enum":
        if error.instance is None:
            return "response-null-not-nullable", f"{path} — null 인데 스펙은 {_short(error.validator_value)} 중 하나다"
        return "response-enum-violation", f"{path} — {message}"
    if validator == "type":
        if error.instance is None:
            return "response-null-not-nullable", f"{path} — null 인데 스펙은 {error.validator_value} 다"
        return "response-type-mismatch", f"{path} — 값 {_short(error.instance)} 가 {error.validator_value} 가 아니다"
    if validator == "additionalProperties":
        import re as _re

        names = _re.findall(r"'([^']+)'", message)
        where = path.rstrip("/") + "/" + names[-1] if names else path
        return "response-undeclared-field", f"{where} — 스펙에 없는 필드다 ({message})"
    if validator in {"oneOf", "anyOf"}:
        return "response-type-mismatch", f"{path} — {message}"
    return "response-type-mismatch", f"{path} — {message}"


def _count_nodes(value: Any, depth: int = 0) -> int:
    if depth > 20:
        return 0
    if isinstance(value, dict):
        return 1 + sum(_count_nodes(v, depth + 1) for v in value.values())
    if isinstance(value, list):
        return 1 + sum(_count_nodes(v, depth + 1) for v in value[:50])
    return 1


def validate(schema: dict, payload: Any) -> DriftResult:
    if Draft202012Validator is None:  # pragma: no cover
        raise RuntimeError("jsonschema 가 필요합니다.")
    converted = to_jsonschema(schema)
    validator = Draft202012Validator(converted)
    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for error in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path)):
        rule, evidence = _classify(error)
        severity, title = DRIFT_RULES[rule]
        key = (rule, evidence)
        if key in seen:
            continue
        seen.add(key)
        findings.append(Finding(rule=rule, severity=severity, title=title, evidence=evidence,
                                fix="스펙과 응답 중 무엇이 맞는지 정한다 — 보통은 스펙을 고친다.",
                                fine_when="응답이 스펙보다 최신이면 스펙이 낡은 것이다."))
        if len(findings) >= 40:
            break
    return DriftResult(findings=tuple(findings), nodes=_count_nodes(payload))


def against(shield: Shield, ref: str, payload_text: str, status: str = "") -> DriftResult:
    operation = shield.get(ref)
    response = operation.response(status)
    if response is None or response.schema is None:
        raise ValueError(f"{operation.key} 의 응답 스키마가 없습니다 — 맞댈 대상이 없습니다.")
    try:
        payload = json.loads(payload_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"응답 JSON 을 읽지 못했습니다: {exc}") from exc
    result = validate(response.schema, payload)
    result.status = response.status
    result.operation = operation.key
    return result


def matched_fields(result: DriftResult) -> int:
    """어긋난 자리를 뺀 나머지 — 정확한 필드 수는 아니고 노드 수에서 어긋난 것만 뺀 값."""
    return max(0, result.nodes - len({f.evidence for f in result.findings}))
