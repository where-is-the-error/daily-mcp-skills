"""보고서 — 화면에 그대로 붙일 수 있는 글. 숫자는 재서 넣는다.

같은 판정을 세 가지 모양으로 낸다: 사람이 읽는 글, 기계가 읽는 JSON, CI 가 읽는 SARIF.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import perms as permsmod
from . import refs as refsmod
from . import rules as rulesmod
from . import shell as shellmod
from .audit import Audit, compare

SEV_LABEL = {"block": "막음", "warn": "주의", "info": "참고"}
SEV_MARK = {"block": "■", "warn": "▲", "info": "·"}

LIMITS = """이 도구가 하지 않는 것
  · 워크플로를 실행하지 않습니다 — '이렇게 하면 무엇이 실행되는가'를 정적으로만 셉니다.
  · 액션 안쪽 코드를 읽지 않습니다 — 부르는 쪽의 고정 여부만 봅니다.
  · 네트워크를 쓰지 않습니다 — 태그가 지금 어느 SHA 인지, 그 SHA 가 진짜인지 확인하지 않습니다.
    (SHA 를 붙이는 일은 사람이 `gh api` 로 확인하고 fix 로 넣습니다.)
  · 저장소 설정(기본 권한·포크 정책·environment 승인)을 모릅니다 — 파일만 봅니다.
  · 표현식의 타입·문법을 전부 검증하지 않습니다(그건 actionlint 의 일입니다).
  · 비밀값이 진짜 유효한지 확인하지 않습니다 — 모양만 봅니다.
