"""출력 — 모든 툴이 같은 문장 규칙으로 보고한다.

문장은 '무엇을 · 얼마나 · 그래서 무엇을' 순서다. 모르는 것은 비워 두고 '모른다'고 쓴다.
"""

from __future__ import annotations

from . import drift as drift_module
from . import plan as plan_module
from . import rules, sizing
from .types import CheckResult, Finding, Plan, Shield

LIMITS = """한계 — 이 도구가 판정하지 않는 것
· API 가 실제로 그렇게 동작하는지 — 스펙의 선언과, 넘겨준 응답 한 건만 봅니다.
· 호출 빈도·중요도 — 스펙에 없습니다. 그래서 '무엇을 개별 툴로 남길지'는 규칙(부작용 없는 읽기, 인자 적은 순)으로만 고릅니다.
· 모델이 실제로 툴을 고르는 정확도 — 이름·설명·개수로 계산할 뿐, 모델을 돌려 보지 않습니다.
· 토큰 — tiktoken 이 있으면 실측, 없으면 글자 수 추정(4.4자≈1토큰, 실측 중앙값 4.438)이고 어느 쪽인지 함께 적습니다.
· 컨텍스트 창 — 200,000토큰을 가정합니다. 다른 모델이면 비율이 달라집니다.
· 스펙 파일을 고치지 않고, 어디로도 요청을 보내지 않습니다(응답은 넘겨받은 것만 검사)."""


def label(severity: str) -> str:
    return {"block": "막음", "warn": "주의", "info": "참고"}.get(severity, severity)


def spec_lines(shield: Shield) -> list[str]:
    lines = [
        f"스펙 — {shield.title or '(제목 없음)'} {shield.version} · {shield.flavor}",
        f"  조작 {len(shield.operations):,}개 · 태그 {len(shield.operations_by_tag()):,}개"
        f" · 보안 방식 {len(shield.security_schemes)}개",
        f"  서버: {', '.join(shield.servers[:3]) if shield.servers else '(없음)'}",
        "",
    ]
    groups = shield.operations_by_tag()
    for tag, ops in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:12]:
        methods = sorted({op.method.upper() for op in ops})
        lines.append(f"  {tag}: {len(ops)}개 ({', '.join(methods)})")
    if len(groups) > 12:
        lines.append(f"  … 외 {len(groups) - 12}개 태그")
    if shield.warnings:
        lines.append("")
        lines.append("읽는 중 남긴 사실:")
        lines.extend("  · " + w for w in shield.warnings)
    return lines


def cost_lines(plan: Plan) -> list[str]:
    cost = plan.cost
    note = sizing.token_note(cost.tokens_exact)
    lines = [
        f"  툴 {cost.tools:,}개 · 덮는 조작 {cost.operations_covered:,}개 · 정의 {cost.chars:,}자",
        f"  {note} → {cost.tokens:,}토큰",
        f"  컨텍스트 200,000토큰의 {cost.share_of_window * 100:.1f}%",
        f"  예산: 툴 {plan.budget_tools:,}개 · 토큰 {plan.budget_tokens:,} — "
        + ("초과" if (plan.over_tools or plan.over_tokens) else "안"),
    ]
    return lines


def surface_lines(shield: Shield, plan: Plan) -> list[str]:
    lines = [f"툴 표면 — {shield.title or shield.source or '스펙'}", ""]
    lines.extend(cost_lines(plan))
    per = plan.cost.per_tool
    if per:
        biggest = max(per)
        smallest = min(per)
        lines.append(f"  툴당 토큰: 최대 {biggest:,} · 최소 {smallest:,} · 평균 {sum(per) // len(per):,}")
    lines.append("")
    lines.append("가장 큰 툴 5개")
    for tool, tokens in sorted(zip(plan.tools, per), key=lambda p: -p[1])[:5]:
        lines.append(f"  {tokens:>6,}토큰  {tool.name} — {len(tool.description)}자 설명")
    lines.append("")
    lines.append(LIMITS)
    return lines


def finding_lines(findings) -> list[str]:
    if not findings:
        return ["  걸린 규칙이 없습니다."]
    lines = []
    for finding in findings:
        lines.append(f"  [{label(finding.severity)}] {finding.title}")
        lines.append(f"     {finding.evidence}")
        if finding.fix:
            lines.append(f"     → {finding.fix}")
    return lines


