"""보고서 — 유닛 묶음을 사람이 읽는 줄로 만든다."""

from __future__ import annotations

from . import audit as audit_mod
from . import bundle as bundle_mod
from . import unitfile as U
from .rules import AREA_KO, AREA_ORDER, BLOCK, LABEL_KO, NOTE, RULES, WARN, catalog_lines, severity_counts

LIMITATIONS = [
    "실제 systemd 가 이 유닛을 받아들이는지 (systemd-analyze verify · security) 는 판정하지 않습니다 — 이 도구 밖입니다",
    "ExecStart 경로·바이너리의 존재·실행 권한은 판정하지 않습니다 (파일 시스템을 보지 않습니다)",
    "User/Group 계정·그룹이 실제로 있는지, dotfiles 권한, EnvironmentFile 안의 내용은 판정하지 않습니다",
    "Requires/Wants 가 가리키는 다른 유닛이 있는지는 판정하지 않습니다",
    "런타임 상태(systemctl status · journalctl · cgroup 메모리 실제 사용량)는 판정하지 않습니다",
    "systemd 버전별로 새로 생긴 지시어는 '모르는 지시어' 로 표시될 수 있습니다 (카탈로그는 latest 문서 기준)",
]


def header(bundle: bundle_mod.Bundle) -> str:
    return bundle.summary()


def context_line(bundle: bundle_mod.Bundle) -> str:
    return f"유닛 {bundle.resolved_unit_name()} · 템플릿 인스턴스 {bundle.instance or '(없음)'}"


def finding_line(f: audit_mod.Finding) -> str:
    loc = ""
    if f.file:
        loc = f" ({f.file}{':' + str(f.line) if f.line else ''})"
    return f"  [{f.rule}] {f.detail}{loc}"


def finding_lines(result: audit_mod.AuditResult, limit: int | None = None) -> list[str]:
    out: list[str] = []
    ordered = result.by_severity()
    if limit is not None:
        ordered = ordered[:limit]
    for f in ordered:
        out.append(finding_line(f))
    if limit is not None and len(result.findings) > limit:
        out.append(f"  … 외 {len(result.findings) - limit}건")
    return out


def grouped_lines(result: audit_mod.AuditResult, limit: int | None = None) -> list[str]:
    out: list[str] = []
    for sev in (BLOCK, WARN, NOTE):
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


def audit_text(bundle: bundle_mod.Bundle, result: audit_mod.AuditResult,
               limit: int = 20, grouped: bool = False) -> str:
    lines = [header(bundle), result.summary_line()]
    if grouped:
        lines.extend(grouped_lines(result, limit))
    else:
        lines.extend(finding_lines(result, limit))
    lines.append("한계: " + " · ".join(LIMITATIONS[:3]))
    return "\n".join(lines)


def effective_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    lines: list[str] = [f"# 유효 설정 — {bundle.resolved_unit_name()} (원본 → drop-in 순서 · 빈 줄로 비움)"]
    sections: dict[str, list[tuple[str, str, str]]] = {}
    order: list[str] = []

    def push(section: str, key: str, value: str, ref: str) -> None:
        if section not in sections:
            sections[section] = []
            order.append(section)
        sections[section].append((key, value, ref))

    for section in ("Unit", "Service", "Install", "Socket", "Timer", "Path", "Mount", "Swap", "Slice", "Scope"):
        for d in bundle.all_files():
            for item in d.directives:
                if item.section != section:
                    continue
    # 단일 값: 적용 순서대로 = 마지막 값
    seen_keys: list[tuple[str, str]] = []
    for d in bundle.all_files():
        for item in d.directives:
            if not item.known:
                continue
            if item.section == "Install" and d.kind == "dropin":
                continue
            pair = (item.section, item.key)
            if pair not in seen_keys and (item.key in eff.singles or item.key in eff.lists or item.key in eff.reset_from):
                seen_keys.append(pair)
    for section, key in seen_keys:
        if key in eff.lists:
            items = eff.items(key)
            if not items:
                reset = eff.reset_from.get(key)
                push(section, key, "(비움)", reset.ref() if reset else "-")
            for d in items:
                push(section, key, d.value, d.ref())
        elif key in eff.reset_from and key not in eff.singles and not eff.lists.get(key):
            push(section, key, "(비움)", eff.reset_from[key].ref())
        else:
            d = eff.singles.get(key)
            if d is not None:
                push(section, key, d.value, d.ref())
    for section in order:
        lines.append(f"[{section}]")
        for key, value, ref in sections[section]:
            lines.append(f"{key}={value}    # {ref}")
    if not order:
        lines.append("(유효 설정 없음)")
    return "\n".join(lines)


