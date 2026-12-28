"""Policy — the limits and switches a bundle can set in ``policy.json``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .finding import Finding, make_finding

DEFAULTS: dict = {
    "max_depth": 7,
    "max_complexity": 1000,
    "max_aliases": 20,
    "max_root_fields": 10,
    "max_list_limit": 100,
    "default_list_size": 10,
    "allow_introspection": False,
    "allow_anonymous_operations": False,
    "require_slicing": True,
}

INT_KEYS = {"max_depth", "max_complexity", "max_aliases", "max_root_fields",
            "max_list_limit", "default_list_size"}
BOOL_KEYS = {"allow_introspection", "allow_anonymous_operations", "require_slicing"}
KEY_ORDER = list(DEFAULTS)


@dataclass
class Policy:
    max_depth: int = 7
    max_complexity: int = 1000
    max_aliases: int = 20
    max_root_fields: int = 10
    max_list_limit: int = 100
    default_list_size: int = 10
    allow_introspection: bool = False
    allow_anonymous_operations: bool = False
    require_slicing: bool = True
    provided: bool = False
    specified: set[str] = field(default_factory=set)

    def to_dict(self) -> dict:
        return {key: getattr(self, key) for key in KEY_ORDER}

    def summary(self) -> str:
        d = self.to_dict()
        return (f"max_depth {d['max_depth']} · max_complexity {d['max_complexity']} · "
                f"max_aliases {d['max_aliases']} · max_root_fields {d['max_root_fields']} · "
                f"max_list_limit {d['max_list_limit']} · default_list_size {d['default_list_size']} · "
                f"introspection {'허용' if d['allow_introspection'] else '금지'} · "
                f"익명 작업 {'허용' if d['allow_anonymous_operations'] else '금지'} · "
                f"슬라이싱 {'요구' if d['require_slicing'] else '비요구'}")


def load_policy(text: str | None, file: str = "policy.json") -> tuple[Policy, list[Finding]]:
    """Read policy text. ``None`` means no policy file was given."""
    findings: list[Finding] = []
    policy = Policy()
    if text is None:
        findings.append(make_finding(
            "policy-missing",
            "policy.json 이 없어 기본값으로 계산합니다 — " + policy.summary(), file=file, line=1))
        return policy, findings
    policy.provided = True
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        findings.append(make_finding("policy-parse-error", f"JSON 구문 오류: {exc.msg} (줄 {exc.lineno}, 열 {exc.colno})",
                                     file=file, line=exc.lineno, col=exc.colno))
        return policy, findings
    if not isinstance(data, dict):
        findings.append(make_finding("policy-parse-error", "policy.json 은 JSON 객체여야 합니다",
                                     file=file, line=1))
        return policy, findings
    for key in data:
        if key not in DEFAULTS:
            findings.append(make_finding("policy-unknown-key", f"모르는 정책 키: {key} — 무시합니다",
                                         file=file, line=1, col=max(1, text.find(f'"{key}"') + 1)))
    for key in KEY_ORDER:
        if key not in data:
            continue
        value = data[key]
        if key in INT_KEYS:
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                findings.append(make_finding("policy-invalid-value",
                                             f"{key} 는 1 이상의 정수여야 합니다 (받은 값: {value!r}) — 기본값 {DEFAULTS[key]} 유지",
                                             file=file, line=1))
                continue
            setattr(policy, key, value)
            policy.specified.add(key)
        elif key in BOOL_KEYS:
            if not isinstance(value, bool):
                findings.append(make_finding("policy-invalid-value",
                                             f"{key} 는 true/false 여야 합니다 (받은 값: {value!r}) — 기본값 {DEFAULTS[key]} 유지",
                                             file=file, line=1))
                continue
            setattr(policy, key, value)
            policy.specified.add(key)
    missing = [key for key in KEY_ORDER if key not in data]
    if missing:
        findings.append(make_finding(
            "policy-default-assumed",
            f"명시하지 않은 정책 {len(missing)}개는 기본값으로 계산합니다: {', '.join(missing)}",
            file=file, line=1))
    return policy, findings
