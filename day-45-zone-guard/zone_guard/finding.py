"""Finding — 규칙 하나가 걸린 자리."""

from __future__ import annotations

from dataclasses import dataclass

from .rule_defs import RULES, SEVERITY_ORDER


@dataclass
class Finding:
    rule: str
    file: str
    detail: str = ""
    line: int | None = None
    owner: str | None = None

    @property
    def severity(self) -> str:
        return RULES[self.rule].severity

    @property
    def area(self) -> str:
        return RULES[self.rule].area

    def sort_key(self) -> tuple:
        sev = SEVERITY_ORDER.index(self.severity)
        return (sev, self.area, self.rule, self.line if self.line is not None else 0, self.detail)

    def key(self) -> str:
        return f"{self.rule}|{self.owner or ''}|{self.line or 0}"