def parse_report_text(bundle: bundle_mod.Bundle) -> str:
    lines = [f"문법 — 파일 {len(bundle.all_files())}개 · 지시어 {sum(f.directive_count for f in bundle.all_files())}개"]
    for f in bundle.all_files():
        lines.append(f"· {f.source} — 줄 {f.line_count} · 지시어 {f.directive_count} · 섹션 {', '.join(f.section_names()) or '(없음)'}")
        for issue in f.issues:
            lines.append(f"    [{issue.rule}] {issue.detail} (줄 {issue.lineno})")
    if len(lines) == 1:
        lines.append("(문제 없음)")
    return "\n".join(lines)


def exec_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    lines = [f"실행 — {bundle.resolved_unit_name()} (systemd 는 셸을 거치지 않는다)"]
    any_line = False
    for key in audit_mod.EXEC_KEYS:
        for d in eff.items(key):
            if not d.value.strip():
                continue
            any_line = True
            parsed = U.parse_exec_line(d.value)
            exe = parsed.executable or "(없음)"
            lines.append(f"· {key} (줄 {d.lineno}, {d.source})")
            lines.append(f"    접두사: {parsed.prefixes or '(없음)'} · 실행: {exe} · 인자 {len(parsed.args)}개")
            if parsed.argv:
                lines.append("    argv: " + " ".join(repr(a) for a in parsed.argv))
            if parsed.metachars:
                lines.append(f"    ⚠ 셸 연산자: {', '.join(parsed.metachars)} — 인자로 전달됩니다")
            if parsed.unbalanced_quote or parsed.trailing_escape:
                lines.append("    ⚠ 따옴표/백슬래시가 닫히지 않았습니다")
    for key in ("WorkingDirectory", "RootDirectory", "EnvironmentFile"):
        val = eff.get(key)
        if val is not None and key != "EnvironmentFile":
            lines.append(f"· {key}={val}")
        elif key == "EnvironmentFile" and eff.items(key):
            for d in eff.items(key):
                lines.append(f"· EnvironmentFile={d.value}")
    if not any_line:
        lines.append("(Exec 줄 없음)")
    return "\n".join(lines)


def specifier_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    ctx = bundle.spec_context()
    lines = [f"specifier — {bundle.resolved_unit_name()} (systemd.unit(5) {len(U.SPECIFIERS)}종)",
             f"  %n={ctx.values()['n']} · %p={ctx.values()['p']} · %i={ctx.values()['i']!r} · %t={ctx.values()['t']}"]
    any_used = False
    seen: set[tuple[str, str]] = set()

    def scan(d: U.Directive) -> None:
        nonlocal any_used
        if not d.value or "%" not in d.value:
            return
        key = (d.source, str(d.lineno))
        if key in seen:
            return
        seen.add(key)
        res = U.expand_specifiers(d.value, ctx)
        any_used = True
        flags: list[str] = []
        if res.unknown:
            flags.append("모름: " + ", ".join("%" + c for c in sorted(set(res.unknown))))
        if res.dangling:
            flags.append("끝의 %")
        lines.append(f"· {d.key}={d.value}")
        lines.append(f"    → {res.text}" + (f"   ⚠ {' · '.join(flags)}" if flags else ""))

    for d in eff.singles.values():
        scan(d)
    for items in eff.lists.values():
        for d in items:
            scan(d)
    if not any_used:
        lines.append("(specifier 를 쓰는 값 없음)")
    return "\n".join(lines)


