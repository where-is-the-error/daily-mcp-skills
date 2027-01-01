"""텍스트 보고 — 사람이 읽는 줄들 (CLI·MCP 가 같이 쓴다)."""

from __future__ import annotations

import json

from .actions import ActionDB, LEVEL_KO, LEVEL_ORDER, parse_pattern
from .arn import parse_arn
from .audit import AuditComparison, AuditResult, VERDICT_LABEL
from .conditions import parse_operator
from .finding import Finding
from .policy import CONTEXT_LABEL, KIND_LABEL, PolicyDoc
from .rule_defs import (
    AREA_ORDER,
    AREA_TITLE,
    BLOCK,
    HOLD,
    NOTE,
    RULE_COUNT,
    RULES,
    SEVERITY_LABEL,
    SEVERITY_ORDER,
    WARN,
    counts_by_area,
    counts_by_severity,
)

MARK = {BLOCK: "■", WARN: "▲", NOTE: "·", HOLD: "?"}


def header(doc: PolicyDoc, result: AuditResult) -> str:
    s = result.stats
    return (f"{doc.name} · {KIND_LABEL.get(result.kind, result.kind)} · "
            f"{result.context_label} (상한 {s.get('limit', 0):,}자) · 문장 {s.get('statements', 0)} "
            f"(Allow {s.get('allow', 0)} · Deny {s.get('deny', 0)}) · 액션 {s.get('action_entries', 0)} "
            f"· 리소스 {s.get('resources', 0)} · 크기 {s.get('size_chars', 0):,}자")


