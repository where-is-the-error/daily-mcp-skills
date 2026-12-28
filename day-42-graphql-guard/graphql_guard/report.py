"""Text reports — what the CLI and the MCP tools print."""

from __future__ import annotations

import json

from . import ast as A
from . import schema as S
from .audit import AuditResult, compare_audits
from .bundle import Bundle
from .diff import Change
from .finding import BLOCK, HOLD, NOTE, WARN, Finding
from .fix import PlanItem
from .metrics import OperationMetrics
from .rule_defs import AREA_KO, AREA_ORDER, RULES, RULE_ORDER, SEVERITY_KO, count_by_area, count_by_severity

LIMITATIONS = [
    "아무것도 실행하지 않는다 — 서버·해석기·DB 를 부르지 않고 스키마와 문서만 읽는다",
    "응답 크기·실제 실행 시간·리졸버 N+1(코드 안 DataLoader 여부)은 판정하지 않는다",
    "정적 비용은 정책 default_list_size(기본 10)와 리터럴·변수 기본값으로 계산하고 런타임 변수 값은 알 수 없다",
    "필드 병합 충돌은 간이 규칙(응답 모양·필드·인자)으로 보고, 커스텀 스칼라 내부 값 검증은 하지 않는다",
    "기준선(baseline.graphql) 이 없으면 호환성 비교는 '확인(hold)' 으로 남긴다",
    "인가(authz)·리졸버 권한·스키마 밖 게이트웨이 설정은 판정하지 않는다",
]


def json_dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)


def header(bundle: Bundle, result: AuditResult | None = None) -> str:
    parts: list[str] = []
    if result is not None and result.schema is not None:
        st = result.schema_stats
        by = st.get("by_kind", {})
        parts.append(
            f"스키마: 타입 {st.get('types', 0)} (객체 {by.get('OBJECT', 0)} · 인터페이스 {by.get('INTERFACE', 0)} · "
            f"유니온 {by.get('UNION', 0)} · enum {by.get('ENUM', 0)} · input {by.get('INPUT_OBJECT', 0)} · "
            f"스칼라 {by.get('SCALAR', 0)}) · 필드 {st.get('fields', 0)} · 인자 {st.get('args', 0)}")
    elif bundle.schema_text is not None:
        parts.append("스키마: 파싱 전")
    else:
        parts.append("스키마 없음")
    parts.append(f"오퍼레이션 파일 {len(bundle.operations)}개")
    if result is not None:
        parts.append(f"오퍼레이션 {result.operations_total}개(파싱 {result.operations_parsed})")
    parts.append("기준선 있음" if bundle.baseline_text is not None else "기준선 없음")
    parts.append("정책 " + (result.policy.summary() if result is not None else ("있음" if bundle.has_policy_file else "기본값")))
    return " · ".join(parts)


def finding_line(f: Finding) -> str:
    where = f.where()
    return f"  [{f.rule}] {f.message}" + (f" ({where})" if where else "")


def finding_lines(result: AuditResult, limit: int | None = 20, area: str | None = None,
                  severity: str | None = None) -> list[str]:
    out: list[str] = []
    for f in result.findings:
        if area and RULES[f.rule].area != area:
            continue
        if severity and f.severity != severity:
            continue
        out.append(finding_line(f))
        if limit is not None and len(out) >= limit:
            break
    return out


def grouped_lines(result: AuditResult, limit: int = 20) -> list[str]:
    lines: list[str] = []
    shown = 0
    for sev in (BLOCK, HOLD, WARN, NOTE):
        group = [f for f in result.findings if f.severity == sev]
        if not group:
            continue
        lines.append(f"── {SEVERITY_KO[sev]} {len(group)}건")
        for f in group:
            if shown >= limit:
                break
            lines.append(finding_line(f))
            shown += 1
        if shown >= limit:
            break
    return lines


def audit_text(bundle: Bundle, result: AuditResult, limit: int = 20, grouped: bool = False) -> str:
    lines = [header(bundle, result), result.summary_line()]
    if grouped:
        lines.extend(grouped_lines(result, limit=limit))
    else:
        lines.extend(finding_lines(result, limit=limit))
        rest = len(result.findings) - limit
        if rest > 0:
            lines.append(f"  … 나머지 {rest}건은 findings 로 봅니다")
    if result.metrics:
        lines.append("오퍼레이션: " + " · ".join(
            f"{m.name} (깊이 {m.depth}, 비용 {m.complexity}, 별칭 {m.aliases})" for m in result.metrics[:6])
            + (" …" if len(result.metrics) > 6 else ""))
    if bundle.baseline_text is not None and result.diff_changes:
        dc = result.diff_counts()
        lines.append(f"기준선 대비: breaking {dc['breaking']} · dangerous {dc['dangerous']} · compatible {dc['compatible']}")
    lines.append("한계: " + " · ".join(LIMITATIONS[:3]))
    return "\n".join(lines)


