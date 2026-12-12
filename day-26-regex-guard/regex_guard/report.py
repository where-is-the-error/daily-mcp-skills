"""사람이 읽는 보고서 — 터미널·MCP 응답 모두 같은 문장을 쓴다."""

from __future__ import annotations

from . import ast, rules
from .audit import AuditReport, PatternReport

MARK = {"block": "■", "warn": "▲", "info": "·"}


def header(report: AuditReport) -> str:
    counts = report.severity_counts()
    verdicts = report.pattern_verdicts()
    return (f"점수 {report.score}/100 · 판정 {report.verdict} "
            f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}) · "
            f"패턴 {len(report.patterns)}개 "
            f"(통과 {verdicts.get('통과', 0)} · 주의 {verdicts.get('주의', 0)} · "
            f"보류 {verdicts.get('보류', 0)})")


def render_summary(report: AuditReport, limit: int = 12) -> str:
    lines = [header(report)]
    measured = report.measured_curves()
    if measured:
        slow = [r for r in measured if r.measured and r.measured.cls != "fast"]
        lines.append(f"실측 {len(measured)}개 · 느려진 것 {len(slow)}개")
    bad = [f for f in report.findings if f.severity in ("block", "warn")]
    seen: set[str] = set()
    shown = 0
    for finding in bad:
        if finding.rule in seen:
            continue
        seen.add(finding.rule)
        rule = rules.RULES_BY_ID[finding.rule]
        lines.append(f"{MARK[finding.severity]} {rule.title} — {finding.pattern}: {finding.detail}")
        if finding.evidence:
            lines.append(f"    증거 {finding.evidence}")
        shown += 1
        if shown >= limit:
            break
    if not bad:
        lines.append("막음·주의 없음")
    return "\n".join(lines)


def render_patterns(report: AuditReport) -> str:
    lines = []
    width = max((len(r.unit.name) for r in report.patterns), default=8)
    for item in report.patterns:
        measured = item.measured.cls if item.measured else "-"
        lines.append(f"{item.verdict:>2}  {item.unit.name:<{width}}  "
                     f"{item.unit.pattern[:44]:<44} {item.unit.flag_letters() or '-':<4} "
                     f"{item.unit.where:<9} 실측 {measured}")
    return "\n".join(lines)


def render_findings(report: AuditReport, items, limit: int = 50) -> str:
    lines = []
    for finding in items[:limit]:
        rule = rules.RULES_BY_ID.get(finding.rule)
        title = rule.title if rule else finding.rule
        lines.append(f"{MARK.get(finding.severity, '·')} [{finding.rule}] {finding.pattern} — "
                     f"{title}: {finding.detail}")
        if finding.evidence:
            lines.append(f"    증거: {finding.evidence}")
    if len(items) > limit:
        lines.append(f"… 외 {len(items) - limit}건")
    if not items:
        lines.append("해당 없음")
    return "\n".join(lines)


def _ast_summary(item: PatternReport) -> list[str]:
    if not item.ok:
        return ["파싱 실패 — 아래 오류를 고친 뒤 다시 잰다"]
    parsed = item.parsed
    root = parsed.root
    lines = [f"축약: {ast.render(root)}",
             f"플래그: {', '.join(parsed.flag_names()) or '없음'} · 용도: {item.unit.where}",
             f"빈 문자열 {'통과' if ast.nullable(root) else '불가'} · "
             f"길이 {ast.min_len(root)}~{ast.max_len(root) if ast.max_len(root) is not None else '∞'} · "
             f"반복 겹침 {ast.star_height(root)} · 그룹 {ast.group_count(root)}"]
    alphabet = ast.alphabet(root)
    lines.append(f"받는 문자 {alphabet.size():,}종 · 예: "
                 + " ".join(repr(s) for s in alphabet.samples(5)))
    return lines


def render_pattern(report: AuditReport, query: str) -> str:
    item = report.resolve(query)
    if item is None:
        matches = [r for r in report.patterns if query in r.unit.name]
        if not matches:
            return f"패턴을 찾지 못했습니다: {query}"
        item = matches[0]
    lines = [f"{item.unit.name} — {item.verdict}",
             f"패턴: {item.unit.pattern}",
             f"출처: {item.unit.source or '-'}"]
    if not item.ok:
        lines.append(f"오류: {item.parsed.error}")
        lines.extend(_ast_summary(item))
        return "\n".join(lines)
    lines.extend(_ast_summary(item))
    if item.candidates:
        lines.append("정적 후보:")
        for candidate in item.candidates:
            lines.append(f"  {MARK[candidate.severity]} {candidate.kind} {candidate.label} — "
                         f"{candidate.note} (겹친 문자 `{candidate.loop.sample() or '?'}`)")
    if item.measured:
        curve = item.measured
        runs = " · ".join(
            f"{r.length}글자 {'중단' if r.seconds is None else f'{r.seconds * 1000:.1f}ms'}"
            for r in curve.runs)
        lines.append(f"실측: {curve.cls} (기울기 {curve.slope:.1f}) — {runs} [{curve.method}]")
        if curve.witness:
            preview = curve.witness[:40].replace("\n", "\\n")
            lines.append(f"  입력 예: {preview!r} (총 {len(curve.witness)}자)")
    if item.findings:
        lines.append("걸린 것:")
        for finding in item.worst_findings(limit=12):
            rule = rules.RULES_BY_ID[finding.rule]
            lines.append(f"  {MARK[finding.severity]} {finding.rule} — {rule.title}: {finding.detail}")
            if finding.evidence:
                lines.append(f"      증거 {finding.evidence}")
    if item.fixes:
        good = [f for f in item.fixes if f.equivalent]
        lines.append("고치기 후보:")
        for fix in item.fixes[:6]:
            mark = "적용 가능" if fix.equivalent else ("매칭 달라짐" if fix.equivalent is False else "확인 안 함")
            lines.append(f"  · {fix.kind}: {fix.pattern} ({mark}, 샘플 {fix.checked}개)")
    return "\n".join(lines)