def sandbox_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    rep = audit_mod.sandbox_report(eff)
    lines = [f"샌드박스 — {rep['ok']}/{rep['total']} 적용 · 노출 {rep['exposure_pct']}% "
             f"(systemd-analyze security 의 항목을 본뜬 자체 계측)"]
    for row in rep["rows"]:
        mark = "✓" if row["ok"] else "✗"
        lines.append(f"  {mark} {row['directive']}={row['value']}  (권장 {row['ideal']})")
    return "\n".join(lines)


def capability_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    bounding = eff.words("CapabilityBoundingSet")
    ambient = eff.words("AmbientCapabilities")
    lines = ["권한 (capability)"]
    if not bounding and "CapabilityBoundingSet" not in eff.reset_from:
        lines.append("  CapabilityBoundingSet 없음 — 모든 capability 가 열려 있습니다")
    else:
        lines.append(f"  CapabilityBoundingSet: {', '.join(bounding) or '(빈 집합 — 전부 막힘)'}")
        danger = [w.lstrip('~').upper() for w in bounding if w.lstrip('~').upper() in audit_mod.DANGEROUS_CAPS]
        elev = [w.lstrip('~').upper() for w in bounding if w.lstrip('~').upper() in audit_mod.ELEVATED_CAPS]
        if danger:
            lines.append(f"    ⚠ 위험: {', '.join(danger)}")
        if elev:
            lines.append(f"    · 주의: {', '.join(elev)}")
    lines.append(f"  AmbientCapabilities: {', '.join(ambient) or '(없음)'}")
    return "\n".join(lines)


def resource_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    keys = ["MemoryMax", "MemoryHigh", "MemorySwapMax", "TasksMax", "CPUQuota", "CPUWeight",
            "IOWeight", "LimitNOFILE", "LimitCORE", "LimitNPROC", "StartLimitIntervalSec",
            "StartLimitBurst", "OOMPolicy", "Restart", "RestartSec", "TimeoutStartSec",
            "TimeoutStopSec", "WatchdogSec", "KillMode", "UMask"]
    lines = ["자원·수명"]
    for key in keys:
        val = eff.get(key)
        if val is not None:
            lines.append(f"  {key}={val}    # {eff.ref(key)}")
    notes = [f for f in audit_mod.audit_resource(bundle, eff) + audit_mod.audit_service(bundle, eff)]
    if notes:
        lines.append(f"  걸린 것 {len(notes)}건")
    return "\n".join(lines)


def logging_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    lines = ["로깅"]
    for key in ("StandardOutput", "StandardError", "SyslogIdentifier", "LogLevelMax", "SyslogFacility"):
        val = eff.get(key)
        if val is not None:
            lines.append(f"  {key}={val}")
    env_count = sum(len(audit_mod._split_words(d.value)) for d in eff.items("Environment"))
    secret_hit = audit_mod.audit_logging(bundle, eff)
    lines.append(f"  Environment 항목 {env_count}개 (값은 출력하지 않습니다)")
    for f in secret_hit:
        lines.append(f"  [{f.rule}] {f.detail}")
    return "\n".join(lines)


def dependency_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    lines = [f"의존·순서 — {bundle.resolved_unit_name()}"]
    for key in ("Requires", "Wants", "After", "Before", "BindsTo", "PartOf", "Conflicts",
                "OnFailure", "WantedBy", "RequiredBy"):
        words = eff.words(key)
        if words:
            lines.append(f"  {key}: {', '.join(words)}")
    for f in audit_mod.audit_dependency(bundle, eff) + audit_mod.audit_install(bundle, eff):
        lines.append(f"  [{f.rule}] {f.detail}")
    return "\n".join(lines)


