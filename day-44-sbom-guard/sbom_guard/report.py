"""보고서 — 사람이 읽는 텍스트로 Finding·통계·카탈로그를 찍는다."""

from __future__ import annotations

from .audit import AuditResult, VERDICT_LABEL, doc_summary
from .finding import Finding
from .rule_defs import (AREA_LABEL, AREA_ORDER, BLOCK, HOLD, NOTE, RULE_COUNT, RULES, WARN,
                        count_by_area, count_by_severity)
from .sbom import Bundle


def header(bundle: Bundle, result: AuditResult | None = None) -> str:
    stats = result.stats if result else {}
    docs = bundle.all_docs()
    return (f"문서 {len(docs)}개 (CycloneDX {stats.get('cyclonedx', 0)} · SPDX {stats.get('spdx', 0)} · "
            f"기타 {stats.get('other', 0)}) · 컴포넌트 {stats.get('components', 0)} · "
            f"간선 {stats.get('edges', 0)} · 취약점 {stats.get('vulnerabilities', 0)} · "
            f"SPDX 패키지 {stats.get('packages', 0)}")


def finding_line(f: Finding) -> str:
    where = f.where()
    suffix = f" ({where})" if where else ""
    return f"  [{f.rule}] {f.message}{suffix}"


def filter_findings(findings: list[Finding], *, area: str | None = None,
                    severity: str | None = None) -> list[Finding]:
    out = findings
    if area:
        out = [f for f in out if RULES[f.rule].area == area]
    if severity:
        out = [f for f in out if f.severity == severity]
    return out


def finding_lines(findings: list[Finding] | AuditResult, *, limit: int = 20,
                  area: str | None = None, severity: str | None = None,
                  offset: int = 0) -> list[str]:
    items = findings.findings if isinstance(findings, AuditResult) else findings
    items = filter_findings(items, area=area, severity=severity)
    lines = [finding_line(f) for f in items[offset:offset + limit]]
    rest = len(items) - (offset + limit)
    if rest > 0:
        lines.append(f"  … 나머지 {rest}건은 findings 로 봅니다")
    return lines


def grouped_lines(result: AuditResult, *, limit: int = 40, area: str | None = None) -> list[str]:
    items = filter_findings(result.findings, area=area)
    groups: dict[str, list[Finding]] = {}
    for f in items:
        groups.setdefault(f.rule, []).append(f)
    lines: list[str] = []
    for idx, (rule, group) in enumerate(groups.items()):
        if idx >= limit:
            lines.append(f"  … 나머지 {len(groups) - limit}종")
            break
        info = RULES[rule]
        lines.append(f"  [{rule}] {info.summary} — {len(group)}건 ({info.severity})")
        for f in group[:2]:
            lines.append(finding_line(f))
        if len(group) > 2:
            lines.append(f"    … 외 {len(group) - 2}건")
    return lines


def area_lines(result: AuditResult) -> list[str]:
    lines = []
    for area in AREA_ORDER:
        c = result.area_counts[area]
        total = sum(c.values())
        if total == 0:
            continue
        lines.append(f"  {area:8} {AREA_LABEL[area]:14} 막음 {c[BLOCK]:3} · 주의 {c[WARN]:3} · "
                     f"참고 {c[NOTE]:3} · 확인 {c[HOLD]:3} (합 {total})")
    return lines


def catalog_lines(area: str | None = None) -> list[str]:
    counts = count_by_severity()
    lines = [f"규칙 {RULE_COUNT}종 (막음 {counts[BLOCK]} · 주의 {counts[WARN]} · "
             f"참고 {counts[NOTE]} · 확인 {counts[HOLD]})"]
    areas = [area] if area else list(AREA_ORDER)
    by_area = count_by_area()
    lines.append("영역: " + " · ".join(f"{a}({by_area[a]})" for a in AREA_ORDER))
    for a in areas:
        rules = [r for r in RULES.values() if r.area == a]
        lines.append(f"\n## {a} — {AREA_LABEL[a]} ({len(rules)})")
        for r in rules:
            fix = " · 자동수정" if r.fixable else ""
            lines.append(f"  {r.id} [{r.severity}]{fix} — {r.summary}")
    return lines


def explain_lines(rule_id: str) -> list[str]:
    rule = RULES.get(rule_id)
    if rule is None:
        return [f"모르는 규칙: {rule_id}"]
    return [f"{rule.id} — {rule.summary}",
            f"영역: {rule.area} ({AREA_LABEL[rule.area]})",
            f"심각도: {rule.severity}",
            f"자동 수정: {'있음' if rule.fixable else '없음'}"]


