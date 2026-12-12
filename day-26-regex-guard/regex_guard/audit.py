"""판정 묶음 — 패턴 묶음 하나를 읽어 점수·판정·고칠 곳으로 정리한다."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import ast, fix as fixmod, measure, risk, rules, witness
from .model import PatternUnit, RuleSet


@dataclass
class PatternReport:
    unit: PatternUnit
    parsed: ast.Parsed
    candidates: list[risk.Candidate] = field(default_factory=list)
    measured: measure.Curve | None = None
    findings: list[rules.Finding] = field(default_factory=list)
    fixes: list[fixmod.Fix] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.parsed.ok

    @property
    def verdict(self) -> str:
        if not self.ok:
            return "보류"
        if self.measured is not None and self.measured.cls in ("timeout", "exponential"):
            return "보류"
        if any(f.severity == "block" for f in self.findings):
            return "보류"
        if any(f.severity == "warn" for f in self.findings):
            return "주의"
        return "통과"

    def worst_findings(self, limit: int = 5) -> list[rules.Finding]:
        order = {"block": 0, "warn": 1, "info": 2}
        return sorted(self.findings, key=lambda f: order.get(f.severity, 3))[:limit]

    def as_dict(self) -> dict:
        return {
            "name": self.unit.name,
            "pattern": self.unit.pattern,
            "flags": self.unit.flag_letters(),
            "where": self.unit.where,
            "source": self.unit.source,
            "verdict": self.verdict,
            "error": self.parsed.error,
            "candidates": [c.as_dict() for c in self.candidates],
            "measured": None if self.measured is None else {
                "class": self.measured.cls, "slope": round(self.measured.slope, 2),
                "peak_ms": round(self.measured.peak * 1000, 2),
                "witness_len": len(self.measured.witness),
            },
            "findings": [f.as_dict() for f in self.findings],
            "fixes": [f.as_dict() for f in self.fixes],
        }


@dataclass
class AuditReport:
    ruleset: RuleSet
    patterns: list[PatternReport]
    seconds: float = 0.0
    measure_mode: str = "risky"

    @property
    def findings(self) -> list[rules.Finding]:
        out: list[rules.Finding] = []
        for report in self.patterns:
            out.extend(report.findings)
        return out

    @property
    def score(self) -> int:
        return rules.score(self.findings)

    @property
    def verdict(self) -> str:
        measured_block = any(r.measured is not None and r.measured.cls in ("timeout", "exponential")
                             for r in self.patterns)
        errors = sum(1 for r in self.patterns if not r.ok)
        return rules.verdict(self.findings, parsed_errors=errors, measured_block=measured_block)

    def severity_counts(self) -> dict[str, int]:
        seen: dict[str, set[str]] = {"block": set(), "warn": set(), "info": set()}
        for finding in self.findings:
            seen.setdefault(finding.severity, set()).add(finding.rule)
        return {key: len(value) for key, value in seen.items()}

    def area_counts(self) -> dict[str, dict[str, int]]:
        table: dict[str, dict[str, int]] = {}
        seen: set[tuple[str, str]] = set()
        for finding in self.findings:
            if (finding.rule, finding.area) in seen:
                continue
            seen.add((finding.rule, finding.area))
            row = table.setdefault(finding.area, {"block": 0, "warn": 0, "info": 0})
            row[finding.severity] += 1
        return table

    def pattern_verdicts(self) -> dict[str, int]:
        out = {"통과": 0, "주의": 0, "보류": 0}
        for report in self.patterns:
            out[report.verdict] = out.get(report.verdict, 0) + 1
        return out

    def measured_curves(self) -> list[PatternReport]:
        return [r for r in self.patterns if r.measured is not None]

    def resolve(self, name: str) -> PatternReport | None:
        for report in self.patterns:
            if report.unit.name == name:
                return report
        return None

    def as_dict(self) -> dict:
        return {
            "ruleset": self.ruleset.name,
            "path": self.ruleset.path,
            "patterns": len(self.patterns),
            "score": self.score,
            "verdict": self.verdict,
            "seconds": round(self.seconds, 3),
            "measure": self.measure_mode,
            "severity": self.severity_counts(),
            "verdicts": self.pattern_verdicts(),
            "items": [r.as_dict() for r in self.patterns],
        }


def _should_measure(report: PatternReport, mode: str) -> bool:
    if mode == "none":
        return False
    if mode == "all":
        return report.ok
    return report.ok and bool(report.candidates)


def audit(ruleset: RuleSet, measure_mode: str = "risky", timeout: float = measure.DEFAULT_TIMEOUT,
          with_fixes: bool = True) -> AuditReport:
    started = time.perf_counter()
    reports: list[PatternReport] = []
    for unit in ruleset.units:
        parsed = ast.parse(unit.pattern, unit.flags)
        candidates = risk.candidates(parsed) if parsed.ok else []
        report = PatternReport(unit=unit, parsed=parsed, candidates=candidates)
        if parsed.ok and _should_measure(report, measure_mode):
            report.measured = witness.worst(parsed, where=unit.where, timeout=timeout)
        report.findings = rules.evaluate(parsed, unit, candidates, report.measured)
        if with_fixes and parsed.ok:
            report.fixes = fixmod.suggest(unit, parsed, candidates)
            _add_fix_findings(report)
        reports.append(report)
    return AuditReport(ruleset=ruleset, patterns=reports,
                       seconds=time.perf_counter() - started, measure_mode=measure_mode)


def _add_fix_findings(report: PatternReport) -> None:
    good = [f for f in report.fixes if f.equivalent is True]
    bad = [f for f in report.fixes if f.equivalent is False]
    if good:
        best = fixmod.best(report.fixes)
        if best is not None:
            report.findings.append(rules.Finding(
                rule="fix-available", severity="info", area="고치기",
                pattern=report.unit.name,
                detail=f"{best.kind}: `{best.pattern}`",
                evidence=f"샘플 {best.checked}개에서 동일",
            ))
            if best.needs_python:
                report.findings.append(rules.Finding(
                    rule="fix-needs-311", severity="info", area="고치기",
                    pattern=report.unit.name, detail=f"Python {best.needs_python}+ 필요",
                    evidence="",
                ))
    if bad:
        report.findings.append(rules.Finding(
            rule="fix-changes-matches", severity="warn", area="고치기",
            pattern=report.unit.name,
            detail=f"수정 후보 {len(bad)}개가 매칭을 바꾼다",
            evidence=f"예: {bad[0].differences[:2]}",
        ))


def attack(name: str, ruleset: RuleSet, timeout: float = measure.DEFAULT_TIMEOUT) -> dict:
    """패턴 하나의 공격 문자열 탐색 결과."""
    unit = ruleset.get(name)
    if unit is None:
        raise KeyError(f"패턴 없음: {name}")
    parsed = ast.parse(unit.pattern, unit.flags)
    if not parsed.ok:
        return {"name": name, "error": parsed.error}
    candidates = risk.candidates(parsed)
    curve = witness.worst(parsed, where=unit.where, timeout=timeout)
    return {
        "name": name,
        "pattern": unit.pattern,
        "flags": unit.flag_letters(),
        "where": unit.where,
        "candidates": [c.as_dict() for c in candidates],
        "measured": {"class": curve.cls, "slope": round(curve.slope, 2),
                     "peak_ms": round(curve.peak * 1000, 2),
                     "runs": [{"length": r.length,
                               "ms": None if r.seconds is None else round(r.seconds * 1000, 3),
                               "status": r.status} for r in curve.runs]},
        "witness": curve.witness[:64],
        "summary": witness.describe(curve),
    }


def compare(before: RuleSet, after: RuleSet, timeout: float = measure.DEFAULT_TIMEOUT) -> dict:
    """고치기 전/후 — 해결된 규칙, 남은 규칙, 잃은 매칭."""
    left = audit(before, measure_mode="risky", timeout=timeout)
    right = audit(after, measure_mode="risky", timeout=timeout)
    left_rules = {f.rule for f in left.findings}
    right_rules = {f.rule for f in right.findings}
    lost_scores = []
    for old in left.patterns:
        new = right.resolve(old.unit.name)
        if new is None:
            lost_scores.append({"name": old.unit.name, "reason": "after 에 없다"})
            continue
        samples = fixmod._samples(old.unit, old.parsed)
        for text in samples:
            before_hit = measure.matches(old.unit.pattern, old.unit.flags, text,
                                         method=risk.method_for(old.unit.where))
            after_hit = measure.matches(new.unit.pattern, new.unit.flags, text,
                                        method=risk.method_for(new.unit.where))
            if before_hit is True and after_hit is False:
                lost_scores.append({"name": old.unit.name, "input": text})
                break
    return {
        "before": {"score": left.score, "verdict": left.verdict,
                   "severity": left.severity_counts()},
        "after": {"score": right.score, "verdict": right.verdict,
                  "severity": right.severity_counts()},
        "resolved": sorted(left_rules - right_rules),
        "remaining": sorted(right_rules & left_rules),
        "introduced": sorted(right_rules - left_rules),
        "lost_matches": lost_scores,
        "before_patterns": left.pattern_verdicts(),
        "after_patterns": right.pattern_verdicts(),
    }