def install_report_text(bundle: bundle_mod.Bundle) -> str:
    eff = bundle.effective()
    lines = ["설치 ([Install])"]
    for key in ("WantedBy", "RequiredBy", "Alias", "Also", "DefaultInstance"):
        words = eff.words(key) if key not in ("DefaultInstance",) else ([eff.get(key)] if eff.get(key) else [])
        if words:
            lines.append(f"  {key}: {', '.join(words)}")
    if bundle.main is not None and not bundle.main.has_section("Install"):
        lines.append("  [Install] 섹션 없음 — enable 할 수 없습니다")
    return "\n".join(lines)


def catalog_text(area: str | None = None) -> str:
    lines = catalog_lines(area)
    c = severity_counts()
    lines.append(f"\n규칙 {sum(c.values())}종 · 막음 {c[BLOCK]} · 주의 {c[WARN]} · 참고 {c[NOTE]} · 확인 {c['hold']}")
    return "\n".join(lines)


def explain_text(rule_id: str) -> str:
    from .rules import explain
    return explain(rule_id)


def compare_text(before: audit_mod.AuditResult, after: audit_mod.AuditResult) -> str:
    cmp = audit_mod.compare_audits(before, after)
    lines = [
        f"before {cmp['before_score']}/100 {cmp['before_verdict']} → after {cmp['after_score']}/100 {cmp['after_verdict']}",
        f"해결 {len(cmp['resolved'])}개 · 새로 생김 {len(cmp['new'])}개 · 남음 {len(cmp['remaining'])}개",
    ]
    if cmp["new"]:
        lines.append("새로 생김: " + ", ".join(cmp["new"]))
    if cmp["remaining"]:
        lines.append("남음: " + ", ".join(cmp["remaining"]))
    return "\n".join(lines)


def harden_plan_text(bundle: bundle_mod.Bundle, plan: dict) -> str:
    lines = ["하드닝 계획 — 원본은 그대로 두고 새 파일만 씁니다"]
    lines.append(f"자동으로 고칠 수 있는 규칙 {plan['auto_count']}개: " + (", ".join(plan["auto_rules"]) or "(없음)"))
    lines.append(f"사람 몫 {plan['human_count']}개:")
    for rule_id in plan["human_rules"]:
        r = RULES[rule_id]
        lines.append(f"  · {rule_id} — {r.title} → {r.hint}")
    lines.append("순서:")
    for step in plan["steps"]:
        lines.append("  " + step)
    return "\n".join(lines)


def overview_text(tool_count: int) -> str:
    c = severity_counts()
    area_line = " · ".join(f"{AREA_KO[a]} {sum(1 for r in RULES.values() if r.area == a)}" for a in AREA_ORDER)
    return "\n".join([
        f"systemd-guard — systemd 유닛 파일을 systemd 가 읽는 방식으로 읽고 하드닝을 재는 MCP (툴 {tool_count}개)",
        f"규칙 {sum(c.values())}종 — 막음 {c[BLOCK]} · 주의 {c[WARN]} · 참고 {c[NOTE]} · 확인 {c['hold']}",
        f"영역: {area_line}",
        "읽는 것: 원본 유닛 + drop-in(<유닛>.d/*.conf) + 파일 권한 메타 · [Unit]·[Service]·[Install] 등 섹션",
        "하는 것: 유효 설정(마지막 값이 이김 · 목록 누적 · 빈 값 비우기) · Exec 줄 해석(셸 없음) · specifier ·",
        "         샌드박스(systemd-analyze security 항목을 본뜬 자체 노출 %) · capability · 자원 · 로깅 · 의존 · 설치",
        "쓰는 것: 새 drop-in 또는 새 유닛 파일만 (원본 덮어쓰기 거부) · 쓰고 다시 읽어 채점 · before/after 비교",
        "안 하는 것(한계):",
        *("  - " + item for item in LIMITATIONS),
    ])
