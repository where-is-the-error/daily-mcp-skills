"""보고서 — 사람이 읽는 텍스트로 Finding·diff·카탈로그를 찍는다."""

from __future__ import annotations

from .audit import AuditResult, VERDICT_LABEL
from .bundle import Bundle
from .diff import DiffResult, classify
from .finding import Finding
from .rule_defs import AREA_LABEL, AREA_ORDER, RULES, RULE_COUNT, count_by_severity


def header(bundle: Bundle, result: AuditResult | None = None) -> str:
    model = bundle.model
    msgs = list(model.messages.values())
    fields = sum(len(m.fields) for m in msgs)
    enums = list(model.enums.values())
    values = sum(len(e.values) for e in enums)
    svcs = list(model.services.values())
    methods = sum(len(s.methods) for s in svcs)
    files = len(model.files) + len(bundle.errors)
    baseline = "기준선 있음" if bundle.has_baseline else "기준선 없음"
    return (f"파일 {files} · 메시지 {len(msgs)}(필드 {fields}) · enum {len(enums)}(값 {values}) · "
            f"서비스 {len(svcs)}(메서드 {methods}) · {baseline}")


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


def finding_lines(findings: list[Finding] | AuditResult, *, limit: int = 20, area: str | None = None,
                  severity: str | None = None, offset: int = 0) -> list[str]:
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


def diff_lines(result: DiffResult, *, limit: int = 30) -> list[str]:
    if not result.has_baseline:
        return ["기준선 대비: 비교 안 함 (기준선 없음 — 확인 hold)"]
    lines = [result.summary_line()]
    items = sorted(result.findings, key=lambda f: ({"breaking": 0, "dangerous": 1,
                                                    "hold": 2, "compatible": 3}[classify(f)],
                                                   f.rule, f.file, f.line))
    for f in items[:limit]:
        lines.append(f"  [{f.rule}] {f.message} ({f.where()})")
    rest = len(items) - limit
    if rest > 0:
        lines.append(f"  … 나머지 {rest}건")
    return lines


def catalog_lines(area: str | None = None) -> list[str]:
    counts = count_by_severity()
    lines = [f"규칙 {RULE_COUNT}종 (막음 {counts['block']} · 주의 {counts['warn']} · "
             f"참고 {counts['note']} · 확인 {counts['hold']})"]
    areas = [area] if area else list(AREA_ORDER)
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
    lines = [f"{rule.id} — {rule.summary}",
             f"영역: {rule.area} ({AREA_LABEL[rule.area]})",
             f"심각도: {rule.severity}",
             f"자동 수정: {'있음' if rule.fixable else '없음'}"]
    return lines


def overview_lines(bundle: Bundle | None = None) -> list[str]:
    counts = count_by_severity()
    lines = [
        "proto-guard — .proto / gRPC 스키마를 배포 전에 읽는 MCP",
        "",
        "하는 일",
        "  · proto2·proto3·edition 선언을 직접 파싱해 메시지·필드·enum·서비스 모델을 만든다",
        "  · 이름 해석(안쪽 스코프부터)·import 가시성(직접 import + public 사슬)·와이어 분류를 직접 계산",
        f"  · 규칙 {RULE_COUNT}종: 파일·import {sum(1 for r in RULES.values() if r.area == 'file')} · "
        f"메시지 {sum(1 for r in RULES.values() if r.area == 'message')} · enum {sum(1 for r in RULES.values() if r.area == 'enum')} · "
        f"서비스 {sum(1 for r in RULES.values() if r.area == 'service')} · AIP 설계 {sum(1 for r in RULES.values() if r.area == 'aip')} · "
        f"JSON 표면 {sum(1 for r in RULES.values() if r.area == 'json')} · 기준선 diff {sum(1 for r in RULES.values() if r.area == 'diff')}",
        f"  (막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['note']} · 확인 {counts['hold']})",
        "  · 점수 = 100 − 막음×25 − 주의×8 (0 아래로 안 내려감). 막음이나 확인이 있으면 보류, 주의만 있으면 주의",
        "  · 기준선(baseline/) 대비 breaking / dangerous / compatible 를 네 축(와이어·JSON·소스·동작)으로 분류",
        "  · 메시지를 JSON Schema(ProtoJSON 규칙)로, RPC 를 MCP 툴 입력 스키마로 투영",
        "  · 뜻이 보존되는 자동 수정만 새 폴더에 쓰고 다시 읽어 채점 (원본 불변)",
        "",
        "판정하지 않는 것",
        "  · protoc·buf·서버를 실행하지 않는다 — 실제 컴파일·직렬화·와이어 왕복은 밖에서 확인",
        "  · 런타임 동작(데드라인·재시도·상태 코드·인가·스트리밍 수명주기)은 스키마 밖",
        "  · 주석이 없는 표준 proto2/proto3 문법 일부(그룹·edition 기능 플래그)는 부분 검사",
        "  · 기준선이 없으면 호환성 비교는 '확인(hold)' — 통과로 바꾸지 않는다",
        "  · well-known·google/api import 는 파일 없이 이름만 안다 (타입 정의는 검사하지 않음)",
    ]
    if bundle is not None:
        lines.append("")
        lines.append("현재 묶음: " + header(bundle))
    return lines
