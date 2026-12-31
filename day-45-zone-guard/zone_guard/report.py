"""텍스트 보고 — 사람이 읽는 줄들 (CLI·MCP 가 같이 쓴다)."""

from __future__ import annotations

from .audit import AuditComparison, AuditResult, VERDICT_LABEL
from .finding import Finding
from .rule_defs import (AREA_ORDER, AREA_TITLE, BLOCK, HOLD, NOTE, RULE_COUNT, RULES,
                        SEVERITY_LABEL, SEVERITY_ORDER, WARN, counts_by_area,
                        counts_by_severity)
from .zone import Zone

MARK = {BLOCK: "■", WARN: "▲", NOTE: "·", HOLD: "?"}


def header(zone: Zone, result: AuditResult) -> str:
    s = result.stats
    return (f"{zone.name} · origin {zone.origin} · apex {zone.apex} · "
            f"레코드 {s.get('records', 0):,} · 이름 {s.get('owners', 0):,} · "
            f"RRset {s.get('rrsets', 0):,} · 타입 {s.get('types', 0)}")


def finding_line(f: Finding) -> str:
    where = []
    if f.line is not None:
        where.append(f"line {f.line}")
    if f.owner:
        where.append(f.owner)
    tail = f" ({' · '.join(where)})" if where else ""
    detail = f" — {f.detail}" if f.detail else ""
    return f"{MARK[f.severity]} [{f.rule}] {RULES[f.rule].title}{detail}{tail}"


def finding_lines(result: AuditResult, limit: int = 20, offset: int = 0) -> list[str]:
    items = result.findings[offset:offset + limit] if limit else result.findings[offset:]
    lines = [finding_line(f) for f in items]
    rest = len(result.findings) - offset - len(items)
    if rest > 0:
        lines.append(f"  … 나머지 {rest}건 (offset+limit 로 더 보기)")
    return lines


def area_lines(result: AuditResult) -> list[str]:
    per: dict[str, dict[str, int]] = {a: {s: 0 for s in SEVERITY_ORDER} for a in AREA_ORDER}
    for f in result.findings:
        per[f.area][f.severity] += 1
    lines = []
    for area in AREA_ORDER:
        c = per[area]
        total = sum(c.values())
        lines.append(f"  {area:8} {AREA_TITLE[area]:12} "
                     f"막음 {c[BLOCK]:3} · 주의 {c[WARN]:3} · 참고 {c[NOTE]:3} · 확인 {c[HOLD]:2} (합 {total})")
    return lines


def grouped_lines(result: AuditResult, limit: int = 20) -> list[str]:
    agg: dict[str, list[Finding]] = {}
    for f in result.findings:
        agg.setdefault(f.rule, []).append(f)
    ordered = sorted(agg.items(), key=lambda kv: (SEVERITY_ORDER.index(RULES[kv[0]].severity),
                                                   AREA_ORDER.index(RULES[kv[0]].area), -len(kv[1])))
    lines = []
    for rule_id, fs in ordered[:limit]:
        r = RULES[rule_id]
        sample = fs[0]
        where = f" · 예: line {sample.line} {sample.owner or ''}".rstrip()
        lines.append(f"{MARK[r.severity]} [{rule_id}] ×{len(fs)} {r.title}{where}")
    if len(ordered) > limit:
        lines.append(f"  … 나머지 규칙 {len(ordered) - limit}종")
    return lines


