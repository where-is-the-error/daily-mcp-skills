"""검사 실행 — 규칙 45종을 걸고, 점수·판정·다음에 할 일을 정한다."""

from __future__ import annotations

from . import plan as plan_module
from . import rules, sizing
from .drift import DriftResult
from .types import SEVERITY_PENALTY, CheckResult, Shield


def run(shield: Shield, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
        budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS,
        drift: DriftResult | None = None, only: str = "") -> CheckResult:
    surface = plan_module.build("all", shield, budget_tools=budget_tools, budget_tokens=budget_tokens)
    ctx = rules.Context(shield=shield, plan=surface, budget_tools=budget_tools, budget_tokens=budget_tokens)
    findings = []
    skipped: list[str] = []
    selected = rules.RULES
    if only:
        selected = [rules.CATALOG[only]]
    for rule in selected:
        try:
            findings.extend(rule.check(rule, ctx))
        except Exception as exc:  # 한 규칙이 죽어도 검사는 계속된다
            skipped.append(f"{rule.id}: {type(exc).__name__} {exc}")
    # 점수 = 통과한 규칙의 가중 비율 (막음 3 · 주의 2 · 참고 1). 같은 규칙이 100번 걸려도 한 번이다.
    weight = {"block": 3, "warn": 2, "info": 1}
    if drift is not None:
        findings.extend(drift.findings)
    hit: dict[str, str] = {}
    for finding in findings:
        hit.setdefault(finding.rule, finding.severity)
    total_weight = sum(weight.get(rule.severity, 1) for rule in selected)
    lost_weight = sum(weight.get(hit.get(rule.id, "info"), 1) for rule in selected if rule.id in hit)
    score = int(round(100 * (total_weight - lost_weight) / total_weight)) if total_weight else 100
    blocking = [f for f in findings if f.severity == "block"]
    warnings = [f for f in findings if f.severity == "warn"]
    verdict = "hold" if blocking else ("warn" if warnings else "pass")
    return CheckResult(findings=tuple(findings), skipped=tuple(skipped), score=score,
                       verdict=verdict, argues=argues(shield, blocking, warnings))


def argues(shield: Shield, blocking: list, warnings: list) -> str:
    if blocking:
        first = blocking[0]
        return f"지금 이 스펙을 그대로 툴로 내보내면 안 된다 — {first.title}. {first.evidence}"
    if warnings:
        first = warnings[0]
        return f"내보낼 수는 있다 — 다만 {first.title}: {first.evidence}"
    return f"{len(shield.operations):,}개 조작이 지금 표면으로도 괜찮다 — 막는 항목이 없다."


def surface(shield: Shield, budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
            budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS):
    plan = plan_module.build("all", shield, budget_tools=budget_tools, budget_tokens=budget_tokens)
    return plan


def alternative(shield: Shield, strategy: str = "auto", k: int = 12,
                budget_tools: int = sizing.DEFAULT_BUDGET_TOOLS,
                budget_tokens: int = sizing.DEFAULT_BUDGET_TOKENS):
    if strategy == "auto":
        return plan_module.auto(shield, k, budget_tools, budget_tokens)
    return plan_module.build(strategy, shield, k, budget_tools, budget_tokens)
