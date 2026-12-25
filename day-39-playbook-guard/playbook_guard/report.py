"""보고서 — 플레이북 묶음을 사람이 읽는 줄로 만든다."""

from __future__ import annotations

import re

from . import audit as audit_mod
from . import catalog as C
from . import model as M
from . import yaml11 as Y
from .rules import AREA_KO, AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, RULES, WARN, catalog_lines, severity_counts

LIMITATIONS = [
    "ansible-playbook · ansible-lint · molecule 을 실행하지 않습니다 — 실제로 도는지·결과는 판정하지 않습니다",
    "묶음 밖(동적 include · 외부 컬렉션 역할 · 인벤토리 밖 호스트)은 풀지 못해 '확인' 으로 남깁니다",
    "설치된 컬렉션 버전의 모듈 옵션·기본값은 판정하지 않습니다 (카탈로그 밖 모듈은 '확인')",
    "YAML 병합 키(`<<`)로 펼쳐진 값·앵커 별칭의 최종 모양은 판정하지 않습니다",
    "호스트의 실제 상태(파일·서비스·방화벽 규칙)와 실행 결과는 판정하지 않습니다",
    "비밀 값은 읽되 출력하지 않습니다 — 볼트 안 값이 안전한지·복호화되는지는 판정하지 않습니다",
    "`--check` 가 실제로 무엇을 바꿀지는 판정하지 않습니다 (check_mode: false 태스크·핸들러·`when` 평가)",
]


def header(project: M.Project) -> str:
    return project.summary()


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


def audit_text(project: M.Project, result: audit_mod.AuditResult, limit: int = 20,
               grouped: bool = False) -> str:
    lines = [header(project), result.summary_line()]
    if grouped:
        lines.extend(grouped_lines(result, limit))
    else:
        lines.extend(finding_lines(result, limit))
    lines.append("한계: " + " · ".join(LIMITATIONS[:3]))
    return "\n".join(lines)


def task_index_lines(project: M.Project, limit: int | None = None) -> list[str]:
    lines: list[str] = []
    for index, task in enumerate(project.all_tasks(), start=1):
        if limit is not None and index > limit:
            lines.append(f"  … 외 {len(project.all_tasks()) - limit}개")
            break
        lines.append(f"#{index} [{task.source}] {M.task_brief(task)}")
    if not lines:
        lines.append("태스크가 없습니다")
    return lines


def _redact_args(task: M.Task) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, node in task.args.items():
        if key.lower() in C.SECRET_ARG_KEYS or audit_mod.SECRET_NAME_RE.search(key):
            out[key] = "***"
        else:
            out[key] = audit_mod._pretty(node, 60)
    if task.free_form:
        out["_free_form"] = task.free_form[:80]
    return out


def effective_task_text(project: M.Project, selector: str) -> str:
    tasks = project.all_tasks()
    chosen: M.Task | None = None
    if selector.strip().isdigit():
        idx = int(selector.strip())
        if 1 <= idx <= len(tasks):
            chosen = tasks[idx - 1]
    if chosen is None:
        for task in tasks:
            if (task.name and selector.lower() in task.name.lower()) or \
                    (task.module and selector.lower() == task.module.lower()):
                chosen = task
                break
    if chosen is None:
        raise KeyError(f"그런 태스크가 없습니다: {selector}")
    args = _redact_args(chosen)
    lines = [
        f"태스크 — {chosen.name or '(name 없음)'} · {chosen.location()} · 출처 {chosen.source}",
        f"모듈: {chosen.module or '(없음)'}" + (f" → {chosen.fqcn}" if chosen.fqcn else ""),
        f"인자: {args}",
        "── 유효값 (play → block → role → task 상속 후)",
        f"become: {chosen.eff_become}" + (f" (from {chosen.become_from})" if chosen.become_from else "")
        + f" · become_user: {chosen.eff_become_user or '(기본 root)' if chosen.eff_become else '-'}"
        + f" · become_method: {chosen.eff_become_method or '(기본 sudo)' if chosen.eff_become else '-'}",
        f"tags: {', '.join(chosen.eff_tags) or '(없음)'}",
        f"when: {len(chosen.eff_when)}개" + (" — " + "; ".join(audit_mod._pretty(x, 40) for x in chosen.eff_when[:3])
                                              if chosen.eff_when else ""),
        f"ignore_errors: {chosen.eff_ignore_errors} · check_mode: {chosen.eff_check_mode} · "
        f"no_log: {chosen.eff_no_log} · delegate_to: {chosen.eff_delegate_to or '-'}",
        f"register: {chosen.register or '-'} · notify: {', '.join(n for n, _ in chosen.notify) or '-'}",
    ]
    if chosen.eff_environment:
        keys = []
        for env in chosen.eff_environment:
            if env.kind == "map":
                keys.extend(env.keys())
        lines.append(f"environment: {', '.join(keys) or '(빈 매핑)'}")
    return "\n".join(lines)


