"""채점 — 점수·판정·통계·전후 비교."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .finding import Finding
from .lint import lint_zone
from .rule_defs import (AREA_ORDER, BLOCK, HOLD, NOTE, RULES, SEVERITY_LABEL,
                        SEVERITY_ORDER, WARN)
from .zone import Zone

BLOCK_PENALTY = 25
WARN_PENALTY = 8

VERDICT_LABEL = {"pass": "통과", "warn": "주의", "hold": "보류"}
VERDICT_EXIT = {"pass": 0, "warn": 1, "hold": 2}


@dataclass
class AuditResult:
    zone_name: str
    origin: str
    apex: str
    findings: list[Finding]
    counts: dict[str, int]
    score: int
    verdict: str
    stats: dict[str, Any] = field(default_factory=dict)

    def summary_line(self) -> str:
        c = self.counts
        return (f"점수 {self.score}/100 · 판정 {VERDICT_LABEL[self.verdict]} "
                f"(막음 {c[BLOCK]} · 주의 {c[WARN]} · 참고 {c[NOTE]} · 확인 {c[HOLD]})")

    def exit_code(self) -> int:
        return VERDICT_EXIT[self.verdict]


def score_of(counts: dict[str, int]) -> int:
    raw = 100 - BLOCK_PENALTY * counts.get(BLOCK, 0) - WARN_PENALTY * counts.get(WARN, 0)
    return max(0, raw)


def verdict_of(counts: dict[str, int]) -> str:
    if counts.get(BLOCK, 0) > 0 or counts.get(HOLD, 0) > 0:
        return "hold"
    if counts.get(WARN, 0) > 0:
        return "warn"
    return "pass"


def zone_stats(zone: Zone) -> dict[str, Any]:
    by_type: dict[str, int] = {}
    for rec in zone.records:
        by_type[rec.rtype] = by_type.get(rec.rtype, 0) + 1
    owners = {r.owner for r in zone.records}
    rrsets = {(r.owner, r.rtype) for r in zone.records}
    ttls = [r.ttl for r in zone.records if r.ttl is not None]
    return {
        "records": len(zone.records),
        "owners": len(owners),
        "rrsets": len(rrsets),
        "types": len(by_type),
        "by_type": dict(sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0]))),
        "ttl_min": min(ttls) if ttls else None,
        "ttl_max": max(ttls) if ttls else None,
        "default_ttl": zone.default_ttl,
        "origin": zone.origin,
        "apex": zone.apex,
        "directives": len(zone.directives),
        "dnssec_records": sum(1 for r in zone.records
                              if r.rtype in ("DNSKEY", "DS", "RRSIG", "NSEC", "NSEC3", "NSEC3PARAM")),
        "unchecked_types": sorted({r.rtype for r in zone.records if not r.checked}),
    }


def summarize(findings: list[Finding], zone: Zone | None = None) -> AuditResult:
    counts = {s: 0 for s in SEVERITY_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    score = score_of(counts)
    verdict = verdict_of(counts)
    stats = zone_stats(zone) if zone is not None else {}
    return AuditResult(
        zone_name=zone.name if zone is not None else "-",
        origin=zone.origin if zone is not None else ".",
        apex=zone.apex if zone is not None else ".",
        findings=sorted(findings, key=lambda f: f.sort_key()),
        counts=counts, score=score, verdict=verdict, stats=stats,
    )


def audit_zone(zone: Zone, now: datetime | None = None) -> AuditResult:
    return summarize(lint_zone(zone, now=now), zone)


# --------------------------------------------------------------------------- 비교


@dataclass
class AuditComparison:
    before_score: int
    after_score: int
    before_verdict: str
    after_verdict: str
    before_counts: dict[str, int]
    after_counts: dict[str, int]
    resolved_rules: list[str]
    new_rules: list[str]
    remaining_rules: list[str]
    resolved_findings: int
    new_findings: int


def _rule_counts(result: AuditResult) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in result.findings:
        out[f.rule] = out.get(f.rule, 0) + 1
    return out


def compare_audits(before: AuditResult, after: AuditResult) -> AuditComparison:
    b = _rule_counts(before)
    a = _rule_counts(after)
    resolved = sorted((r for r in b if b[r] > 0 and a.get(r, 0) == 0),
                      key=lambda r: (AREA_ORDER.index(RULES[r].area), r))
    new = sorted((r for r in a if a[r] > 0 and b.get(r, 0) == 0),
                 key=lambda r: (AREA_ORDER.index(RULES[r].area), r))
    remaining = sorted((r for r in a if a[r] > 0 and b.get(r, 0) > 0),
                       key=lambda r: (AREA_ORDER.index(RULES[r].area), r))
    return AuditComparison(
        before_score=before.score, after_score=after.score,
        before_verdict=before.verdict, after_verdict=after.verdict,
        before_counts=dict(before.counts), after_counts=dict(after.counts),
        resolved_rules=resolved, new_rules=new, remaining_rules=remaining,
        resolved_findings=sum(b[r] for r in resolved),
        new_findings=sum(a[r] for r in new),
    )
