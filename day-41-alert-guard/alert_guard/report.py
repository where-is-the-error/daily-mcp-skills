"""보고서 — 묶음을 사람이 읽는 줄로 만든다."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from . import alertmanager as AM
from . import audit as audit_mod
from . import promql as P
from .model import Bundle
from .rule_defs import (AREA_KO, AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, RULES, WARN,
                        catalog_lines, counts_by_area, severity_counts)

LIMITATIONS = [
    "아무것도 실행하지 않습니다 — Prometheus·Alertmanager·promtool·amtool 을 부르지 않고 텍스트만 읽습니다",
    "쿼리를 평가하지 않습니다 — 시계열 값·임계치의 적절함·알림이 정말 발화하는지는 판정하지 않습니다",
    "scrape_interval 을 주지 않으면 15초로 가정합니다 — 창 길이 경고는 그 가정 위에서 계산합니다",
    "다른 파일·다른 Prometheus 에서 만드는 녹화 규칙은 확인하지 못합니다 — '확인(hold)' 으로 남깁니다",
    "text/template 을 실제로 렌더링하지 않습니다 — 문법·변수·함수 이름·라벨 참조만 봅니다",
    "Alertmanager 의 모든 수신자 종류(email 외 telegram·discord 등)의 필수 필드를 전부 검사하지는 않습니다",
    "타임아웃·재시도·실제 발송 결과·침묵의 의도·알림 내용의 정확성은 판정하지 않습니다",
]


def header(bundle: Bundle) -> str:
    return bundle.summary()


def finding_line(f: audit_mod.Finding) -> str:
    loc = f" ({f.where})" if f.where else ""
    return f"  [{f.rule}] {f.detail}{loc}"


def finding_lines(result: audit_mod.AuditResult, limit: int | None = None, *,
                  area: str | None = None, severity: str | None = None) -> list[str]:
    items = result.findings
    if area:
        items = [f for f in items if RULES[f.rule].area == area]
    if severity:
        items = [f for f in items if f.severity == severity]
    items = sorted(items, key=lambda f: (audit_mod.SEVERITY_ORDER.get(f.severity, 9), f.rule, f.where or ""))
    if limit is not None:
        items = items[:limit]
    return [finding_line(f) for f in items]


def grouped_lines(result: audit_mod.AuditResult, limit: int | None = None) -> list[str]:
    out: list[str] = []
    for sev in (BLOCK, HOLD, WARN, NOTE):
        items = [f for f in result.findings if f.severity == sev]
        if not items:
            continue
        out.append(f"── {LABEL_KO[sev]} {len(items)}건")
        shown = items if limit is None else items[:limit]
        for f in shown:
            out.append(finding_line(f))
        if limit is not None and len(items) > limit:
            out.append(f"  … 외 {len(items) - limit}건")
    return out


def audit_text(bundle: Bundle, result: audit_mod.AuditResult, limit: int = 20,
               grouped: bool = False) -> str:
    lines = [header(bundle), result.summary_line()]
    lines.extend(grouped_lines(result, limit) if grouped else finding_lines(result, limit))
    lines.append("한계: " + " · ".join(LIMITATIONS[:3]))
    return "\n".join(lines)


def compare_text(before: audit_mod.AuditResult, after: audit_mod.AuditResult) -> str:
    diff = audit_mod.compare_results(before, after)
    lines = [f"전: {before.score}/100 · {before.verdict_ko()} → 후: {after.score}/100 · {after.verdict_ko()}",
             f"해결 {diff['resolved_count']}종 · 새로 생김 {diff['new_count']}종 · 남음 {diff['remaining_count']}종"]
    if diff["resolved"]:
        lines.append("  해결: " + ", ".join(diff["resolved"][:20]) + (" …" if len(diff["resolved"]) > 20 else ""))
    if diff["new"]:
        lines.append("  새로 생김: " + ", ".join(diff["new"][:20]))
    if diff["remaining"]:
        lines.append("  남음: " + ", ".join(diff["remaining"][:20]) + (" …" if len(diff["remaining"]) > 20 else ""))
    return "\n".join(lines)


def catalog_text(area: str | None = None) -> str:
    total = len(RULES)
    sc = severity_counts()
    lines = [f"규칙 {total}종 — 막음 {sc[BLOCK]} · 주의 {sc[WARN]} · 참고 {sc[NOTE]} · 확인 {sc[HOLD]}"]
    lines.append("영역: " + " · ".join(f"{AREA_KO[a]} {counts_by_area()[a]}" for a in AREA_ORDER))
    lines.extend(catalog_lines(area))
    return "\n".join(lines)


def explain_text(rule_id: str) -> str:
    rule = RULES[rule_id]
    return "\n".join([
        f"{rule.id} — {rule.title}",
        f"영역: {AREA_KO[rule.area]} ({rule.area}) · 심각도: {LABEL_KO[rule.severity]} (−{audit_mod.PENALTY[rule.severity]})",
        f"할 일: {rule.hint}",
        f"근거: {rule.basis}",
    ])


def overview_text(tool_count: int) -> str:
    sc = severity_counts()
    lines = [
        "alert-guard — Prometheus 규칙·Alertmanager 설정을 붙이기 전에 읽는 MCP (읽기 전용·네트워크 없음)",
        f"규칙 {len(RULES)}종 (막음 {sc[BLOCK]} · 주의 {sc[WARN]} · 참고 {sc[NOTE]} · 확인 {sc[HOLD]}) · 툴 {tool_count}개",
        "",
        "하는 일:",
        "  · 규칙 YAML — 그룹·알림·녹화 규칙, PromQL 식(Prometheus 파서가 거부하는 것과 정적 의미), 템플릿, 중복·의존·순환",
        "  · Alertmanager 설정 — 라우트 트리·매처·수신자·억제 규칙·시간 간격·기본값 상속",
        "  · 시뮬레이션 — 알림(라벨)이 어느 수신자·묶음으로 가는지, 침묵·억제되는지 (Alertmanager route.go·inhibit.go 규칙 그대로)",
        "  · 고치기 — 뜻이 보존되는 것만 새 파일에 쓰고 다시 읽어 채점 (원본 덮어쓰기 거부)",
        "  · 계획 — 자동/사람 몫, 실제 promtool·amtool 로 확인할 순서",
        "",
        "하지 않는 것:",
    ]
    lines.extend("  · " + item for item in LIMITATIONS)
    lines.append("")
    lines.append("점수 = 100 − 막음×25 − 주의×8 (0 아래로 안 내려감). 막음·확인이 있으면 '보류', 주의만 있으면 '주의', 아니면 '통과'.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 보고서들

def rules_report_text(bundle: Bundle) -> str:
    lines: list[str] = []
    for f in bundle.rule_files:
        lines.append(f"규칙 파일 {f.name} — 그룹 {len(f.groups)}")
        for g in f.groups:
            interval = g.interval_text or "(전역)"
            lines.append(f"  그룹 {g.name or '?'} · interval {interval} · 규칙 {len(g.rules)}")
            for r in g.rules:
                for_label = ""
                if r.kind == "alert" and r.for_s is not None:
                    for_label = f" · for {r.for_text}"
                sev = r.severity
                lines.append(f"    [{r.kind}] {r.name or '?'}{for_label}" + (f" · severity {sev}" if sev else ""))
    if not lines:
        lines.append("규칙 파일이 없다")
    return "\n".join(lines)


def expr_report_text(expr_text: str, scrape: float | None = None) -> str:
    lines = [f"식: {' '.join(expr_text.split())}"]
    try:
        node = P.parse(expr_text)
    except P.ParseError as exc:
        lines.append(f"파싱 실패 — [{exc.kind}] {exc.message}" + (f" (위치 {exc.pos})" if exc.pos is not None else ""))
        return "\n".join(lines)
    etype = P.expr_type(node)
    lines.append(f"파싱 성공 · 종류 {etype}")
    mets = sorted(P.metrics(node))
    if mets:
        lines.append("메트릭: " + ", ".join(mets))
    funcs = sorted({c.func for c in P.calls(node)})
    if funcs:
        lines.append("함수: " + ", ".join(funcs))
    aggs = sorted({f"{a.op.lower()}" + (f" {('without ' if a.without else 'by ')}" + ','.join(a.grouping or []) if a.grouping is not None else "")
                   for a in P.aggregates(node)})
    if aggs:
        lines.append("집계: " + ", ".join(aggs))
    windows = P.range_windows(node)
    if windows:
        lines.append("범위 창: " + ", ".join(f"{fn} {sec:g}s" for fn, sec, _ in windows))
    if scrape:
        for fn, sec, _ in windows:
            if fn in P.COUNTER_RANGE_FUNCS or fn in ("delta", "deriv", "predict_linear"):
                lines.append(f"  {fn} 창 {sec:g}s ÷ scrape {scrape:g}s = {sec / scrape:.1f}배")
    selects = P.vector_selectors(node)
    if selects:
        lines.append("선택자:")
        for sel in selects[:12]:
            ms = " ".join(f"{m.name}{m.op}\"{m.value}\"" for m in sel.matchers)
            lines.append(f"  {sel.metric or ''}{'{' + ms + '}' if ms else ''}")
    info = P.label_info(node)
    closed = "알 수 없음" if info.closed is None else "{" + ", ".join(sorted(info.closed)) + "}"
    lines.append(f"출력 라벨(확실한 것): closed={closed}" + (f" · 빠짐={'{' + ','.join(sorted(info.excluded)) + '}'}" if info.excluded else ""))
    return "\n".join(lines)


def route_tree_text(cfg: AM.AMConfig) -> str:
    lines: list[str] = []
    if cfg.route is None:
        lines.append("라우트가 없다")
        return "\n".join(lines)

    def walk(route: AM.AMRoute, prefix: str, last: bool) -> None:
        cond = ", ".join(f"{m.name}{m.op}\"{m.value}\"" for m in route.matchers if m.error is None) or "조건 없음"
        gb = "전체 라벨" if route.eff_group_by_all else (", ".join(route.eff_group_by) or "없음")
        flags = " continue" if route.continue_ else ""
        lines.append(f"{prefix}{'└── ' if last else '├── '}[{route.receiver or '(리시버 없음)'}] {cond}{flags} "
                     f"· group_by {gb} · wait {route.eff_group_wait_s:g}s / interval {route.eff_group_interval_s:g}s / repeat {route.eff_repeat_interval_s:g}s")
        for i, child in enumerate(route.children):
            walk(child, prefix + ("    " if last else "│   "), i == len(route.children) - 1)

    walk(cfg.route, "", True)
    return "\n".join(lines)


def alertmanager_report_text(cfg: AM.AMConfig) -> str:
    lines = [f"Alertmanager 설정 {cfg.name}"]
    lines.append(f"라우트 {sum(1 for _ in cfg.route.walk()) if cfg.route else 0} · 수신자 {len(cfg.receivers)} · "
                 f"억제 규칙 {len(cfg.inhibit_rules)} · 시간 간격 {len(cfg.time_intervals)}")
    if cfg.route is not None:
        lines.append("")
        lines.append(route_tree_text(cfg))
    if cfg.receivers:
        lines.append("")
        lines.append("수신자:")
        for rec in cfg.receivers:
            kinds = ", ".join(sorted({k for k, _ in rec.integrations})) or "연동 없음"
            lines.append(f"  {rec.name or '?'} — {kinds}")
    if cfg.inhibit_rules:
        lines.append("")
        lines.append("억제 규칙:")
        for rule in cfg.inhibit_rules:
            src = ", ".join(m.text for m in rule.source) or "(없음)"
            tgt = ", ".join(m.text for m in rule.target) or "(없음)"
            lines.append(f"  [{rule.index}] {src} → {tgt}" + (f" · equal {rule.equal}" if rule.equal else ""))
    if cfg.time_intervals:
        lines.append("")
        lines.append("시간 간격: " + ", ".join(t.name or "?" for t in cfg.time_intervals))
    return "\n".join(lines)


def route_simulate_text(bundle: Bundle, labels: dict[str, str], now: float | None = None) -> str:
    cfg = bundle.alertmanager
    if cfg is None or cfg.route is None:
        return "라우트가 없다 — load_alertmanager 로 설정을 넣으세요"
    now = now if now is not None else (bundle.policy.now if bundle.policy.now is not None
                                       else datetime.now(timezone.utc).timestamp())
    matched = AM.match_routes(cfg.route, labels)
    lines = ["알림 라벨: " + ", ".join(f"{k}={v}" for k, v in sorted(labels.items()))]
    if not matched:
        lines.append("맞는 라우트가 없다 — 알림이 버려진다")
        return "\n".join(lines)
    for route in matched:
        gl = AM.group_labels_for(route, labels)
        key = ",".join(f"{k}={v}" for k, v in sorted(gl.items())) or "(라벨 없음)"
        lines.append(f"  → route `{route.receiver or '(리시버 없음)'}` [{route.path}]"
                     + (" (루트 기본)" if route.depth == 0 else "")
                     + f" · 묶음 라벨 {key} · wait {route.eff_group_wait_s:g}s · repeat {route.eff_repeat_interval_s:g}s")
    for silence in bundle.silences:
        if silence.active_at(now) and silence.matches(labels):
            lines.append(f"  침묵됨 — {silence.id or f'silence[{silence.index}]'} ({silence.created_by or '?'})")
    for rule in cfg.inhibit_rules:
        if rule.matchers_error or not rule.source or not rule.target:
            continue
        if rule.match_target(labels) and rule.match_source(labels):
            lines.append(f"  억제 규칙 {rule.index} 의 source·target 양쪽에 맞는다 (같은 부류 — 서로 억제할 수 있다)")
    return "\n".join(lines)


def simulation_text(bundle: Bundle) -> str:
    cfg = bundle.alertmanager
    if not bundle.has_alerts_input:
        return "알림 목록이 없다 — load_alerts 로 넣으세요"
    if cfg is None or cfg.route is None:
        return "Alertmanager 라우트가 없다 — load_alertmanager 로 넣으세요"
    now = bundle.policy.now if bundle.policy.now is not None else datetime.now(timezone.utc).timestamp()
    results = AM.simulate(cfg, bundle.alerts, bundle.silences, now)
    lines = [f"알림 {len(bundle.alerts)}개 · 지금 {datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"]
    for res in results:
        a = res.alert
        if a.error:
            lines.append(f"  #{a.index} — 읽지 못했다 ({a.error})")
            continue
        recv = ", ".join(res.receivers) or "(수신자 없음)"
        flags = []
        if res.silenced:
            flags.append("침묵 " + ",".join(res.silenced_by))
        if res.inhibited:
            flags.append("억제 ← " + ",".join(f"#{i}" for i in res.inhibited_by))
        lines.append(f"  #{a.index} {a.alertname} [{a.state}] → {recv}" + (" · " + " · ".join(flags) if flags else ""))
        for m in res.matches:
            if m.receiver:
                lines.append(f"      group: {m.group_key}")
    return "\n".join(lines)


def inhibit_text(bundle: Bundle) -> str:
    cfg = bundle.alertmanager
    if cfg is None:
        return "Alertmanager 설정이 없다"
    if not cfg.inhibit_rules:
        return "억제 규칙이 없다"
    lines = [f"억제 규칙 {len(cfg.inhibit_rules)}개"]
    for rule in cfg.inhibit_rules:
        src = ", ".join(m.text for m in rule.source) or "(없음)"
        tgt = ", ".join(m.text for m in rule.target) or "(없음)"
        lines.append(f"  [{rule.index}] source: {src} → target: {tgt} · equal: {', '.join(rule.equal) or '(없음)'}")
    now = bundle.policy.now if bundle.policy.now is not None else datetime.now(timezone.utc).timestamp()
    if bundle.has_alerts_input:
        results = AM.simulate(cfg, bundle.alerts, bundle.silences, now)
        inhibited = [(r.alert, r) for r in results if r.inhibited]
        lines.append(f"지금 알림 기준 억제되는 것 {len(inhibited)}개")
        for alert, res in inhibited:
            lines.append(f"  {alert.where} ← alert[{', '.join(map(str, res.inhibited_by))}] (규칙 {res.inhibited_rules})")
    return "\n".join(lines)


def silence_text(bundle: Bundle) -> str:
    if not bundle.has_silences_input:
        return "침묵 목록이 없다 — load_silences 로 넣으세요"
    now = bundle.policy.now if bundle.policy.now is not None else datetime.now(timezone.utc).timestamp()
    if bundle.silences_error:
        return f"침묵 목록을 읽지 못했다: {bundle.silences_error}"
    lines = [f"침묵 {len(bundle.silences)}개 (지금 {datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')})"]
    for s in bundle.silences:
        state = "오류" if s.error else ("활성" if s.active_at(now) else ("예정" if s.starts_at and s.starts_at > now else "만료"))
        ms = ", ".join(f"{m.name}{m.op}\"{m.value}\"" for m in s.matchers) or "(매처 없음)"
        sid = f"{s.id} · " if s.id else ""
        lines.append(f"  [{s.index}] {sid}{state} · {ms} · {s.starts_text} ~ {s.ends_text} · {s.created_by or '(만든 사람 없음)'}")
    return "\n".join(lines)


def harden_plan_text(plan: dict) -> str:
    lines = [f"자동 수정 가능 {plan['auto_count']}건 · 사람 몫 {plan['human_count']}건"]
    if plan["auto"]:
        lines.append("자동:")
        for rule_id, details in plan["auto"].items():
            lines.append(f"  - {rule_id} ({len(details)}) — {details[0]}")
    if plan["human"]:
        lines.append("사람 몫:")
        for rule_id, details in list(plan["human"].items())[:15]:
            lines.append(f"  - {rule_id} ({len(details)}) — {details[0]}")
        if len(plan["human"]) > 15:
            lines.append(f"  … 외 {len(plan['human']) - 15}종")
    return "\n".join(lines)


def verification_text(steps: list[str]) -> str:
    return "\n".join(["검증 계획 (이 도구는 실행하지 않는다):"] + ["  " + s for s in steps])


def expr_summary(expr_text: str) -> dict:
    try:
        node = P.parse(expr_text)
    except P.ParseError as exc:
        return {"ok": False, "error_kind": exc.kind, "error": exc.message, "pos": exc.pos}
    return {"ok": True, "type": P.expr_type(node), "metrics": sorted(P.metrics(node)),
            "functions": sorted({c.func for c in P.calls(node)}),
            "windows": [{"func": fn, "seconds": sec} for fn, sec, _ in P.range_windows(node)],
            "label_info": {"closed": None if P.label_info(node).closed is None else sorted(P.label_info(node).closed),
                           "excluded": sorted(P.label_info(node).excluded)}}


def json_dumps(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)