def metrics_text(result: AuditResult) -> str:
    if not result.metrics:
        return "오퍼레이션이 없습니다"
    lines = ["이름 · 종류 · 깊이 · 비용 · 별칭 · 루트 · 최대 목록값 · 목록중첩 · 필드 · introspection · 파일:줄"]
    for m in result.metrics:
        lines.append(
            f"{m.name} · {m.kind} · 깊이 {m.depth} · 비용 {m.complexity} · 별칭 {m.aliases} · "
            f"루트 {m.root_fields} · 목록값 {m.max_list_value if m.max_list_value is not None else '-'} · "
            f"중첩 {m.list_nesting} · 필드 {m.fields} · introspection {'예' if m.introspection else '아니오'} · "
            f"{m.file}:{m.line}")
    return "\n".join(lines)


def diff_changes_text(changes: list[Change], limit: int = 30) -> str:
    if not changes:
        return "호환성 변화가 없습니다 (또는 기준선이 없습니다)"
    counts = {"breaking": 0, "dangerous": 0, "compatible": 0}
    for c in changes:
        counts[c.kind] = counts.get(c.kind, 0) + 1
    lines = [f"breaking {counts['breaking']} · dangerous {counts['dangerous']} · compatible {counts['compatible']}"]
    shown = 0
    for kind in ("breaking", "dangerous", "compatible"):
        group = [c for c in changes if c.kind == kind]
        if not group:
            continue
        lines.append(f"── {kind} {len(group)}건")
        for c in group:
            if shown >= limit:
                break
            lines.append(f"  [{c.rule}] {c.message}")
            shown += 1
        if shown >= limit:
            lines.append(f"  … 나머지 {len(changes) - shown}건")
            break
    return "\n".join(lines)


def types_text(result: AuditResult, kind: str = "") -> str:
    if result.schema is None:
        return "스키마가 없습니다"
    lines: list[str] = []
    for t in sorted(result.schema.user_types(), key=lambda x: x.name):
        if kind and t.kind != kind:
            continue
        desc = (t.description or "").strip().split("\n")[0]
        lines.append(f"{t.kind:12s} {t.name} · 필드 {len(t.fields)} · enum값 {len(t.enum_values)}"
                     + (f" · {desc[:50]}" if desc else ""))
    if not lines:
        return "타입이 없습니다"
    return "\n".join(lines) + f"\n— {len(lines)}개"


def inspect_type_text(schema: S.SchemaModel, name: str) -> str:
    info = schema.get_type(name)
    if info is None or info.name.startswith("__"):
        raise ValueError(f"그런 타입이 없습니다: {name}")
    lines = [f"{S.KIND_KO.get(info.kind, info.kind)} {info.name} — {info.file}:{info.line}"]
    if info.description:
        lines.append("설명: " + info.description.strip().replace("\n", " "))
    if info.kind in (S.OBJECT, S.INTERFACE):
        if info.interfaces:
            lines.append("implements: " + ", ".join(info.interfaces))
        for fname in info.field_order:
            f = info.fields[fname]
            args = ""
            if f.arg_order:
                args = "(" + ", ".join(
                    f"{a}: {S.type_str(f.args[a].type)}" + (" = 기본값" if f.args[a].has_default else "")
                    for a in f.arg_order) + ")"
            dep = " @deprecated" + (f"({f.deprecated_reason})" if f.deprecated_reason else "") if f.deprecated else ""
            lines.append(f"  {fname}{args}: {S.type_str(f.type)}{dep}")
    elif info.kind == S.UNION:
        lines.append("= " + " | ".join(info.union_types))
    elif info.kind == S.ENUM:
        for v in info.enum_order:
            ev = info.enum_values[v]
            dep = " @deprecated" if ev.deprecated else ""
            lines.append(f"  {v}{dep}" + (f" — {ev.description.strip()}" if ev.description else ""))
    elif info.kind == S.INPUT_OBJECT:
        for fname in info.field_order:
            f = info.fields[fname]
            default = " = 기본값" if getattr(f, "has_default", False) else ""
            lines.append(f"  {fname}: {S.type_str(f.type)}{default}")
    elif info.kind == S.SCALAR:
        lines.append(f"  (스칼라)")
    return "\n".join(lines)


def find_field_text(schema: S.SchemaModel, query: str, limit: int = 30) -> str:
    q = query.strip()
    out: list[str] = []
    if "." in q:
        tname, fname = q.split(".", 1)
        for t in schema.user_types():
            if q.lower() in t.name.lower() or (t.name == tname):
                for f in t.fields.values():
                    if fname.lower() in f.name.lower():
                        out.append(f"{t.name}.{f.name}: {S.type_str(f.type)}")
        if not out:
            t = schema.get_type(tname)
            if t is not None and fname in t.fields:
                out.append(f"{t.name}.{fname}: {S.type_str(t.fields[fname].type)}")
    else:
        low = q.lower()
        for t in schema.user_types():
            if low in t.name.lower():
                out.append(f"type {t.name} ({S.KIND_KO.get(t.kind, t.kind)})")
            for f in t.fields.values():
                if low in f.name.lower():
                    out.append(f"{t.name}.{f.name}: {S.type_str(f.type)}")
                if len(out) >= limit * 3:
                    break
            if len(out) >= limit * 3:
                break
    if not out:
        return f"'{query}' 에 맞는 타입·필드가 없습니다"
    shown = out[:limit]
    return "\n".join(shown) + f"\n— {len(out)}개" + (f" (처음 {limit}개)" if len(out) > limit else "")


