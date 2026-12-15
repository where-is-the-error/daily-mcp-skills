"""공통 모델 — 발견 하나, 세는 법, 점수와 판정.

점수는 **막음 10 · 주의 3 · 참고 0** 만큼 뺀다. 참고는 읽을 거리이지 걸린 것이 아니다.
판정은 막음이 하나라도 있으면 `보류`, 주의만 있으면 `주의`, 둘 다 없으면 `통과`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
MARK = {"block": "■", "warn": "▲", "info": "·"}
WEIGHT = {"block": 10, "warn": 3, "info": 0}


@dataclass
class Finding:
    """규칙 하나가 문서 하나에서 걸린 것 하나.

    `severity` 는 규칙 카탈로그가 정한다 — 만드는 쪽은 `rules.finding()` 을 쓴다.
    """

    rule: str
    subject: str
    message: str
    severity: str = "info"
    evidence: str = ""
    where: str = ""

    def sort_key(self) -> tuple[int, str, str]:
        return (SEVERITY_ORDER.get(self.severity, 3), self.rule, self.subject)


@dataclass
class DocInfo:
    """문서 하나를 연 결과 — 어느 파트가 있고, 무엇으로 읽혔는가."""

    path: str
    main_part: str = "word/document.xml"
    parts: int = 0
    size: int = 0
    title: str = ""
    creator: str = ""
    app: str = ""
    extra: dict = field(default_factory=dict)


def counts(findings: Iterable[Finding]) -> dict[str, int]:
    out = {"block": 0, "warn": 0, "info": 0}
    for finding in findings:
        out[finding.severity] = out.get(finding.severity, 0) + 1
    return out


def score(findings: Iterable[Finding]) -> int:
    total = sum(WEIGHT.get(f.severity, 0) for f in findings)
    return max(0, 100 - total)


def verdict(findings: Iterable[Finding]) -> str:
    seen = counts(findings)
    if seen["block"]:
        return "보류"
    if seen["warn"]:
        return "주의"
    return "통과"
