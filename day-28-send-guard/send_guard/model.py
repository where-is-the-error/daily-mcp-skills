"""공통 모델 — 걸린 것 하나와 그 묶음의 점수·판정.

걸린 것은 **증거**를 같이 들고 다닌다. "SPF 가 약하다"가 아니라
"`~all` 이라 softfail — 받는 쪽은 스팸함으로 넣는다" 처럼, 레코드에서 읽은 값을 붙인다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

SEVERITIES = ("block", "warn", "info")
WEIGHTS = {"block": 10, "warn": 3, "info": 0}
MARK = {"block": "■", "warn": "▲", "info": "·"}
LABEL = {"block": "막음", "warn": "주의", "info": "참고"}
GATE = {"보류": "■", "주의": "▲", "통과": "✓"}


@dataclass(frozen=True)
class Finding:
    """규칙 하나에 걸린 사실 하나. 심각도·이름은 규칙 카탈로그에서 온다."""

    rule: str
    subject: str
    message: str
    evidence: str = ""
    area: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "area": self.area,
            "subject": self.subject,
            "message": self.message,
            "evidence": self.evidence,
        }


def sort_findings(findings: Iterable[Finding]) -> list[Finding]:
    order = {name: i for i, name in enumerate(SEVERITIES)}
    from . import rules

    return sorted(
        findings,
        key=lambda f: (order.get(rules.severity_of(f.rule), 3), f.area, f.subject, f.rule),
    )


@dataclass
class Report:
    """한 대상(도메인 한 개, 메일 한 통)의 검사 결과."""

    subject: str
    kind: str
    findings: list[Finding] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    def add(self, rule: str, message: str, evidence: str = "", area: str = "") -> None:
        from . import rules

        self.findings.append(
            Finding(rule=rule, subject=self.subject, message=message,
                    evidence=evidence, area=area or rules.area_of(rule))
        )

    def to_dict(self) -> dict[str, Any]:
        from . import rules

        return {
            "subject": self.subject,
            "kind": self.kind,
            "score": rules.score(self.findings),
            "verdict": rules.verdict(self.findings),
            "counts": rules.counts(self.findings),
            "findings": [rules.decorate(f.to_dict()) for f in sort_findings(self.findings)],
            "facts": self.facts,
        }
