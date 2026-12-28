"""A finding: one rule hit at one place in one file."""

from __future__ import annotations

from dataclasses import dataclass

from .rule_defs import RULES

BLOCK = "block"
WARN = "warn"
NOTE = "note"
HOLD = "hold"
SEVERITIES = (BLOCK, WARN, NOTE, HOLD)


@dataclass
class Finding:
    rule: str
    severity: str
    message: str
    file: str = ""
    line: int = 1
    col: int = 1
    op: str = ""

    def where(self) -> str:
        parts = []
        if self.file:
            parts.append(self.file)
        if self.op:
            parts.append(f"op {self.op}")
        if self.line:
            parts.append(f"줄 {self.line}")
        return " · ".join(parts)

    def sort_key(self):
        order = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}
        return (order.get(self.severity, 9), self.rule, self.file, self.line, self.col, self.message)

    def to_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "message": self.message,
                "file": self.file, "line": self.line, "col": self.col, "op": self.op}


def make_finding(rule: str, message: str, *, file: str = "", line: int = 1, col: int = 1,
                 op: str = "", severity: str | None = None) -> Finding:
    info = RULES.get(rule)
    if info is None:
        raise KeyError(f"rule_defs 에 없는 규칙 id: {rule}")
    return Finding(rule=rule, severity=severity or info.severity, message=message,
                   file=file, line=line, col=col, op=op)
