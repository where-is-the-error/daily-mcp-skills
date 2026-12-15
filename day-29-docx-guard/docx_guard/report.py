"""출력 — 같은 사실을 사람이 읽는 순서로.

점수·판정 → 영역 열 개 → 걸린 것(증거 포함) → 한계. JSON 은 기계가 읽는 형태.
"""

from __future__ import annotations

import json

from . import rules
from .bundle import LIMITS, Audit
from .model import MARK, Finding


def mark(severity: str) -> str:
    return MARK.get(severity, "·")


def render_findings(findings: list[Finding], limit: int = 30, evidence: bool = True) -> str:
    lines: list[str] = []
    for finding in findings[:limit]:
        lines.append(f"{mark(finding.severity)} [{finding.rule}] {finding.subject}: {finding.message}")
        if evidence and finding.evidence:
            lines.append(f"    증거 {finding.evidence}")
    if len(findings) > limit:
        lines.append(f"… 외 {len(findings) - limit}건")
    return "\n".join(lines)


def render_brief(audit: Audit) -> str:
    seen = audit.counts()
    lines = [
        f"점수 {audit.score}/100 · 판정 {audit.verdict} "
        f"(막음 {seen['block']} · 주의 {seen['warn']} · 참고 {seen['info']})",
        f"{audit.name} · 파트 {audit.info.parts if audit.info else 0}개 · "
        f"{_kb(audit.info.size if audit.info else 0)}"
        + (f" · 작성자 {audit.info.creator}" if audit.info and audit.info.creator else ""),
    ]
    return "\n".join(lines)


def _kb(size: int) -> str:
    return f"{size / 1024:.0f}KB" if size < 1024 * 1024 else f"{size / 1024 / 1024:.1f}MB"


def render_summary(audit: Audit, limit: int = 8) -> str:
    lines = [render_brief(audit)]
    if audit.open_error:
        lines.append("")
        lines.append(render_findings(audit.findings, limit=limit))
        return "\n".join(lines)
    for area in rules.AREA_ORDER:
        group = audit.of_area(area)
        if not group:
            continue
        lines.append("")
        lines.append(f"{rules.AREA_TITLE[area]} — {len(group)}건")
        lines.append(render_findings(group, limit=limit, evidence=True))
    lines.append("")
    lines.append("한계 — " + LIMITS)
    return "\n".join(lines)


def render_area(audit: Audit, area: str, limit: int = 20) -> str:
    group = audit.of_area(area)
    title = rules.AREA_TITLE.get(area, area)
    if not group:
        return f"{title} — 걸린 것 없음"
    return f"{title} — {len(group)}건\n" + render_findings(group, limit=limit)


def render_json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def render_compare(before: Audit, after: Audit) -> str:
    """두 문서(고치기 전 → 후)를 규칙 단위로 맞댄다 — 사라진 것과 남은 것."""
    left = {finding.rule for finding in before.findings}
    right = {finding.rule for finding in after.findings}
    gone = sorted(left - right)
    stayed = sorted(left & right)
    new = sorted(right - left)
    lines = [
        f"전 {before.score}/100 {before.verdict} → 후 {after.score}/100 {after.verdict}",
        f"사라진 규칙 {len(gone)} · 남은 규칙 {len(stayed)} · 새로 생긴 규칙 {len(new)}",
    ]
    if gone:
        lines.append("사라짐 — " + ", ".join(gone[:12]) + (" …" if len(gone) > 12 else ""))
    if stayed:
        lines.append("남음 — " + ", ".join(stayed[:12]) + (" …" if len(stayed) > 12 else ""))
    if new:
        lines.append("새로 — " + ", ".join(new[:12]) + (" …" if len(new) > 12 else ""))
    return "\n".join(lines)


def render_catalog(area: str | None = None) -> str:
    lines: list[str] = []
    for rule in rules.catalog(area):
        lines.append(f"{mark(rule.severity)} [{rule.rule}] {rule.title}")
        lines.append(f"    왜 — {rule.why}")
        lines.append(f"    고치기 — {rule.fix}")
        if rule.ok:
            lines.append(f"    기준 — {rule.ok}")
    return "\n".join(lines)