def documents_lines(bundle: Bundle) -> list[str]:
    lines = []
    for doc in bundle.all_docs():
        s = doc_summary(doc)
        lines.append(f"  {s['file']} — {s['format']} {s['spec_version'] or '-'} · "
                     f"컴포넌트 {s['components']} · 패키지 {s['packages']} · {doc.size}바이트")
    if bundle.has_baseline():
        lines.append("  — 기준선 —")
        for name in sorted(bundle.baseline):
            doc = bundle.baseline[name]
            lines.append(f"  baseline/{name} — {doc.format} {doc.spec_version or '-'} · {doc.size}바이트")
    return lines


def compare_lines(comp: dict) -> list[str]:
    lines = [
        f"점수 {comp['score_before']} → {comp['score_after']} · "
        f"판정 {VERDICT_LABEL[comp['verdict_before']]} → {VERDICT_LABEL[comp['verdict_after']]}",
        f"규칙 {comp['before_rules_hit']}종 → {comp['after_rules_hit']}종 · "
        f"해결 {comp['resolved_rule_count']}종({comp['resolved_findings']}건) · "
        f"새로 생김 {comp['new_rule_count']}종({comp['new_findings']}건)",
    ]
    if comp["resolved_rules"]:
        lines.append("해결: " + ", ".join(comp["resolved_rules"][:40]) +
                     (f" … 외 {len(comp['resolved_rules']) - 40}종" if len(comp["resolved_rules"]) > 40 else ""))
    if comp["new_rules"]:
        lines.append("새로 생김: " + ", ".join(comp["new_rules"][:40]))
    if comp["remaining_rules"]:
        lines.append("남은 규칙: " + ", ".join(comp["remaining_rules"][:40]))
    return lines


def overview_lines() -> list[str]:
    counts = count_by_severity()
    by_area = count_by_area()
    return [
        "sbom-guard — SBOM(CycloneDX·SPDX)을 내보내기 전에 읽는 MCP",
        "",
        "하는 일",
        "  · CycloneDX JSON(1.2~1.7)과 SPDX JSON(2.2·2.3)을 직접 읽어 컴포넌트·의존성 그래프·",
        "    라이선스 식·해시·VEX·compositions 를 살핀다. XML·tag-value·SPDX 3.x 는 판정하지 않고 보류(hold).",
        f"  · 규칙 {RULE_COUNT}종: " + " · ".join(f"{a} {by_area[a]}" for a in AREA_ORDER),
        f"    (막음 {counts[BLOCK]} · 주의 {counts[WARN]} · 참고 {counts[NOTE]} · 확인 {counts[HOLD]})",
        "  · 점수 = 100 − 25×막음 − 8×주의. 막음이나 확인이 있으면 보류(exit 2).",
        "  · 고칠 수 있는 것만 새 폴더에 고쳐 쓴다: $schema·bomFormat·버전, 빠진 bom-ref,",
        "    폐기된 SPDX id·대소문자, 해시 표기, 자기 참조·중복 간선·purl 별칭 참조.",
        "    없는 timestamp·supplier·license 를 지어내지 않는다.",
        "  · 읽기 전용 · 네트워크 없음 · 아무것도 실행하지 않는다. 런타임 의존성은 mcp 뿐.",
        "",
        "하지 않는 일",
        "  · CVE 조회·OSV 매칭(네트워크를 쓰지 않는다) · 라이선스의 법률 해석",
        "  · XML·tag-value·SPDX 3.x · CycloneDX 이외 형식",
        "  · 서명 검증 · 파일의 실제 해시를 다시 계산하지 않는다(문서 안 값을 검사만)",
    ]


def graph_lines(rep, limit: int = 30) -> list[str]:
    lines = [f"bom-ref {len(rep.known)}개 · 간선 {sum(len(v) for v in rep.adjacency.values())}개 · "
             f"가장 긴 사슬 {rep.max_depth}단 · 뿌리 {rep.root or '(없음)'}"]
    if rep.cycles:
        lines.append("순환:")
        for c in rep.cycles[:limit]:
            lines.append("  " + " → ".join(c))
    if rep.unknown_refs:
        lines.append(f"모르는 ref {len(rep.unknown_refs)}건: " +
                     ", ".join(r for _, r in rep.unknown_refs[:limit]))
    if rep.dangling:
        lines.append(f"끊긴 dependsOn {len(rep.dangling)}건: " +
                     ", ".join(f"{r}→{t}" for _, r, t in rep.dangling[:limit]))
    if rep.unlisted:
        lines.append(f"그래프에 없는 컴포넌트 {len(rep.unlisted)}개: " + ", ".join(rep.unlisted[:limit]))
    if rep.root:
        lines.append(f"뿌리에서 닿지 않음 {len(rep.unreachable)}개" +
                     (": " + ", ".join(rep.unreachable[:limit]) if rep.unreachable else ""))
    return lines
