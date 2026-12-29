"""Finding — 한 규칙이 한 자리에서 걸린 것."""

from __future__ import annotations

from dataclasses import dataclass

from .rule_defs import BLOCK, HOLD, NOTE, RULES, WARN

SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}


@dataclass
class Finding:
    rule: str
    severity: str
    message: str
    file: str = ""
    line: int = 1
    col: int = 1
    symbol: str = ""

    def where(self) -> str:
        parts = []
        if self.file:
            parts.append(self.file)
        if self.symbol:
            parts.append(self.symbol)
        if self.line:
            parts.append(f"줄 {self.line}")
        return " · ".join(parts)

    def sort_key(self):
        return (SEVERITY_ORDER.get(self.severity, 9), self.rule, self.file, self.line, self.col,
                self.symbol, self.message)

    def to_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "message": self.message,
                "file": self.file, "line": self.line, "col": self.col, "symbol": self.symbol}


def make_finding(rule: str, message: str, *, file: str = "", line: int = 1, col: int = 1,
                 symbol: str = "", severity: str | None = None) -> Finding:
    info = RULES.get(rule)
    if info is None:
        raise KeyError(f"rule_defs 에 없는 규칙 id: {rule}")
    return Finding(rule=rule, severity=severity or info.severity, message=message,
                   file=file, line=line, col=col, symbol=symbol)
