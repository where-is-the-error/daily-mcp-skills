"""audit — lint + 기준선 diff 를 합쳐 점수·판정을 낸다."""

from __future__ import annotations

from dataclasses import dataclass, field

from .bundle import Bundle
from .diff import DiffResult, diff_bundle
from .finding import Finding
from .lint import lint_bundle
from .rule_defs import AREA_ORDER, BLOCK, HOLD, NOTE, WARN

VERDICT_LABEL = {"pass": "통과", "warn": "주의", "hold": "보류"}
SEVERITIES = (BLOCK, WARN, NOTE, HOLD)


@dataclass
class AuditResult:
    findings: list[Finding]
    lint: list[Finding]
    diff: DiffResult
    score: int
    verdict: str
    counts: dict[str, int]
    area_counts: dict[str, dict[str, int]]
    rules_hit: int

    def summary_line(self) -> str:
        return (f"점수 {self.score}/100 · 판정 {VERDICT_LABEL[self.verdict]} "
                f"(막음 {self.counts[BLOCK]} · 주의 {self.counts[WARN]} · "
                f"참고 {self.counts[NOTE]} · 확인 {self.counts[HOLD]})")

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "verdict_label": VERDICT_LABEL[self.verdict],
            "counts": dict(self.counts),
            "rules_hit": self.rules_hit,
            "area_counts": self.area_counts,
            "diff": {"breaking": self.diff.breaking, "dangerous": self.diff.dangerous,
                     "compatible": self.diff.compatible, "hold": self.diff.hold,
                     "has_baseline": self.diff.has_baseline},
            "findings": [f.to_dict() for f in self.findings],
        }


def score_of(counts: dict[str, int]) -> int:
    raw = 100 - 25 * counts[BLOCK] - 8 * counts[WARN]
    return max(0, min(100, raw))


def verdict_of(counts: dict[str, int]) -> str:
    if counts[BLOCK] > 0 or counts[HOLD] > 0:
        return "hold"
    if counts[WARN] > 0:
        return "warn"
    return "pass"


def summarize(findings: list[Finding]) -> AuditResult:
    from .rule_defs import RULES
    counts = {sev: 0 for sev in SEVERITIES}
    area_counts = {area: {sev: 0 for sev in SEVERITIES} for area in AREA_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        area_counts[RULES[f.rule].area][f.severity] += 1
    rules_hit = len({f.rule for f in findings})
    score = score_of(counts)
    verdict = verdict_of(counts)
    return AuditResult(findings=findings, lint=[], diff=DiffResult(), score=score, verdict=verdict,
                       counts=counts, area_counts=area_counts, rules_hit=rules_hit)


def audit_bundle(bundle: Bundle) -> AuditResult:
    lint = lint_bundle(bundle)
    diff = diff_bundle(bundle)
    findings = sorted(list(lint) + list(diff.findings), key=lambda f: f.sort_key())
    result = summarize(findings)
    result.lint = lint
    result.diff = diff
    return result