def catalog_text(area: str | None = None) -> str:
    sev_counts = count_by_severity()
    lines = [f"규칙 {len(RULES)}종 · 막음 {sev_counts[BLOCK]} · 주의 {sev_counts[WARN]} · "
             f"참고 {sev_counts[NOTE]} · 확인 {sev_counts[HOLD]}"]
    areas = [area] if area else AREA_ORDER
    by_area = count_by_area()
    for a in areas:
        rules = [RULES[r] for r in RULE_ORDER if RULES[r].area == a]
        lines.append(f"── {a} ({AREA_KO.get(a, a)}) {by_area.get(a, 0)}종")
        for r in rules:
            fix = " [자동]" if r.fixable else ""
            lines.append(f"  {r.id} · {SEVERITY_KO[r.severity]} · {r.title}{fix}")
    return "\n".join(lines)


def explain_text(rule: str) -> str:
    info = RULES[rule]
    return (f"{info.id} — {info.title}\n"
            f"영역: {info.area} ({AREA_KO.get(info.area, info.area)}) · 심각도: {SEVERITY_KO[info.severity]}"
            + (" · 자동 수정 가능" if info.fixable else "") + "\n"
            f"할 일: {info.hint}")


def plan_text(items: list[PlanItem]) -> str:
    if not items:
        return "걸린 규칙이 없습니다 — 고칠 것이 없습니다"
    auto = [i for i in items if i.auto]
    manual = [i for i in items if not i.auto]
    lines = [f"자동 수정 가능 {sum(i.count for i in auto)}건({len(auto)}종) · 사람 몫 {sum(i.count for i in manual)}건({len(manual)}종)"]
    if auto:
        lines.append("── 자동 (write_fixed 가 새 파일에 씀)")
        for i in auto:
            lines.append(f"  [{i.rule}] {i.count}건 · {i.title}")
    if manual:
        lines.append("── 사람 몫")
        for i in manual[:30]:
            lines.append(f"  [{i.rule}] {SEVERITY_KO[i.severity]} {i.count}건 · {i.title} — {i.hint}")
        if len(manual) > 30:
            lines.append(f"  … 나머지 {len(manual) - 30}종")
    return "\n".join(lines)


def compare_text(before: AuditResult, after: AuditResult) -> str:
    from .audit import compare_text as _ct
    return _ct(before, after)


def verification_text(steps: list[str]) -> str:
    return "검증 순서 (이 도구는 실행하지 않음):\n" + "\n".join("  " + s for s in steps)


def overview_text(tool_count: int) -> str:
    sev = count_by_severity()
    return (
        "graphql-guard — GraphQL 스키마·쿼리 문서를 배포 전에 읽는 MCP\n"
        f"규칙 {len(RULES)}종 (막음 {sev[BLOCK]} · 주의 {sev[WARN]} · 참고 {sev[NOTE]} · 확인 {sev[HOLD]}) · 툴 {tool_count}개\n"
        "읽는 것: SDL 스키마(구조·설계), 오퍼레이션 문서(검증·깊이·비용·별칭·목록 한도·introspection),\n"
        "  기준선 스키마 대비 breaking/dangerous/compatible 변화, policy.json 한도.\n"
        "  Apollo graphql-schema·graphql-operations·demand-control 지침과 오프라인 SDL 파서·호환성 분류 설계를 조합했습니다.\n"
        "하지 않는 것:\n"
        + "\n".join("  · " + x for x in LIMITATIONS)
        + "\n  · 스키마가 커스텀 스칼라 값을 검증하지 않고, 필드 병합 충돌은 간이 규칙만 본다"
        + "\n  · 원본 파일을 고치지 않는다 — 자동 수정은 새 폴더에만 쓴다"
    )


def unused_types_text(names: list[str]) -> str:
    if not names:
        return "루트에서 닿지 않는 타입이 없습니다"
    return "\n".join(f"  {n}" for n in names) + f"\n— {len(names)}개"


def validate_operation_text(findings: list[Finding], metrics: OperationMetrics | None = None) -> str:
    lines: list[str] = []
    if findings:
        lines.extend(finding_line(f) for f in findings[:30])
        if len(findings) > 30:
            lines.append(f"  … 나머지 {len(findings) - 30}건")
    else:
        lines.append("검증 오류가 없습니다")
    if metrics is not None:
        lines.append(f"지표: 깊이 {metrics.depth} · 정적 비용 {metrics.complexity} · 별칭 {metrics.aliases} · "
                     f"루트 필드 {metrics.root_fields} · 최대 목록값 {metrics.max_list_value if metrics.max_list_value is not None else '-'} · "
                     f"목록 중첩 {metrics.list_nesting} · introspection {'예' if metrics.introspection else '아니오'}")
    return "\n".join(lines)
