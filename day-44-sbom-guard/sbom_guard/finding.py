"""Finding — 한 규칙이 한 자리에서 걸린 것."""

from __future__ import annotations

from dataclasses import dataclass

from .rule_defs import BLOCK, HOLD, NOTE, RULES, SEVERITY_ORDER, WARN


@dataclass
class Finding:
    rule: str
    severity: str
    message: str
    file: str = ""
    path: str = ""       # JSON 위치 — 예: components[3].purl
    target: str = ""     # 사람이 아는 이름 — bom-ref·purl·패키지명

    def where(self) -> str:
        parts = []
        if self.file:
            parts.append(self.file)
        if self.path:
            parts.append(self.path)
        if self.target:
            parts.append(self.target)
        return " · ".join(parts)

    def sort_key(self):
        return (SEVERITY_ORDER.get(self.severity, 9), self.rule, self.file, self.path, self.target,
                self.message)

    def to_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "message": self.message,
                "file": self.file, "path": self.path, "target": self.target}


def make_finding(rule: str, message: str, *, file: str = "", path: str = "",
                 target: str = "", severity: str | None = None) -> Finding:
    info = RULES.get(rule)
    if info is None:
        raise KeyError(f"rule_defs 에 없는 규칙 id: {rule}")
    return Finding(rule=rule, severity=severity or info.severity, message=message,
                   file=file, path=path, target=target)