def check_report(shield: Shield, result: CheckResult) -> str:
    counts = rules.counts()
    distinct = len({f.rule for f in result.findings})
    lines = [
        f"검사 — {shield.title or shield.source or '스펙'} · 조작 {len(shield.operations):,}개",
        "",
        f"  점수 {result.score}/100 · 판정 { {'pass': '통과', 'warn': '주의', 'hold': '보류'}.get(result.verdict, result.verdict) }",
        f"  막음 {len(result.blocking())} · 주의 {len(result.warnings())} · 참고 {len(result.infos())}"
        f"  (규칙 {counts['total']}종 중 {distinct}종 걸림 · 건수 {len(result.findings)})",
        "",
        "결론",
        "  " + result.argues,
        "",
        "걸린 것 (막음 → 주의 → 참고)",
    ]
    lines.extend(finding_lines(result.ordered()))
    if result.skipped:
        lines.append("")
        lines.append("검사하지 못한 규칙:")
        lines.extend("  · " + s for s in result.skipped)
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def plan_lines(shield: Shield, plan: Plan) -> str:
    lines = [
        f"툴 표면 계획 — {plan.strategy} · {shield.title or shield.source or '스펙'}",
        "",
    ]
    lines.extend(cost_lines(plan))
    lines.append(f"  덮지 못한 조작: {len(plan.dropped):,}개" + (" — " + ", ".join(plan.dropped[:5]) if plan.dropped else ""))
    lines.append("")
    lines.append("툴 목록")
    for tool, tokens in zip(plan.tools, plan.cost.per_tool):
        actions = f" · 조작 {len(tool.operations)}개" if len(tool.operations) > 1 else ""
        lines.append(f"  {tokens:>6,}토큰  {tool.name}{actions}")
    if plan.notes:
        lines.append("")
        lines.append("왜 이 전략인가")
        lines.extend("  · " + note for note in plan.notes)
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def compare_lines(diff: dict) -> str:
    before, after = diff["before"], diff["after"]
    lines = [
        f"비교 — {before['strategy']} → {after['strategy']}",
        "",
        f"  툴 {before['tools']:,} → {after['tools']:,} ({diff['d_tools']:+,})",
        f"  토큰 {before['tokens']:,} → {after['tokens']:,} ({diff['d_tokens']:+,})"
        + (f" · {diff['ratio_tokens']:.1f}배 가벼움" if diff["ratio_tokens"] else ""),
        f"  덮는 조작 {before['operations']:,} → {after['operations']:,}",
        f"  타입이 남은 조작 {diff['before_typed']:,} → {diff['after_typed']:,}",
        f"  잃은 조작 {len(diff['lost_operations'])}개"
        + (" — " + ", ".join(diff["lost_operations"][:5]) if diff["lost_operations"] else ""),
        "",
        LIMITS,
    ]
    return "\n".join(lines)


def rule_lines(rule_id: str = "") -> str:
    if rule_id:
        rule = rules.get(rule_id)
        return "\n".join([
            f"{rule.id} [{label(rule.severity)}] {rule.title}",
            f"  장: {rule.chapter}",
            f"  보는 것: {rule.doc}",
            f"  문제 아닌 때: {rule.fine_when}",
            "",
            LIMITS,
        ])
    lines = [f"규칙 {len(rules.RULES)}종 — 막음 {rules.counts().get('block', 0)} · "
             f"주의 {rules.counts().get('warn', 0)} · 참고 {rules.counts().get('info', 0)}", ""]
    for chapter, items in rules.by_chapter().items():
        lines.append(f"{chapter} ({len(items)})")
        for rule in items:
            lines.append(f"  {rule.id:<32} [{label(rule.severity)}] {rule.title}")
        lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def drift_lines(result) -> str:
    lines = [
        f"응답 대조 — {result.operation} · {result.status} · 노드 {result.nodes:,}개",
        "",
    ]
    if result.clean:
        lines.append("  어긋난 자리가 없습니다 — 넘겨준 응답은 스펙의 스키마에 맞습니다.")
    else:
        lines.append(f"  어긋난 자리 {len(result.findings)}곳")
        lines.extend(finding_lines(result.findings))
    lines.append("")
    lines.append("이 검사는 응답이 '옳은지'를 판정하지 않습니다. 스펙과 응답이 다르다는 것만 말합니다 —")
    lines.append("보통은 스펙이 낡은 것이고, 고칠 곳은 스펙입니다.")
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)