def yaml_report_text(project: M.Project) -> str:
    lines = ["YAML 1.1 · 읽은 결과"]
    issues = 0
    for rel, issue in project.load_issues:
        issues += 1
        where = f" (줄 {issue.line})" if issue.line else ""
        lines.append(f"  [{issue.rule}] {issue.detail} — {rel}{where}")
    traps = audit_mod.audit_yaml11(project)
    for f in traps:
        issues += 1
        lines.append(finding_line(f))
    if issues == 0:
        lines.append("  (문제 없음)")
    lines.append("Ansible 은 YAML 1.1 파서로 읽습니다 — off·no 는 불리언, 따옴표 없는 0755 는 493, 1:30 은 90 입니다.")
    return "\n".join(lines)


def play_report_text(project: M.Project) -> str:
    lines = ["플레이"]
    lines.extend("  " + line for line in M.list_plays_text(project))
    findings = audit_mod.audit_play(project)
    if findings:
        lines.append("── 걸린 것")
        lines.extend(finding_line(f) for f in findings[:15])
    return "\n".join(lines)


def become_report_text(project: M.Project) -> str:
    lines = ["권한(become) — play → block → role → task 상속 후"]
    rows = [t for t in audit_mod._all_tasks(project) if t.eff_become]
    if not rows:
        lines.append("  root 권한으로 도는 태스크가 없습니다")
    for task in rows[:30]:
        lines.append(f"  · {task.name or '(name 없음)'} [{task.module}] — become_user: "
                     f"{task.eff_become_user or '(기본 root)'} · {task.become_from} · {task.location()}")
    if len(rows) > 30:
        lines.append(f"  … 외 {len(rows) - 30}개")
    findings = audit_mod.audit_become(project)
    if findings:
        lines.append("── 걸린 것")
        lines.extend(finding_line(f) for f in findings[:15])
    return "\n".join(lines)


def module_report_text(project: M.Project) -> str:
    counts: dict[str, int] = {}
    for task in audit_mod._all_tasks(project):
        if task.module:
            counts[task.module] = counts.get(task.module, 0) + 1
    lines = [f"모듈 — {len(counts)}종 · {sum(counts.values())}회"]
    for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:25]:
        info = C.resolve_module(name)
        mark = "" if info.known else "  (카탈로그 밖)"
        lines.append(f"  · {name} ×{count}{mark}")
    findings = audit_mod.audit_module(project)
    if findings:
        lines.append("── 걸린 것")
        lines.extend(finding_line(f) for f in findings[:20])
        if len(findings) > 20:
            lines.append(f"  … 외 {len(findings) - 20}건")
    return "\n".join(lines)


def secret_report_text(project: M.Project) -> str:
    findings = audit_mod.audit_secret(project)
    lines = [f"비밀 — {len(findings)}건 (값은 출력하지 않습니다)"]
    lines.extend(finding_line(f) for f in findings[:20])
    if len(findings) > 20:
        lines.append(f"  … 외 {len(findings) - 20}건")
    return "\n".join(lines)


def idempotency_report_text(project: M.Project) -> str:
    findings = audit_mod.audit_idempotency(project)
    lines = [f"멱등성 — {len(findings)}건"]
    lines.extend(finding_line(f) for f in findings[:20])
    if len(findings) > 20:
        lines.append(f"  … 외 {len(findings) - 20}건")
    return "\n".join(lines)


