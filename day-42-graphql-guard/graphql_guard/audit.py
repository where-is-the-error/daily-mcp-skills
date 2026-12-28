"""Audit a bundle: parse the schema, validate and measure operations, diff a
baseline, run design rules, and turn findings into a score and verdict."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import ast as A
from . import schema as S
from .bundle import Bundle
from .design import design_findings
from .diff import Change, compare_schemas
from .errors import GraphQLError
from .finding import BLOCK, HOLD, NOTE, WARN, Finding, make_finding
from .metrics import OperationMetrics, analyze_operation
from .parser import parse_document
from .policy import Policy, load_policy
from .rule_defs import AREA_ORDER
from .validate import validate_document

VERDICT_KO = {"pass": "통과", "warn": "주의", "hold": "보류"}
SCORE_BLOCK = 25
SCORE_WARN = 8


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    metrics: list[OperationMetrics] = field(default_factory=list)
    schema: S.SchemaModel | None = None
    policy: Policy = field(default_factory=Policy)
    schema_stats: dict = field(default_factory=dict)
    diff_changes: list[Change] = field(default_factory=list)
    operations_total: int = 0
    operations_parsed: int = 0
    score: int = 100
    verdict: str = "pass"
    counts: dict = field(default_factory=dict)
    by_rule: dict = field(default_factory=dict)
    areas_hit: list = field(default_factory=list)

    @property
    def verdict_ko(self) -> str:
        return VERDICT_KO.get(self.verdict, self.verdict)

    def rules_hit(self) -> set[str]:
        return set(self.by_rule)

    def summary_line(self) -> str:
        return (f"점수 {self.score}/100 · 판정 {self.verdict_ko} "
                f"(막음 {self.counts.get(BLOCK, 0)} · 주의 {self.counts.get(WARN, 0)} · "
                f"참고 {self.counts.get(NOTE, 0)} · 확인 {self.counts.get(HOLD, 0)})")

    def diff_counts(self) -> dict:
        out = {"breaking": 0, "dangerous": 0, "compatible": 0}
        for c in self.diff_changes:
            out[c.kind] = out.get(c.kind, 0) + 1
        return out

    def to_dict(self) -> dict:
        return {
            "score": self.score, "verdict": self.verdict, "verdict_ko": self.verdict_ko,
            "counts": dict(self.counts), "by_rule": dict(self.by_rule),
            "areas_hit": list(self.areas_hit), "schema_stats": self.schema_stats,
            "operations_total": self.operations_total, "operations_parsed": self.operations_parsed,
            "metrics": [m.to_dict() for m in self.metrics],
            "diff": {"counts": self.diff_counts(), "changes": [c.to_dict() for c in self.diff_changes]},
            "findings": [f.to_dict() for f in self.findings],
        }


def _spreads_in(sel_set) -> set[str]:
    out: set[str] = set()
    if sel_set is None:
        return out
    for sel in sel_set.selections:
        if isinstance(sel, A.FragmentSpread):
            out.add(sel.name)
        elif isinstance(sel, A.InlineFragment):
            out |= _spreads_in(sel.selection_set)
        elif isinstance(sel, A.Field):
            out |= _spreads_in(sel.selection_set)
    return out


def _reachable(names: set[str], pool: dict) -> set[str]:
    out: set[str] = set()
    stack = list(names)
    while stack:
        name = stack.pop()
        frag = pool.get(name)
        if frag is None:
            continue
        for spread in _spreads_in(frag.selection_set):
            if spread not in out:
                out.add(spread)
                stack.append(spread)
    return out


def _parse_error_finding(rule: str, exc: GraphQLError, file: str, op: str = "") -> Finding:
    return make_finding(rule, f"[{exc.code}] {exc.message} (줄 {exc.line}, 열 {exc.col})",
                        file=file, line=exc.line, col=exc.col, op=op)


def audit_bundle(bundle: Bundle) -> AuditResult:
    findings: list[Finding] = []
    metrics: list[OperationMetrics] = []
    policy, policy_findings = load_policy(bundle.policy_text if bundle.has_policy_file else None,
                                          bundle.policy_file)
    findings.extend(policy_findings)

    # -- schema -------------------------------------------------------------
    schema_model: S.SchemaModel | None = None
    if bundle.schema_text is None:
        findings.append(make_finding("schema-empty", "스키마 파일(schema.graphql)이 없습니다",
                                     file=bundle.schema_file, line=1))
    else:
        try:
            schema_doc = parse_document(bundle.schema_text, bundle.schema_file)
        except GraphQLError as exc:
            findings.append(_parse_error_finding("schema-parse-error", exc, bundle.schema_file))
            schema_doc = None
        if schema_doc is not None:
            executables = [d for d in schema_doc.definitions
                           if isinstance(d, (A.OperationDefinition, A.FragmentDefinition))]
            for definition in executables:
                kind = "operation" if isinstance(definition, A.OperationDefinition) else "fragment"
                name = getattr(definition, "name", None) or "(익명)"
                pos = definition.pos
                findings.append(make_finding(
                    "schema-executable-definition",
                    f"스키마 파일에 {kind} '{name}' 가 있습니다 — SDL 파일에는 실행 정의를 둘 수 없습니다",
                    file=bundle.schema_file, line=pos.line if pos else 1, col=pos.col if pos else 1))
            if not schema_doc.schema_definitions():
                if not executables:
                    findings.append(make_finding("schema-empty", "SDL 정의가 하나도 없습니다",
                                                 file=bundle.schema_file, line=1))
            else:
                schema_model = S.build_schema([(bundle.schema_file, schema_doc)])
                for issue in schema_model.issues:
                    findings.append(make_finding(issue.rule, issue.message, file=issue.file,
                                                 line=issue.line, col=issue.col))
                findings.extend(design_findings(schema_model))

    # -- operations ---------------------------------------------------------
    parsed_docs: list[tuple[str, A.Document]] = []
    for op_file in bundle.operations:
        try:
            doc = parse_document(op_file.text, op_file.name)
        except GraphQLError as exc:
            findings.append(_parse_error_finding("op-parse-error", exc, op_file.name))
            continue
        parsed_docs.append((op_file.name, doc))

    if schema_model is not None:
        # shared fragment pool across the bundle
        pool: dict[str, A.FragmentDefinition] = {}
        owners: dict[str, str] = {}
        for file, doc in parsed_docs:
            for frag in doc.fragments():
                if frag.name in pool:
                    if owners.get(frag.name) != file:
                        pos = frag.pos
                        findings.append(make_finding(
                            "op-fragment-duplicate",
                            f"fragment {frag.name} 가 {owners.get(frag.name)} 와 이 파일 양쪽에 정의되어 있습니다",
                            file=file, line=pos.line if pos else 1, col=pos.col if pos else 1, op=""))
                    continue
                pool[frag.name] = frag
                owners[frag.name] = file
        used: set[str] = set()
        for file, doc in parsed_docs:
            for op in doc.operations():
                spreads = _spreads_in(op.selection_set)
                used |= spreads | _reachable(spreads, pool)
        for file, doc in parsed_docs:
            other_pool = {k: v for k, v in pool.items() if owners.get(k) != file}
            other_owners = {k: v for k, v in owners.items() if v != file}
            findings.extend(validate_document(doc, schema_model, file, policy=policy,
                                              fragment_pool=other_pool,
                                              global_used_fragments=used,
                                              fragment_owners=other_owners))
            for op in doc.operations():
                m = analyze_operation(op, pool, schema_model, policy, file)
                metrics.append(m)
                findings.extend(m.findings)

    # -- baseline diff ------------------------------------------------------
    diff_changes: list[Change] = []
    if bundle.baseline_text is not None:
        try:
            baseline_doc = parse_document(bundle.baseline_text, bundle.baseline_file)
        except GraphQLError as exc:
            findings.append(_parse_error_finding("diff-baseline-parse-error", exc, bundle.baseline_file))
            baseline_doc = None
        if baseline_doc is not None and schema_model is not None:
            base_model = S.build_schema([(bundle.baseline_file, baseline_doc)])
            base_issues = [i for i in base_model.issues
                           if i.rule in ("schema-parse-error",)]
            if base_issues:
                for issue in base_issues:
                    findings.append(make_finding("diff-baseline-parse-error", issue.message,
                                                 file=bundle.baseline_file, line=issue.line, col=issue.col))
            else:
                diff_changes = compare_schemas(base_model, schema_model)
                for change in diff_changes:
                    findings.append(make_finding(change.rule, change.message, file=bundle.schema_file,
                                                 line=change.line, col=change.col))
    else:
        findings.append(make_finding("diff-baseline-missing",
                                     "baseline.graphql 이 없어 호환성 변화를 판정하지 않았습니다 (확인)",
                                     file=bundle.schema_file, line=1))

    # -- score / verdict ----------------------------------------------------
    findings.sort(key=lambda f: f.sort_key())
    counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    by_rule: dict[str, int] = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
    score = max(0, 100 - SCORE_BLOCK * counts[BLOCK] - SCORE_WARN * counts[WARN])
    if counts[BLOCK] > 0 or counts[HOLD] > 0:
        verdict = "hold"
    elif counts[WARN] > 0:
        verdict = "warn"
    else:
        verdict = "pass"
    from .rule_defs import RULES
    areas = {RULES[r].area for r in by_rule if r in RULES}
    areas_hit = [a for a in AREA_ORDER if a in areas]
    return AuditResult(
        findings=findings, metrics=metrics, schema=schema_model, policy=policy,
        schema_stats=schema_model.stats() if schema_model else {},
        diff_changes=diff_changes, operations_total=len(bundle.operations),
        operations_parsed=len(parsed_docs), score=score, verdict=verdict, counts=counts,
        by_rule=by_rule, areas_hit=areas_hit,
    )


def audit_dir(path: str | Path) -> tuple[Bundle, AuditResult]:
    from .bundle import load_bundle_dir
    bundle = Bundle()
    load_bundle_dir(bundle, Path(path))
    return bundle, audit_bundle(bundle)


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    before_rules = before.rules_hit()
    after_rules = after.rules_hit()
    resolved = sorted(before_rules - after_rules)
    new_rules = sorted(after_rules - before_rules)
    remaining = sorted(before_rules & after_rules)
    resolved_findings = sum(max(0, before.by_rule[r] - after.by_rule.get(r, 0)) for r in resolved)
    new_findings = sum(max(0, after.by_rule[r] - before.by_rule.get(r, 0)) for r in new_rules)
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict, "after_verdict": after.verdict,
        "before_counts": dict(before.counts), "after_counts": dict(after.counts),
        "resolved_rules": resolved, "new_rules": new_rules, "remaining_rules": remaining,
        "resolved_findings": resolved_findings, "new_findings": new_findings,
        "score_delta": after.score - before.score,
    }


def compare_text(before: AuditResult, after: AuditResult) -> str:
    diff = compare_audits(before, after)
    lines = [
        f"전: {before.score}/100 · {before.verdict_ko} (막음 {before.counts.get(BLOCK, 0)} · 주의 {before.counts.get(WARN, 0)} · "
        f"참고 {before.counts.get(NOTE, 0)} · 확인 {before.counts.get(HOLD, 0)})",
        f"후: {after.score}/100 · {after.verdict_ko} (막음 {after.counts.get(BLOCK, 0)} · 주의 {after.counts.get(WARN, 0)} · "
        f"참고 {after.counts.get(NOTE, 0)} · 확인 {after.counts.get(HOLD, 0)})",
        f"해결 {len(diff['resolved_rules'])}종(지적 {diff['resolved_findings']}건) · 새로 생김 {len(diff['new_rules'])}종"
        f"({diff['new_findings']}건) · 남음 {len(diff['remaining_rules'])}종 · 점수 {diff['score_delta']:+d}",
    ]
    if diff["resolved_rules"]:
        lines.append("  해결: " + ", ".join(diff["resolved_rules"][:20]) + (" …" if len(diff["resolved_rules"]) > 20 else ""))
    if diff["new_rules"]:
        lines.append("  새로 생김: " + ", ".join(diff["new_rules"][:20]))
    if diff["remaining_rules"]:
        lines.append("  남음: " + ", ".join(diff["remaining_rules"][:20]) + (" …" if len(diff["remaining_rules"]) > 20 else ""))
    return "\n".join(lines)