def finding_line(f: Finding) -> str:
    where = f.where()
    tail = f" ({where})" if where else ""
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
        lines.append(f"  {area:6} {AREA_TITLE[area]:8} "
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
        where = f" · 예: {sample.where()}".rstrip(" ·")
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
    return [
        f"{rule_id} — {r.title}",
        f"영역: {r.area} ({AREA_TITLE[r.area]})",
        f"심각도: {r.severity} ({SEVERITY_LABEL[r.severity]})",
        f"자동수정: {'가능 — 새 파일에만 쓴다' if r.fixable else '없음'}",
    ]


def overview_lines() -> list[str]:
    sev = counts_by_severity()
    return [
        "iam-guard — AWS IAM 정책 JSON 을 붙이기 전에 읽는 MCP (읽기 전용 · 오프라인 · 실행 없음)",
        f"규칙 {RULE_COUNT}종 (막음 {sev[BLOCK]} · 주의 {sev[WARN]} · 참고 {sev[NOTE]} · 확인 {sev[HOLD]}) · 영역 {len(AREA_ORDER)}개",
        "점수 = 100 − 막음×25 − 주의×8 · 막음·확인 있으면 보류, 주의만 있으면 주의, 아니면 통과",
        "",
        "읽는 것: JSON 문법·중복 키·크기 상한, 문장 구조(Effect·Action·Resource·Principal·Sid),",
        "  Action 이름(서비스 477 · 액션 24,104 · 접근 수준)과 와일드카드, ARN 모양, 정책 변수,",
        "  주체(계정·ARN·서비스 도메인·Federated), 신뢰 정책(혼동된 대리인·:aud·:sub),",
        "  조건 연산자·키·값(불리언·날짜·IP·SourceAccount·SourceArn), 권한 상승 조합",
        "하지 않는 것: AWS 호출·시뮬레이션 없음 · 실제 권한 평가 없음(정책만 읽는다) ·",
        "  다른 정책·SCP·경계와 합친 유효 권한은 계산하지 않는다 · 원본 파일을 고치지 않는다(새 파일만)",
    ]


# ------------------------------------------------------------------ 보고서들


def statement_lines(doc: PolicyDoc, limit: int = 20) -> list[str]:
    lines = []
    for st in doc.statements[:limit]:
        if st.node.kind != "object":
            lines.append(f"  #{st.index + 1} line {st.line}  (객체가 아니다: {st.node.kind})")
            continue
        effect = st.effect or "-"
        princ = ""
        if st.principals:
            vals = ", ".join(sorted({f"{pt}:{v}" for pt, v, _l in st.principals})[:3])
            more = " …" if len(st.principals) > 3 else ""
            princ = f" · {st.principal_key} {vals}{more}"
        cond = " · Condition 있음" if st.condition_node is not None else ""
        sid = ""
        hit = st.node.get("Sid")
        if hit and hit[2].kind == "string":
            sid = f" · Sid {hit[2].value}"
        lines.append(
            f"  #{st.index + 1} line {st.line}  {effect:5}  {st.action_key or '-'} {len(st.actions)}개"
            f"  {st.resource_key or '-'} {len(st.resources)}개{princ}{cond}{sid}")
    if len(doc.statements) > limit:
        lines.append(f"  … 나머지 {len(doc.statements) - limit}문장")
    return lines


def action_lines(doc: PolicyDoc, db: ActionDB, limit: int = 30) -> list[str]:
    lines: list[str] = []
    count = 0
    for st in doc.statements:
        for raw, line in st.actions:
            count += 1
            if len(lines) >= limit:
                continue
            pat = parse_pattern(raw)
            if pat.is_all:
                tail = f"전체 {len(db.list):,}개 액션" if db.list else "전체 액션"
            elif not pat.valid:
                tail = pat.error
            elif not db.list:
                tail = "(액션 표 없음)"
            elif not db.has_service(pat.service):
                tail = "모르는 서비스"
            elif pat.wildcard_kind == "":
                entry = db.lookup(f"{pat.service}:{pat.action}")
                if entry:
                    levels = "·".join(LEVEL_KO[c] for c in LEVEL_ORDER if c in entry.levels)
                    tail = f"{entry.name} [{levels}]"
                else:
                    tail = "모르는 액션"
            else:
                entries = db.expand(pat.service, pat.action)
                perm = sum(1 for e in entries if "P" in e.levels)
                tail = f"{len(entries)}개 액션" + (f" · 권한 관리 {perm}개" if perm else "")
            lines.append(f"  #{st.index + 1} line {line:4} {raw.strip()!r:34} → {tail}")
    if count > len(lines):
        lines.append(f"  … 나머지 {count - len(lines)}개")
    return lines


def wildcard_lines(doc: PolicyDoc, db: ActionDB, limit: int = 20) -> list[str]:
    lines: list[str] = []
    total = 0
    for st in doc.statements:
        for raw, line in st.actions:
            pat = parse_pattern(raw)
            if not (pat.is_all or (pat.valid and pat.has_wildcard)):
                continue
            total += 1
            if len(lines) >= limit:
                continue
            if pat.is_all:
                entries_n = len(db.list)
                perm = sum(1 for e in db.list if "P" in e.levels)
                desc = f"전체 {entries_n:,}개 액션 · 권한 관리 {perm}개"
            else:
                entries = db.expand(pat.service, pat.action)
                perm = sum(1 for e in entries if "P" in e.levels)
                desc = f"{len(entries)}개 액션 · 권한 관리 {perm}개"
                if not entries:
                    desc = "맞는 액션 없음"
            res = ", ".join(r.strip() for r in st.resource_values()[:2]) or "(Resource 없음)"
            lines.append(f"  #{st.index + 1} line {line:4} {raw.strip():16} → {desc} · {res}")
    lines.append(f"와일드카드 {total}개")
    if total > limit:
        lines.insert(limit, f"  … 나머지 {total - limit}개")
    return lines


def resource_lines(doc: PolicyDoc, limit: int = 20) -> list[str]:
    lines: list[str] = []
    total = 0
    for st in doc.statements:
        for raw, line in st.resources:
            total += 1
            if len(lines) >= limit:
                continue
            text = raw.strip()
            tail = ""
            if text.startswith("arn:"):
                parsed = parse_arn(text)
                tail = (f"  ({parsed.partition}:{parsed.service}:{parsed.region or '-'}:"
                        f"{parsed.account or '-'})") if parsed.ok else "  (ARN 아님)"
            lines.append(f"  #{st.index + 1} line {line:4} {text}{tail}")
    if total > len(lines):
        lines.append(f"  … 나머지 {total - len(lines)}개")
    lines.append(f"리소스 {total}개")
    return lines


def principal_lines(doc: PolicyDoc, limit: int = 30) -> list[str]:
    lines: list[str] = []
    total = 0
    for st in doc.statements:
        for ptype, value, line in st.principals:
            total += 1
            if len(lines) >= limit:
                continue
            kind = "*(문자열)" if ptype == "*" else ptype
            lines.append(f"  #{st.index + 1} line {line:4} {st.principal_key:10} {kind:12} {value}")
    if total == 0:
        return ["Principal 이 없다 (신원 정책이면 정상)"]
    if total > len(lines):
        lines.append(f"  … 나머지 {total - len(lines)}개")
    lines.append(f"주체 항목 {total}개")
    return lines


def condition_lines(doc: PolicyDoc, limit: int = 30) -> list[str]:
    lines: list[str] = []
    total = 0
    keys: set[str] = set()
    ops: set[str] = set()
    for st in doc.statements:
        node = st.condition_node
        if node is None or node.kind != "object":
            continue
        for op_key, _op_line, block in node.pairs or []:
            info = parse_operator(op_key)
            ops.add(info.canonical if info.valid else op_key)
            if block.kind != "object":
                continue
            for key, key_line, value_node in block.pairs or []:
                total += 1
                keys.add(key)
                if len(lines) >= limit:
                    continue
                value = json.dumps(value_node.to_plain(), ensure_ascii=False)
                lines.append(f"  #{st.index + 1} line {key_line:4} {op_key:28} {key:38} {value[:50]}")
    if total == 0:
        return ["Condition 이 없다"]
    if total > len(lines):
        lines.append(f"  … 나머지 {total - len(lines)}개")
    lines.append(f"조건 {total}개 · 키 {len(keys)}종 · 연산자 {len(ops)}종: {', '.join(sorted(ops))}")
    return lines


def trust_lines(doc: PolicyDoc) -> list[str]:
    lines = [f"신뢰 정책 — {doc.name} · 문장 {len(doc.statements)}"]
    for st in doc.statements:
        actions = ", ".join(a.strip() for a in st.action_values()) or "-"
        lines.append(f"  #{st.index + 1} {st.effect or '-'} {actions}")
        if not st.principals:
            lines.append("    주체 없음")
        for ptype, value, line in st.principals:
            kind = "*(문자열)" if ptype == "*" else ptype
            lines.append(f"    주체 {kind}: {value}")
        if st.condition_node is not None and st.condition_node.kind == "object":
            for op_key, _ol, block in st.condition_node.pairs or []:
                if block.kind == "object":
                    for key, _kl, val in block.pairs or []:
                        lines.append(f"    조건 {op_key} {key} = {json.dumps(val.to_plain(), ensure_ascii=False)[:60]}")
        else:
            lines.append("    조건 없음")
    return lines


def size_lines(doc: PolicyDoc) -> list[str]:
    size = doc.size_chars
    limit = doc.limit
    pct = size / limit * 100 if limit else 0
    bar_len = 30
    filled = int(round(min(1.0, pct / 100) * bar_len))
    bar = "█" * filled + "·" * (bar_len - filled)
    return [
        f"{doc.name} — {CONTEXT_LABEL[doc.context_resolved]} 상한 {limit:,}자 (공백 제외)",
        f"현재 {size:,}자 ({pct:.1f}%)  [{bar}]",
        f"남은 자리 {limit - size:,}자" if size <= limit else f"초과 {size - limit:,}자",
    ]