def handler_report_text(project: M.Project) -> str:
    lines = ["핸들러"]
    for play in project.plays:
        if play.import_playbook is not None:
            continue
        if not play.handlers:
            lines.append(f"  · 플레이 `{play.name or '(이름 없음)'}` — 핸들러 0")
            continue
        lines.append(f"  · 플레이 `{play.name or '(이름 없음)'}` — 핸들러 {len(play.handlers)}")
        for handler in play.handlers:
            listen = f" · listen: {', '.join(handler.listen)}" if handler.listen else ""
            lines.append(f"      - {handler.name or '(name 없음)'} ({handler.source}){listen}")
    findings = audit_mod.audit_handler(project)
    if findings:
        lines.append("── 걸린 것")
        lines.extend(finding_line(f) for f in findings[:15])
    return "\n".join(lines)


def config_report_text(project: M.Project) -> str:
    lines = ["설정·인벤토리"]
    if project.config is None:
        lines.append("  ansible.cfg 없음")
    else:
        lines.append(f"  {project.config_file.rel if project.config_file else 'ansible.cfg'}")
        for sec, values in project.config.items():
            for key, value in values.items():
                shown = value if key not in ("vault_password_file",) else value
                lines.append(f"    [{sec}] {key} = {shown}")
    inv = project.inventory
    if inv is None:
        lines.append("  인벤토리 없음 (읽지 못했거나 이 묶음에 없음)")
    else:
        lines.append(f"  인벤토리 {inv.source}: 그룹 {len(inv.groups)}개 · 호스트 {len(inv.all_hosts())}개")
        for group, members in sorted(inv.groups.items()):
            lines.append(f"    · {group}: {', '.join(sorted(members))[:80]}")
    findings = audit_mod.audit_config(project)
    if findings:
        lines.append("── 걸린 것")
        lines.extend(finding_line(f) for f in findings[:15])
    return "\n".join(lines)


def dependency_report_text(project: M.Project) -> str:
    lines = ["역할·의존"]
    if project.roles:
        for name, role in project.roles.items():
            kinds = ", ".join(sorted(role.files))
            lines.append(f"  · 역할 {name} ({role.base}) — {kinds}")
    else:
        lines.append("  이 묶음에 역할 폴더가 없습니다")
    req = project.requirements
    if req is not None and req.doc is not None:
        for name, version in audit_mod._req_entries(req.doc):
            lines.append(f"  · 요구사항 {name} {version or '(version 없음)'}")
    findings = audit_mod.audit_dependency(project)
    if findings:
        lines.append("── 걸린 것")
        lines.extend(finding_line(f) for f in findings[:20])
        if len(findings) > 20:
            lines.append(f"  … 외 {len(findings) - 20}건")
    return "\n".join(lines)


def sensitivity_report_text(project: M.Project) -> str:
    report = audit_mod.sensitivity_report(project)
    lines = [f"민감 경로 — 고민감 태스크 {report['total']}건 (변경 전후 검증이 필요한 곳)"]
    for key, info in report["by_area"].items():
        if info["count"] == 0:
            continue
        lines.append(f"  · {info['ko']} {info['count']}건")
        for task in report["rows"][key][:4]:
            lines.append(f"      - {task.name or task.module} ({task.location()})")
        if info["count"] > 4:
            lines.append(f"      … 외 {info['count'] - 4}건")
    if report["total"] == 0:
        lines.append("  (민감 경로를 건드리는 태스크가 없습니다)")
    return "\n".join(lines)


def verification_text(project: M.Project) -> str:
    plan = audit_mod.verification_plan(project)
    lines = ["검증 계획 — 저장소가 가진 도구로 실제로 확인한다 (이 도구는 실행하지 않음)"]
    tools = [name for name, on in plan["tools"].items() if on]
    lines.append(f"  발견한 저장소 도구: {', '.join(tools) or '(없음)'}")
    for step in plan["steps"]:
        lines.append(f"  {step['step']}. {step['cmd']}")
        lines.append(f"     — {step['why']} [{step['source']}]")
    if plan["sensitive_total"]:
        lines.append(f"  고민감 태스크 {plan['sensitive_total']}건 — 카나리 한 대에서 먼저, 다른 세션 유지")
    lines.append(f"  {plan['note']}")
    return "\n".join(lines)