def compare_lines(cmp: AuditComparison) -> list[str]:
    lines = [
        f"점수 {cmp.before_score} → {cmp.after_score} · "
        f"판정 {VERDICT_LABEL[cmp.before_verdict]} → {VERDICT_LABEL[cmp.after_verdict]}",
        f"막음 {cmp.before_counts[BLOCK]} → {cmp.after_counts[BLOCK]} · "
        f"주의 {cmp.before_counts[WARN]} → {cmp.after_counts[WARN]} · "
        f"참고 {cmp.before_counts[NOTE]} → {cmp.after_counts[NOTE]} · "
        f"확인 {cmp.before_counts[HOLD]} → {cmp.after_counts[HOLD]}",
        f"해결 {len(cmp.resolved_rules)}종(지적 {cmp.resolved_findings}건) · "
        f"새로 생김 {len(cmp.new_rules)}종(지적 {cmp.new_findings}건) · "
        f"남음 {len(cmp.remaining_rules)}종",
    ]
    for rule_id in cmp.resolved_rules[:12]:
        lines.append(f"  - 해결 [{rule_id}] {RULES[rule_id].title}")
    if len(cmp.resolved_rules) > 12:
        lines.append(f"  … 해결 외 {len(cmp.resolved_rules) - 12}종")
    for rule_id in cmp.new_rules[:12]:
        lines.append(f"  + 새로 [{rule_id}] {RULES[rule_id].title}")
    if len(cmp.new_rules) > 12:
        lines.append(f"  … 새로 외 {len(cmp.new_rules) - 12}종")
    for rule_id in cmp.remaining_rules[:8]:
        lines.append(f"  ~ 남음 [{rule_id}] {RULES[rule_id].title}")
    if len(cmp.remaining_rules) > 8:
        lines.append(f"  … 남음 외 {len(cmp.remaining_rules) - 8}종")
    return lines


def catalog_lines(area: str | None = None) -> list[str]:
    sev = counts_by_severity()
    lines = [f"규칙 {RULE_COUNT}종 — 막음 {sev[BLOCK]} · 주의 {sev[WARN]} · 참고 {sev[NOTE]} · 확인 {sev[HOLD]}"]
    per_area = counts_by_area()
    lines.append("영역: " + " · ".join(f"{a} {per_area[a]}" for a in AREA_ORDER))
    lines.append("")
    for a in AREA_ORDER:
        if area and a != area:
            continue
        lines.append(f"## {a} — {AREA_TITLE[a]} ({per_area[a]})")
        for rule_id, rule in RULES.items():
            if rule.area != a:
                continue
            fix = " [자동수정]" if rule.fixable else ""
            lines.append(f"  {MARK[rule.severity]} {rule_id:32} {rule.title}{fix}")
    return lines


def explain_lines(rule_id: str) -> list[str]:
    r = RULES[rule_id]
    lines = [
        f"{rule_id} — {r.title}",
        f"영역: {r.area} ({AREA_TITLE[r.area]})",
        f"심각도: {r.severity} ({SEVERITY_LABEL[r.severity]})",
        f"자동수정: {'가능 — 새 파일에만 쓴다' if r.fixable else '없음'}",
    ]
    return lines


def overview_lines() -> list[str]:
    sev = counts_by_severity()
    return [
        "zone-guard — DNS 마스터 존 파일을 내보내기 전에 읽는 MCP (읽기 전용 · 네트워크 없음 · 실행 없음)",
        f"규칙 {RULE_COUNT}종 (막음 {sev[BLOCK]} · 주의 {sev[WARN]} · 참고 {sev[NOTE]} · 확인 {sev[HOLD]}) · 영역 {len(AREA_ORDER)}개",
        "점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류, 주의만 있으면 주의, 아니면 통과",
        "",
        "읽는 것: 마스터 파일 문법($ORIGIN·$TTL·괄호·따옴표·이스케이프), SOA, NS, 위임·글루, CNAME/DNAME,",
        "  A/AAAA, MX, TXT(SPF·DMARC), CAA, SRV, PTR, DS/DNSKEY/RRSIG/NSEC3PARAM, ZONEMD, TLSA, SSHFP",
        "하지 않는 것: DNS 조회(네트워크 없음) · 서명 검증(암호 계산 안 함) · $INCLUDE/$GENERATE 펼치기(확인으로 남김)",
        "  · TTL·레코드 값을 지어내지 않음 · 원본 파일을 고치지 않음(새 파일만)",
    ]
