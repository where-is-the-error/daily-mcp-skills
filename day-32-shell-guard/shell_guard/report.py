"""사람이 읽는 출력 — 모든 보고서 끝에 '판정하지 않는 것'을 붙인다."""

from __future__ import annotations

from . import rules as rules_mod
from .audit import Audit
from .fix import Comparison, FixResult

LIMITS = (
    "한계: 실제로 실행해 보지 않습니다(부작용 없음). 변수 값·명령 치환 결과·글롭이 "
    "맞는 파일·네트워크·권한은 판정하지 않습니다. 다른 파일을 source 하는 경우 그 "
    "안쪽은 보지 않습니다. 값이 없으면 인자 개수는 '모른다'로 남습니다."
)


def summary(audit: Audit) -> str:
    counts = audit.counts
    return (f"점수 {audit.score}/100 · 판정 {audit.verdict} "
            f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['note']})")


def header(audit: Audit) -> str:
    script = audit.script
    name = script.path.rsplit("/", 1)[-1] if script.path else "(조각)"
    floor = script.shebang or "셔뱅 없음"
    return (f"{name} · {script.line_count}줄 · 명령 {len(script.commands())}개 · "
            f"{floor}")


def area_table(audit: Audit) -> str:
    counts = audit.area_counts()
    rows = [f"{'영역':<8} {'막음':>4} {'주의':>4} {'참고':>4}"]
    for area in rules_mod.AREA_ORDER:
        row = counts[area]
        label = rules_mod.AREAS[area].split(" — ")[0]
        rows.append(f"{label:<8} {row['block']:>4} {row['warn']:>4} {row['note']:>4}")
    return "\n".join(rows)


def findings(audit: Audit, areas: list[str] | None = None, limit: int = 6,
             severity: str | None = None) -> str:
    selected = [f for f in audit.sorted_findings()
                if (not areas or f.area in areas) and (not severity or f.severity == severity)]
    if not selected:
        return "걸린 것이 없습니다."
    lines: list[str] = []
    current_area = None
    per_area: dict[str, int] = {}
    for finding in selected:
        if areas is None and finding.area != current_area:
            current_area = finding.area
            lines.append("")
            lines.append(f"{rules_mod.AREAS[finding.area]}")
        per_area[finding.area] = per_area.get(finding.area, 0) + 1
        if per_area[finding.area] > limit:
            continue
        spec = rules_mod.RULES[finding.rule]
        mark = rules_mod.SEVERITY_MARK[finding.severity]
        lines.append(f"{mark} [{finding.rule}] {finding.line}행 {spec.title}")
        if finding.detail:
            lines.append(f"    증거 {finding.detail}")
        if finding.evidence:
            lines.append(f"    줄   {finding.evidence.strip()}")
    hidden = sum(max(0, count - limit) for count in per_area.values())
    if hidden:
        lines.append(f"... {hidden}건 더 (limit 을 올리면 보입니다)")
    return "\n".join(lines).strip("\n")


def argv_report(audit: Audit, values: dict[str, str] | None = None) -> str:
    from .expand import predict

    lines = ["줄  argv (셸이 아니라 인자 배열로)               모르는 값"]
    for seg in audit.script.segments:
        if seg.is_control or not seg.argv:
            continue
        fields: list[str] = []
        unknown: list[str] = []
        notes: list[str] = []
        for word in seg.argv:
            prediction = predict(word, values or {})
            if prediction.unknown:
                unknown.extend(prediction.unknown_names)
            fields.extend(prediction.fields)
            if prediction.splittable:
                notes.append(word.raw)
        shown = " ".join(_quote_for_display(field) for field in fields) or "(빈 argv)"
        extra = f"   [쪼개질 수 있음: {' '.join(notes)}]" if notes else ""
        lines.append(f"{seg.line:>3}  {shown}{extra}"
                     f"{'   ' + ', '.join(unknown) if unknown else ''}")
    return "\n".join(lines)


def _quote_for_display(field: str) -> str:
    if field == "":
        return "''"
    if any(ch in field for ch in " \t*?$"):
        return "'" + field + "'"
    return field


def fix_report(result: FixResult) -> str:
    before, after = result.before, result.after
    lines = [f"before {summary(before)}"]
    lines.append(f"after  {summary(after)}")
    lines.append("")
    lines.append(f"자동으로 고친 것 {len(result.changes)}곳 · 규칙 {result.auto_count}종")
    for change in result.changes:
        rule = rules_mod.RULES[change.rule].title
        lines.append(f"■ {change.line}행 {rule}")
        lines.append(f"    전 {change.before.strip()}")
        lines.append(f"    후 {change.after.strip()}")
    if result.manual:
        lines.append("")
        lines.append(f"사람이 판단할 것 {len(result.manual)}종: " + ", ".join(result.manual))
    lines.append("")
    lines.append(LIMITS)
    return "\n".join(lines)


def compare_report(comparison: Comparison, values: dict[str, str] | None = None) -> str:
    lines = [f"before {summary(comparison.before)}",
             f"after  {summary(comparison.after)}",
             f"점수 차이 {comparison.score_delta:+d}"]
    if comparison.resolved:
        lines.append(f"해결된 규칙 {len(comparison.resolved)}종: " + ", ".join(comparison.resolved))
    if comparison.remaining:
        lines.append(f"남은 규칙 {len(comparison.remaining)}종: " + ", ".join(comparison.remaining))
    if comparison.introduced:
        lines.append(f"새로 생긴 규칙 {len(comparison.introduced)}종: " + ", ".join(comparison.introduced))
    if comparison.lost_lines:
        lines.append(f"사라진 줄 {len(comparison.lost_lines)}개:")
        for line in comparison.lost_lines[:8]:
            lines.append(f"    {line.strip()}")
    else:
        lines.append("사라진 줄 0")
    return "\n".join(lines)


def catalog(area: str = "") -> str:
    lines = []
    for name in ([area] if area else rules_mod.AREA_ORDER):
        if name not in rules_mod.AREAS:
            raise ValueError(f"그런 영역이 없습니다: {name}")
        lines.append(f"{rules_mod.AREAS[name]}")
        for rule in rules_mod.by_area(name):
            mark = rules_mod.SEVERITY_MARK[rule.severity]
            lines.append(f"  {mark} {rule.id} — {rule.title}")
        lines.append("")
    return "\n".join(lines).strip()


def explain(rule_id: str) -> str:
    rule = rules_mod.RULES.get(rule_id)
    if rule is None:
        raise ValueError(f"그런 규칙이 없습니다: {rule_id}")
    return (f"[{rule.id}] {rule.title}\n"
            f"영역 {rule.area} · 심각도 {rules_mod.SEVERITY_LABEL[rule.severity]}\n"
            f"왜: {rule.why}\n"
            f"괜찮은 때: {rule.fine_when}\n"
            f"고치기: {rule.fix}")
