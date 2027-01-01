"""채점 — 점수·판정·통계·전후 비교."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .actions import ActionDB, LEVEL_ORDER, get_db
from .finding import Finding
from .lint import lint_policy
from .policy import (
    CONTEXT_LABEL,
    KIND_LABEL,
    PolicyDoc,
    expand_actions_of,
    load_file,
    load_text,
)
from .rule_defs import (
    AREA_ORDER,
    BLOCK,
    HOLD,
    NOTE,
    RULES,
    SEVERITY_LABEL,
    SEVERITY_ORDER,
    WARN,
)

BLOCK_PENALTY = 25
WARN_PENALTY = 8

VERDICT_LABEL = {"pass": "통과", "warn": "주의", "hold": "보류"}
VERDICT_EXIT = {"pass": 0, "warn": 1, "hold": 2}


@dataclass
class AuditResult:
    doc_name: str
    kind: str
    kind_label: str
    context: str
    context_label: str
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


def doc_stats(doc: PolicyDoc, db: ActionDB) -> dict[str, Any]:
    statements = doc.statements
    allow = sum(1 for s in statements if (s.effect or "").strip().lower() == "allow")
    deny = sum(1 for s in statements if (s.effect or "").strip().lower() == "deny")
    action_entries = sum(len(s.actions) for s in statements)
    wildcard_entries = 0
    global_star = False
    services: set[str] = set()
    for s in statements:
        for raw, _line in s.actions:
            text = raw.strip()
            if text == "*":
                global_star = True
                wildcard_entries += 1
                continue
            if "*" in text or "?" in text:
                wildcard_entries += 1
            if ":" in text:
                services.add(text.split(":", 1)[0].lower())
    resources = [r.strip() for s in statements for r in s.resource_values()]
    principal_entries = sum(len(s.principals) for s in statements)
    cond_keys: set[str] = set()
    cond_stmts = 0
    for s in statements:
        node = s.condition_node
        if node is not None and node.kind == "object" and node.pairs:
            cond_stmts += 1
            for _op, _line, block in node.pairs:
                if block.kind == "object":
                    for key, _kl, _v in block.pairs or []:
                        cond_keys.add(key)
    expanded_allow: set[str] = set()
    if db.list:
        for s in statements:
            if (s.effect or "").strip().lower() == "allow":
                expanded_allow |= expand_actions_of(s, db)
    levels = {c: 0 for c in LEVEL_ORDER}
    for name in expanded_allow:
        entry = db.entries.get(name)
        if entry:
            for c in entry.levels:
                if c in levels:
                    levels[c] += 1
    return {
        "statements": len(statements),
        "allow": allow,
        "deny": deny,
        "action_entries": action_entries,
        "wildcard_entries": wildcard_entries,
        "global_star": global_star,
        "services": sorted(services),
        "service_count": len(services),
        "resources": len(resources),
        "star_resources": sum(1 for r in resources if r == "*"),
        "principal_entries": principal_entries,
        "condition_statements": cond_stmts,
        "condition_keys": sorted(cond_keys),
        "condition_key_count": len(cond_keys),
        "size_chars": doc.size_chars,
        "limit": doc.limit,
        "expanded_allow_actions": len(expanded_allow) if db.list else None,
        "access_levels": {c: v for c, v in levels.items() if v} if db.list else {},
        "version": doc.version,
        "kind_detected": doc.kind_detected,
    }


def summarize(findings: list[Finding], doc: PolicyDoc | None, db: ActionDB | None = None) -> AuditResult:
    counts = {s: 0 for s in SEVERITY_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    database = db if db is not None else get_db()
    stats = doc_stats(doc, database) if doc is not None else {}
    return AuditResult(
        doc_name=doc.name if doc is not None else "-",
        kind=doc.kind if doc is not None else "unknown",
        kind_label=KIND_LABEL.get(doc.kind, "-") if doc is not None else "-",
        context=doc.context_resolved if doc is not None else "managed",
        context_label=CONTEXT_LABEL.get(doc.context_resolved, "-") if doc is not None else "-",
        findings=sorted(findings, key=lambda f: f.sort_key()),
        counts=counts,
        score=score_of(counts),
        verdict=verdict_of(counts),
        stats=stats,
    )


def audit_policy(doc: PolicyDoc, db: ActionDB | None = None) -> AuditResult:
    database = db if db is not None else get_db()
    return summarize(lint_policy(doc, database), doc, database)


def audit_file(path: str | Path, kind: str = "auto", context: str = "managed",
               db: ActionDB | None = None) -> tuple[PolicyDoc, AuditResult]:
    doc = load_file(path, kind=kind, context=context)
    return doc, audit_policy(doc, db)


def audit_text(text: str, name: str = "inline.json", kind: str = "auto",
               context: str = "managed", db: ActionDB | None = None) -> tuple[PolicyDoc, AuditResult]:
    doc = load_text(text, name=name, kind=kind, context=context)
    return doc, audit_policy(doc, db)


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