def harden_plan_text(plan: dict) -> str:
    lines = [f"고치기 계획 — 자동 {len(plan['auto'])}건 · 사람 {len(plan['human'])}건"]
    if plan["auto"]:
        lines.append("── 자동 (새 파일에만 씀)")
        for item in plan["auto"]:
            lines.append(f"  · [{item['rule']}] {item['detail']} — {item['file']}:{item['line']}")
    if plan["human"]:
        lines.append("── 사람이 정한다")
        for item in plan["human"][:30]:
            lines.append(f"  · [{item['rule']}] {item['detail']} — {item['file']}:{item['line']}")
        if len(plan["human"]) > 30:
            lines.append(f"  … 외 {len(plan['human']) - 30}건")
    return "\n".join(lines)


def compare_text(before: audit_mod.AuditResult, after: audit_mod.AuditResult) -> str:
    diff = audit_mod.compare_audits(before, after)
    lines = [f"before {diff['before_score']}/100 {diff['before_verdict']} → "
             f"after {diff['after_score']}/100 {diff['after_verdict']}"]
    lines.append(f"해결 {len(diff['resolved'])}개 · 새로 생김 {len(diff['new'])}개 · 남음 {len(diff['remaining'])}개")
    if diff["new"]:
        lines.append("  새로 생김: " + ", ".join(diff["new"]))
    if diff["remaining"]:
        lines.append("  남음: " + ", ".join(diff["remaining"][:12]) + (" …" if len(diff["remaining"]) > 12 else ""))
    return "\n".join(lines)


def catalog_text(area: str | None = None) -> str:
    return "\n".join(catalog_lines(area))


def explain_text(rule_id: str) -> str:
    rule = RULES[rule_id]
    return "\n".join([
        f"{rule.id} — {rule.title}",
        f"영역: {AREA_KO[rule.area]} ({rule.area}) · 심각도: {LABEL_KO[rule.severity]} (−{audit_mod.PENALTY[rule.severity] if audit_mod.PENALTY[rule.severity] else 0})",
        f"할 일: {rule.hint}",
        f"근거: {rule.basis}",
    ])


def overview_text(tool_count: int) -> str:
    c = severity_counts()
    lines = [
        "playbook-guard — Ansible 플레이북을 실행하기 전에 읽고 재는 MCP",
        "",
        "무엇을 하나",
        "  · 플레이북·역할·태스크 파일·ansible.cfg·인벤토리·requirements.yml 을 읽어 한 묶음으로 본다",
        "  · play → block → role → task 상속(become·when·tags·no_log·check_mode)을 계산한다",
        "  · YAML 1.1 함정(off→false · 0755→493 · 644→10진 · 1:30→90 · 1.10→1.1 · 중복 키)을 잡는다",
        "  · 정적 include/import/roles 를 묶음 안에서 풀고, 없는 파일·외부 역할은 '확인' 으로 남긴다",
        f"  · 규칙 {len(RULES)}종(막음 {c[BLOCK]} · 주의 {c[WARN]} · 참고 {c[NOTE]} · 확인 {c[HOLD]})으로 점수·판정",
        "  · 고치기: 새 파일에만 자동 수정(스타일·FQCN·따옴표 mode·검증 추가·no_log) → 다시 읽어 채점 → 전/후 비교",
        "  · 저장소가 가진 도구(molecule·tox·ansible-lint·Makefile·CI)로 검증 계획을 만든다",
        f"  · 툴 {tool_count}개 · CLI `playbook-guard check|fix|catalog|explain|overview`",
        "",
        "무엇을 하지 않나",
    ]
    lines.extend(f"  · {item}" for item in LIMITATIONS)
    lines.append("  · 어떤 파일도 실행·설치·수정하지 않는다 (원본 덮어쓰기 거부 · 새 파일만)")
    return "\n".join(lines)
