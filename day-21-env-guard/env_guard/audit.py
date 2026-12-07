"""점수·판정·키 행렬·고칠 순서."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import keys as K
from .model import (
    COMPOSE, CONFIGMAP, DOCKERFILE, EXAMPLE, LOCAL, SECRET, STORE, WORKFLOW, WORKLOAD, Finding, Project,
)
from .rules import RULES, all_findings

WEIGHTS = {"block": 20, "warn": 6, "info": 1}
VERDICT = {"block": "보류", "warn": "주의", "info": "통과"}
EXIT = {"통과": 0, "주의": 1, "보류": 2}
COLUMNS = [("문서", EXAMPLE), ("로컬", LOCAL), ("compose", COMPOSE), ("ConfigMap", CONFIGMAP),
           ("Secret", SECRET), ("워크로드", WORKLOAD), ("Dockerfile", DOCKERFILE), ("워크플로", WORKFLOW),
           ("저장소", STORE)]


@dataclass
class Audit:
    project: Project
    findings: list[Finding]
    score: int
    verdict: str
    counts: dict[str, int]
    matrix: dict[str, dict[str, str]]
    required: list[str]
    unused: list[str]
    missing: list[str]
    fix_plan: list[Finding] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return EXIT[self.verdict]


def score_of(findings: list[Finding]) -> int:
    penalty = sum(WEIGHTS.get(f.severity, 1) for f in findings)
    return max(0, 100 - penalty)


def verdict_of(findings: list[Finding]) -> str:
    sev = {f.severity for f in findings}
    if "block" in sev:
        return "보류"
    if "warn" in sev:
        return "주의"
    return "통과"


def audit(proj: Project) -> Audit:
    findings = all_findings(proj)
    counts = Counter(f.severity for f in findings)
    matrix = build_matrix(proj)
    required = sorted({u.key for u in proj.usages if u.access == "hard"})
    used = proj.used_keys()
    unused = sorted(k for k in proj.doc_keys() - used)
    missing = sorted(k for k in used - proj.declared_keys() if k not in _runtime())
    plan = sorted(findings, key=_plan_key)[:8]
    return Audit(project=proj, findings=findings, score=score_of(findings), verdict=verdict_of(findings),
                 counts={"block": counts.get("block", 0), "warn": counts.get("warn", 0),
                         "info": counts.get("info", 0)},
                 matrix=matrix, required=required, unused=unused, missing=missing, fix_plan=plan)


def _runtime() -> set[str]:
    from .rules import RUNTIME_KEYS
    return RUNTIME_KEYS


def _plan_key(f: Finding):
    order = {"block": 0, "warn": 1, "info": 2}
    area = {"계약": 0, "배포": 1, "비밀": 2, "문법": 3, "저장소": 4}
    rule = RULES.get(f.rule)
    return (order.get(f.severity, 9), area.get(rule.area if rule else "", 9), f.rule, f.key)


def build_matrix(proj: Project) -> dict[str, dict[str, str]]:
    keys: set[str] = set(proj.used_keys())
    for layer in proj.layers:
        keys |= layer.keys()
    keys = {k for k in keys if k and not k.startswith("__")}
    used = {u.key: u for u in proj.usages if not u.dynamic}
    out: dict[str, dict[str, str]] = {}
    for key in sorted(keys):
        row: dict[str, str] = {}
        for label, kind in COLUMNS:
            entries = [e for l in proj.layers if l.kind == kind for e in l.entries if e.key == key]
            if not entries:
                row[label] = "·"
                continue
            if kind == EXAMPLE:
                row[label] = "예" if any(e.value for e in entries if not e.has("empty")) else "빈"
            elif kind in (STORE,):
                row[label] = "예"
            else:
                row[label] = "예"
        usage = used.get(key)
        if usage is None:
            row["코드"] = "·"
        elif usage.access == "hard":
            row["코드"] = "필수"
        elif usage.default is not None:
            row["코드"] = "기본값"
        else:
            row["코드"] = "읽음"
        if K.public_prefix(key):
            row["공개"] = K.public_prefix(key)
        out[key] = row
    return out


def keys_by_area(findings: list[Finding]) -> dict[str, list[Finding]]:
    grouped: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        grouped[RULES[f.rule].area if f.rule in RULES else "기타"].append(f)
    return grouped


def summary_counts(proj: Project) -> dict:
    from .project import counts
    return counts(proj)


def compare(before: Audit, after: Audit) -> dict:
    fixed = [f for f in before.findings if (f.rule, f.key) not in {(x.rule, x.key) for x in after.findings}]
    added = [f for f in after.findings if (f.rule, f.key) not in {(x.rule, x.key) for x in before.findings}]
    return {
        "before": {"score": before.score, "verdict": before.verdict, **before.counts},
        "after": {"score": after.score, "verdict": after.verdict, **after.counts},
        "fixed": fixed,
        "added": added,
    }