"""


def header(audit: Audit) -> str:
    wf = audit.workflow
    stats = audit.stats()
    bits = [f"{wf.filename()} — {wf.name or '(이름 없음)'}"]
    bits.append(f"트리거 {wf.trigger_label()}")
    bits.append(f"잡 {stats['jobs']} · 단계 {stats['steps']} · 액션 {stats['uses']} "
                f"(SHA 고정 {stats['pinned']}) · 시크릿 {stats['secrets']}곳")
    bits.append(f"권한 {permsmod.describe(wf.permissions)}")
    lines = [" · ".join(bits)]
    if wf.notes:
        lines += [f"  · {note}" for note in wf.notes[:4]]
    return "\n".join(lines)


def render_audit(audit: Audit, severity: str = "info", limit: int = 40) -> str:
    counts = audit.counts()
    lines = [header(audit), ""]
    lines.append(f"점수 {audit.score}/100 · 판정 {audit.verdict} · 규칙 {len(rulesmod.CATALOG)}종 확인")
    lines.append(f"막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}")
    if audit.by_domain():
        lines.append("영역: " + " · ".join(f"{d} {n}" for d, n in audit.by_domain()))
    lines.append("")
    picked = [f for f in audit.findings
              if severity == "info" or rulesmod.SEVERITY_ORDER[f.severity] <= rulesmod.SEVERITY_ORDER[severity]]
    if not picked:
        lines.append("걸린 규칙이 없습니다.")
    for finding in picked[:limit]:
        lines.append(f"{SEV_MARK[finding.severity]} {finding.rule.id} — {finding.rule.title}")
        lines.append(f"    {finding.where} · 줄 {finding.line} · {finding.detail}")
        if finding.sample:
            lines.append(f"    | {finding.sample}")
        if finding.severity in {"block", "warn"}:
            lines.append(f"    고치기: {finding.rule.fix}")
    if len(picked) > limit:
        lines.append(f"… 그 밖에 {len(picked) - limit}건")
    return "\n".join(lines)


def render_summary(audits: list[Audit]) -> str:
    if not audits:
        return "워크플로 파일을 찾지 못했습니다."
    rows = [("파일", "점수", "판정", "막음", "주의", "참고")]
    for audit in audits:
        counts = audit.counts()
        rows.append((audit.workflow.filename(), str(audit.score), audit.verdict,
                     str(counts["block"]), str(counts["warn"]), str(counts["info"])))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(rows[0]))]
    lines.append("  ".join("-" * widths[i] for i in range(len(widths))))
    for row in rows[1:]:
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)))
    blocks = sum(len(a.blocks) for a in audits)
    holds = sum(1 for a in audits if a.verdict == "보류")
    lines.append("")
    lines.append(f"파일 {len(audits)}개 · 보류 {holds}개 · 막음 {blocks}건 · "
                 f"평균 점수 {round(sum(a.score for a in audits) / len(audits))}")
    return "\n".join(lines)


def render_jobs(audit: Audit) -> str:
    wf = audit.workflow
    lines = [header(audit), "", "잡마다: 실행 환경 · 권한 · 시간 제한 · 시크릿 · 단계"]
    for job in wf.jobs.values():
        perm = permsmod.describe(job.permissions if job.permissions is not None else wf.permissions)
        timeout = f"{job.timeout_minutes}분" if job.timeout_minutes else "없음(6시간)"
        runner = ", ".join(job.runs_on) or "(없음)"
        secrets = sorted({name for path, name in wf.secret_refs() if path.startswith(f"jobs.{job.id}.")})
        lines.append("")
        lines.append(f"■ {job.id}" + (f" — {job.name}" if job.name else "") + f"  (줄 {job.line})")
        lines.append(f"    환경 {runner} · 권한 {perm} · 시간 {timeout}")
        if job.needs:
            lines.append(f"    기다림 {', '.join(job.needs)}")
        if secrets:
            lines.append(f"    시크릿 {', '.join(secrets)}")
        if job.is_call:
            lines.append(f"    재사용 워크플로 {job.uses}")
        for step in job.steps:
            what = step.uses or (step.run.strip().splitlines()[0][:50] if step.run else "(빈 단계)")
            extra = ""
            if step.run:
                sites = shellmod.scan(step.run)
                risky = [s for s in sites if s.untrusted and s.quote != "single"]
                if risky:
                    extra = f"  ← 남의 값 {len(risky)}곳"
            lines.append(f"      {step.index + 1}. {what}{extra}  (줄 {step.line})")
    return "\n".join(lines)


def render_uses(audit: Audit) -> str:
    wf = audit.workflow
    lines = [header(audit), "", "부르는 것마다: 고정 방식 · 지금 SHA 인지"]
    rows = []
    for job, step in wf.steps:
        if not step.uses:
            continue
        ref = refsmod.parse_uses(step.uses)
        pin = {"sha": "SHA(고정)", "short-sha": "짧은 SHA", "tag": "태그(옮겨질 수 있음)",
               "branch": "브랜치(바뀜)", "digest": "다이제스트(고정)", "tagless": "태그 없음",
               "expression": "표현식", "local": "이 저장소", "none": "없음"}[ref.pin]
        rows.append((job.id, step.index + 1, ref.name or step.uses, ref.ref or "-", pin,
                     str(step.line)))
    if not rows:
        return "\n".join(lines + ["", "부르는 액션이 없습니다."])
    widths = [max(len(str(row[i])) for row in rows + [("잡", "단계", "이름", "ref", "고정", "줄")])
              for i in range(6)]
    head = ("잡", "단계", "이름", "ref", "고정", "줄")
    lines.append("  ".join(head[i].ljust(widths[i]) for i in range(6)))
    lines.append("  ".join("-" * widths[i] for i in range(6)))
    for row in rows:
        lines.append("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))
    pinned = sum(1 for row in rows if row[4].endswith("(고정)"))
    lines.append("")
    lines.append(f"액션 {len(rows)}개 중 고정 {pinned}개 · 옮겨질 수 있는 것 {len(rows) - pinned}개")
    return "\n".join(lines)


def render_injection(audit: Audit) -> str:
    wf = audit.workflow
    lines = [header(audit), "", "셸에 닿는 표현식 — 어디서 왔고, 어떤 인용부호 안인가"]
    total = 0
    for job, step in wf.steps:
        if not step.run:
            continue
        sites = shellmod.scan(step.run)
        if not sites:
            continue
        lines.append("")
        lines.append(f"■ 잡 {job.id} · 단계 {step.index + 1}  (줄 {step.run_line})")
        for site in sites:
            total += 1
            quote = {"none": "따옴표 없음", "single": "홑따옴표", "double": "큰따옴표",
                     "comment": "주석"}[site.quote]
            mark = "▲" if site.untrusted and site.quote != "single" else "·"
            lines.append(f"  {mark} {site.code}  [{site.category or '?'} · {quote}]")
            if site.reason:
                lines.append(f"      {site.reason}")
            if site.line_text:
                lines.append(f"      | {site.line_text[:80]}")
    if total == 0:
        lines.append("")
        lines.append("run 단계에 표현식이 없습니다.")
    return "\n".join(lines)


def render_secrets(audit: Audit) -> str:
    wf = audit.workflow
    lines = [header(audit), "", "시크릿이 지나는 자리"]
    refs = wf.secret_refs()
    if not refs:
        lines.append("")
        lines.append("이 파일에는 secrets.NAME 이 없습니다.")
        return "\n".join(lines)
    for path, name in refs:
        line = wf.lines.get(path, 1)
        lines.append(f"  · {name}  ← {path} (줄 {line})")
    if "pull_request_target" in wf.events:
        lines.append("")
        lines.append("주의 — pull_request_target 이라 이 시크릿은 포크 PR 에도 전달됩니다.")
    if "pull_request" in wf.events:
        lines.append("")
        lines.append("참고 — pull_request 라 포크 PR 에서는 시크릿이 빈 값이 됩니다.")
    return "\n".join(lines)


def render_compare(before: Audit, after: Audit) -> str:
    d = compare(before, after)
    lines = [
        f"{before.workflow.filename()} → {after.workflow.filename()}",
        f"점수 {d['before_score']} → {d['after_score']} · 판정 {d['before_verdict']} → {d['after_verdict']}",
        f"막음 {d['before_counts']['block']} → {d['after_counts']['block']} · "
        f"주의 {d['before_counts']['warn']} → {d['after_counts']['warn']} · "
        f"참고 {d['before_counts']['info']} → {d['after_counts']['info']}",
        f"사라진 규칙 {', '.join(d['lost_rules']) or '없음'}",
        f"새로 걸린 규칙 {', '.join(d['new_rules']) or '없음'}",
        f"그대로인 규칙 {len(d['kept_rules'])}개",
    ]
    return "\n".join(lines)


def render_catalog(rules: list[rulesmod.Rule] | None = None, domain: str = "") -> str:
    picked = [r for r in (rules or rulesmod.CATALOG) if not domain or r.domain == domain]
    lines = [f"규칙 {len(picked)}종" + (f" (영역 {domain})" if domain else "")]
    current = ""
    for rule in picked:
        if rule.domain != current:
            current = rule.domain
            lines.append("")
            lines.append(f"── {current} — {rulesmod.DOMAINS.get(current, '')}")
        lines.append(f"  {SEV_MARK[rule.severity]} {rule.id:<26} {rule.title}  [{SEV_LABEL[rule.severity]}]")
    return "\n".join(lines)


def render_rule(rule: rulesmod.Rule) -> str:
    return "\n".join([
        f"{rule.id} — {rule.title}  [{SEV_LABEL[rule.severity]} · {rule.domain}]",
        f"  왜: {rule.lesson}",
        f"  문제 아닌 때: {rule.fine_when}",
        f"  고치기: {rule.fix}",
    ])


def to_dict(audit: Audit) -> dict:
    return {
        "file": audit.workflow.path,
        "name": audit.workflow.name,
        "triggers": list(audit.workflow.triggers),
        "score": audit.score,
        "verdict": audit.verdict,
        "counts": audit.counts(),
        "stats": audit.stats(),
        "permissions": audit.workflow.permissions,
        "notes": audit.workflow.notes,
        "findings": [
            {
                "rule": f.rule.id,
                "title": f.rule.title,
                "severity": f.severity,
                "domain": f.domain,
                "where": f.where,
                "line": f.line,
                "detail": f.detail,
                "fix": f.rule.fix,
            }
            for f in audit.findings
        ],
    }


def to_json(audits: list[Audit]) -> str:
    payload = [to_dict(a) for a in audits]
    return json.dumps(payload if len(payload) != 1 else payload[0], ensure_ascii=False, indent=2)


def to_sarif(audits: list[Audit]) -> str:
    """SARIF 2.1.0 — GitHub code scanning 에 그대로 올릴 수 있는 최소 모양."""
    used = {f.rule.id for audit in audits for f in audit.findings}
    rules = []
    for index, rule in enumerate(rulesmod.CATALOG):
        if rule.id not in used:
            continue
        rules.append({
            "id": rule.id,
            "name": rule.title,
            "shortDescription": {"text": rule.title},
            "fullDescription": {"text": rule.lesson},
            "help": {"text": f"{rule.lesson}\n\n문제 아닌 때: {rule.fine_when}\n\n고치기: {rule.fix}"},
            "defaultConfiguration": {
                "level": {"block": "error", "warn": "warning", "info": "note"}[rule.severity]
            },
            "properties": {"domain": rule.domain, "tags": [rule.domain]},
        })
    results = []
    for audit in audits:
        for finding in audit.findings:
            entry = {
                "ruleId": finding.rule.id,
                "level": {"block": "error", "warn": "warning", "info": "note"}[finding.severity],
                "message": {"text": f"{finding.rule.title} — {finding.where}: {finding.detail}"},
                "locations": [{
                    "physicalLocation": {
                        "artifactLocation": {"uri": str(audit.workflow.path).replace("\\", "/")},
                        "region": {"startLine": max(1, finding.line)},
                    }
                }],
                "properties": {"domain": finding.domain, "fix": finding.rule.fix},
            }
            results.append(entry)
    payload = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "ci-guard",
                "version": "0.1.0",
                "informationUri": "https://github.com/where-is-the-error/daily-mcp-skills",
                "rules": rules,
            }},
            "results": results,
        }],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
