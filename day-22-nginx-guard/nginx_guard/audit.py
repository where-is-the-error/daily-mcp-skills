"""점수·판정·비교."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .model import Model
from .rules import RULES, Finding, all_findings

WEIGHTS = {"block": 20, "warn": 6, "info": 1}
VERDICT = {"block": "보류", "warn": "주의"}
EXIT = {"통과": 0, "주의": 1, "보류": 2}


@dataclass
class Audit:
    model: Model
    findings: list[Finding]
    score: int
    verdict: str
    counts: dict[str, int]
    areas: dict[str, int]
    fix_plan: list[Finding] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return EXIT[self.verdict]

    def by_rule(self) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for finding in self.findings:
            out.setdefault(finding.rule, []).append(finding)
        return out

    def rules_hit(self) -> list[str]:
        return list(self.by_rule())


def score_of(findings: list[Finding]) -> int:
    return max(0, 100 - sum(WEIGHTS.get(f.severity, 1) for f in findings))


def verdict_of(findings: list[Finding]) -> str:
    severities = {f.severity for f in findings}
    if "block" in severities:
        return "보류"
    if "warn" in severities:
        return "주의"
    return "통과"


def audit(model: Model) -> Audit:
    findings = all_findings(model)
    counts = Counter(f.severity for f in findings)
    areas = Counter(f.area for f in findings)
    plan = sorted(findings, key=lambda f: (-WEIGHTS.get(f.severity, 1), f.area))[:10]
    return Audit(model, findings, score_of(findings), verdict_of(findings),
                 {key: counts.get(key, 0) for key in ("block", "warn", "info")},
                 dict(areas), plan)


@dataclass
class Difference:
    fixed: list[str]
    added: list[str]
    before: Audit
    after: Audit

    @property
    def score_delta(self) -> int:
        return self.after.score - self.before.score

    @property
    def verdict_changed(self) -> bool:
        return self.before.verdict != self.after.verdict


def compare(before: Audit, after: Audit) -> Difference:
    old = set(before.by_rule())
    new = set(after.by_rule())
    return Difference(sorted(old - new), sorted(new - old), before, after)


def rule_of(rule_id: str):
    return RULES.get(rule_id)


def area_counts(audit_result: Audit) -> list[tuple[str, int]]:
    from .rules import AREAS
    return [(area, audit_result.areas.get(area, 0)) for area in AREAS]