def render_measure(report: AuditReport, limit: int = 20) -> str:
    items = report.measured_curves()
    if not items:
        return "실측한 패턴이 없습니다 (후보 없음 또는 measure_mode=none)"
    lines = [f"실측 {len(items)}개 — 길이별 시간"]
    for item in items[:limit]:
        curve = item.measured
        assert curve is not None
        runs = " ".join(
            f"{r.length}:{'중단' if r.seconds is None else f'{r.seconds * 1000:.1f}ms'}"
            for r in curve.runs)
        lines.append(f"  {item.unit.name:<24} {curve.cls:<11} {runs}")
    return "\n".join(lines)


def render_attack(result: dict) -> str:
    if "error" in result:
        return f"파싱 오류: {result['error']}"
    lines = [f"{result['name']} — {result['measured']['class']} (기울기 {result['measured']['slope']})",
             result["summary"]]
    for run in result["measured"]["runs"]:
        lines.append(f"  {run['length']}글자: {run['ms']}ms ({run['status']})")
    if result["witness"]:
        lines.append(f"입력: {result['witness']!r}")
    if result["candidates"]:
        lines.append("정적 후보: " + ", ".join(c["kind"] for c in result["candidates"]))
    return "\n".join(lines)


def render_fix(report: AuditReport, query: str) -> str:
    item = report.resolve(query)
    if item is None:
        return f"패턴을 찾지 못했습니다: {query}"
    if not item.fixes:
        return f"{item.unit.name} — 제안할 수정이 없습니다"
    lines = [f"{item.unit.name} — 수정 후보 {len(item.fixes)}개"]
    for fix in item.fixes:
        mark = "적용 가능" if fix.equivalent else (
            "매칭 달라짐" if fix.equivalent is False else "확인 안 함(의도한 변경)")
        lines.append(f"{mark} [{fix.kind}] {fix.pattern}")
        lines.append(f"   {fix.note} · 샘플 {fix.checked}개 대조"
                     + (f" · 달라진 입력 {fix.differences[:2]}" if fix.differences else ""))
    return "\n".join(lines)


def render_compare(result: dict) -> str:
    before, after = result["before"], result["after"]
    lines = [f"전 {before['score']}/100 {before['verdict']} → 후 {after['score']}/100 {after['verdict']}",
             f"해결된 규칙 {len(result['resolved'])}: " + ", ".join(result["resolved"][:12]),
             f"남은 규칙 {len(result['remaining'])}: " + ", ".join(result["remaining"][:12])]
    if result["introduced"]:
        lines.append("새로 생긴 규칙: " + ", ".join(result["introduced"]))
    if result["lost_matches"]:
        lines.append(f"바뀐 매칭 {len(result['lost_matches'])}건 (before 통과 → after 거절, 의도한 강화): " +
                     ", ".join(str(x.get("name")) for x in result["lost_matches"][:8]))
    else:
        lines.append("바뀐 매칭 0건 (샘플 기준)")
    return "\n".join(lines)


def render_rules(area: str = "") -> str:
    table = rules.counts()
    lines = []
    for name in rules.AREAS:
        if area and name != area:
            continue
        row = table.get(name, {"block": 0, "warn": 0, "info": 0, "total": 0})
        lines.append(f"{name:>4} — 막음 {row['block']} · 주의 {row['warn']} · 참고 {row['info']} "
                     f"(합 {row['total']})")
        for rule in rules.catalog(area=name):
            lines.append(f"   [{rule.severity}] {rule.id} — {rule.title}")
    total = sum(row["total"] for row in table.values())
    lines.append(f"합계 {total}종")
    return "\n".join(lines)


def render_rule(rule_id: str) -> str:
    rule = rules.RULES_BY_ID.get(rule_id)
    if rule is None:
        return f"규칙 없음: {rule_id}"
    lines = [f"{rule.id} [{rule.severity}] {rule.title} ({rule.area})",
             f"왜: {rule.why}", f"고치기: {rule.fix}"]
    if rule.fine_when:
        lines.append(f"괜찮을 때: {rule.fine_when}")
    return "\n".join(lines)


def render_overview(report: AuditReport) -> str:
    lines = [header(report), f"읽은 것: {report.ruleset.path or report.ruleset.name}",
             f"걸린 시간: {report.seconds * 1000:.0f}ms · 실측 방식: {report.measure_mode}"]
    areas = report.area_counts()
    if areas:
        lines.append("영역별: " + " · ".join(
            f"{area} {row['block']}/{row['warn']}/{row['info']}" for area, row in areas.items()))
    lines.append("")
    lines.append("이 도구가 모르는 것:")
    lines.append("  · 입력이 실제로 어디서 오는지(사용자 입력인지 신뢰된 데이터인지)")
    lines.append("  · 매칭 엔진의 내부 상태(스레드 타임아웃·인터프리터 종류·PyPy)")
    lines.append("  · 32글자보다 긴 입력에서의 폭발(측정은 짧은 입력으로 한다)")
    lines.append("  · 패턴이 '옳은지'(업무 규칙) — 무엇이 통과하는지만 잰다")
    lines.append("  · 다른 엔진(PCRE·JS·Java)의 문법 차이")
    return "\n".join(lines)
