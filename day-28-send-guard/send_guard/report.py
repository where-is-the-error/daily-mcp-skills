"""출력 — 같은 사실을 사람이 읽는 순서로.

점수·판정 → 도메인 네 갈래(SPF·DMARC·DKIM·MX) → 메일별 → 걸린 것 → 한계.
"""

from __future__ import annotations

import json
from typing import Any

from . import alignment as AL, dkim as D, dmarc as DM, rules, spf as S
from .bundle import Audit, LIMITS
from .model import Finding, MARK, GATE, sort_findings


def _mark(severity: str) -> str:
    return MARK.get(severity, "·")


def render_findings(findings: list[Finding], limit: int = 30, evidence: bool = True) -> str:
    lines: list[str] = []
    for finding in findings[:limit]:
        rule = rules.RULES.get(finding.rule)
        severity = rule.severity if rule else "info"
        line = f"{_mark(severity)} [{finding.rule}] {finding.subject}: {finding.message}"
        lines.append(line)
        if evidence and finding.evidence:
            lines.append(f"    증거 {finding.evidence}")
    if len(findings) > limit:
        lines.append(f"… 외 {len(findings) - limit}건")
    return "\n".join(lines)


def render_summary(audit: Audit, limit: int = 10) -> str:
    counts = audit.counts()
    lines = [
        f"점수 {audit.score}/100 · 판정 {audit.verdict} "
        f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']}) · "
        f"메일 {len(audit.messages)}통",
        f"도메인 {audit.bundle.domain} · 셀렉터 "
        f"{', '.join(audit.bundle.selectors) or '지정 없음'} · "
        f"레코드 {len(audit.bundle.records)}개"
        + (f" · 저장 시각 {audit.bundle.meta.get('fetched_at')}"
           if audit.bundle.meta.get("fetched_at") else ""),
    ]
    domain_findings = [f for f in audit.findings()
                       if f.area in ("spf", "dmarc", "dkim", "mx")]
    message_findings = [f for f in audit.findings()
                        if f.area in ("message", "alignment")]
    if domain_findings:
        lines.append("")
        lines.append("도메인 —")
        lines.append(render_findings(domain_findings, limit=limit))
    if message_findings:
        lines.append("")
        lines.append("메일 —")
        lines.append(render_findings(message_findings, limit=limit))
    others = [f for f in audit.findings() if f.area in ("address", "lookalike")]
    if others:
        lines.append("")
        lines.append("주소·변형 —")
        lines.append(render_findings(others, limit=limit))
    if not audit.findings():
        lines.append("✓ 걸린 것이 없습니다.")
    return "\n".join(lines)


def render_domains(audit: Audit) -> str:
    lines: list[str] = []
    spf = audit.parts["spf"]
    facts = spf.facts
    lines.append(f"SPF — {facts.get('record') or '(없음)'}")
    if facts.get("record"):
        lines.append(f"  {S.summary(spf)}")
        if facts.get("include_trace"):
            for line in facts["include_trace"]:
                lines.append(f"  {line}")
    dmarc = audit.parts["dmarc"]
    lines.append(f"DMARC — {dmarc.facts.get('record') or '(없음)'}")
    if dmarc.facts.get("record"):
        lines.append(f"  {DM.summary(dmarc)}")
        if dmarc.facts.get("inherited"):
            lines.append(f"  자기 이름 레코드 없음 → {dmarc.facts.get('source')} 에서 물려받음")
    dkim = audit.parts["dkim"]
    lines.append(f"DKIM — {D.summary(dkim)}")
    for key in dkim.facts.get("keys", []):
        where = f"{key['selector']}._domainkey.{audit.bundle.domain}"
        extra = f" ← CNAME {key['cname']}" if key["cname"] else ""
        lines.append(f"  · {where} {key['k']} {key['bits']}b"
                     f"{' · 폐기' if key['revoked'] else ''}"
                     f"{' · 테스트' if key['testing'] else ''}{extra}")
    mx = audit.parts["mx"]
    lines.append(f"MX — {', '.join(mx.facts.get('mx', [])) or '(없음)'}")
    return "\n".join(lines)


def render_messages(audit: Audit) -> str:
    lines: list[str] = []
    for name in audit.messages:
        report = audit.parts.get(f"message:{name}")
        if report is None:
            continue
        counts = rules.counts(report.findings)
        lines.append(f"{name} — 점수 {rules.score(report.findings)}/100 · "
                     f"{rules.verdict(report.findings)} "
                     f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']})")
        for finding in sort_findings(report.findings):
            rule = rules.RULES.get(finding.rule)
            lines.append(f"  {_mark(rule.severity if rule else 'info')} {finding.message}")
    return "\n".join(lines) or "메일 없음"


def render_message(audit: Audit, name: str) -> str:
    report = audit.parts.get(f"message:{name}")
    if report is None:
        keys = [item.split(":", 1)[1] for item in audit.parts if item.startswith("message:")]
        if name not in keys and keys:
            return f"메일을 찾지 못했습니다: {name} (있는 것: {', '.join(keys)})"
        return f"메일을 찾지 못했습니다: {name}"
    lines = [f"{name} — {rules.score(report.findings)}/100 · {rules.verdict(report.findings)}"]
    facts = report.facts
    lines.append(f"From {facts.get('from', '?')} · To {facts.get('to', '?')}")
    lines.append(f"제목 {facts.get('subject', '?')}")
    lines.append(f"{facts.get('size', 0):,}바이트 · {facts.get('content_type', '?')} · "
                 f"파트 {', '.join(facts.get('parts', [])) or '없음'} · "
                 f"링크 {facts.get('links', 0)}개")
    lines.append("")
    lines.append(render_findings(sort_findings(report.findings), limit=40))
    align = audit.parts.get(f"alignment:{name}")
    if align is not None:
        lines.append("")
        lines.append("정렬 — " + ", ".join(f"{key}={value}" for key, value in align.facts.items()
                                           if not isinstance(value, list)))
        lines.append(render_findings(sort_findings(align.findings), limit=10))
    return "\n".join(lines)


def render_area(audit: Audit, area: str) -> str:
    findings = audit.area(area)
    if not findings:
        return f"{rules.AREA_TITLE.get(area, area)} — 걸린 것이 없습니다"
    return "\n".join([
        rules.AREA_TITLE.get(area, area),
        render_findings(findings, limit=40),
    ])


def render_rules(area: str = "") -> str:
    lines: list[str] = []
    for name, items in rules.by_area().items():
        if area and name != area:
            continue
        counts = {severity: sum(1 for rule in items if rule.severity == severity)
                  for severity in ("block", "warn", "info")}
        lines.append(f"## {rules.AREA_TITLE[name]} — {len(items)}종 "
                     f"(막음 {counts['block']} · 주의 {counts['warn']} · 참고 {counts['info']})")
        for rule in items:
            lines.append(f"{_mark(rule.severity)} {rule.rule} — {rule.title}")
    lines.append("")
    lines.append(f"합계 {len(rules.catalog(area))}종 "
                 f"(막음 {sum(1 for r in rules.catalog(area) if r.severity == 'block')} · "
                 f"주의 {sum(1 for r in rules.catalog(area) if r.severity == 'warn')} · "
                 f"참고 {sum(1 for r in rules.catalog(area) if r.severity == 'info')})")
    return "\n".join(lines)


def render_rule(name: str) -> str:
    rule = rules.RULES.get(name)
    if rule is None:
        close = [item for item in rules.RULES if name.lower() in item][:6]
        return f"규칙을 찾지 못했습니다: {name}" + (f" (비슷한 것: {', '.join(close)})" if close else "")
    lines = [
        f"{_mark(rule.severity)} {rule.rule} — {rule.title}",
        f"영역 {rule.area} · 심각도 {rule.severity}",
        "",
        f"왜: {rule.why}",
        f"고치기: {rule.fix}",
    ]
    if rule.ok:
        lines.append(f"괜찮을 때: {rule.ok}")
    return "\n".join(lines)


def render_compare(diff: dict[str, Any]) -> str:
    before, after = diff["before"], diff["after"]
    lines = [
        f"전  {before['score']}/100 · {before['verdict']} "
        f"(막음 {before['counts']['block']} · 주의 {before['counts']['warn']})",
        f"후  {after['score']}/100 · {after['verdict']} "
        f"(막음 {after['counts']['block']} · 주의 {after['counts']['warn']})",
        "",
        f"해결 {len(diff['resolved'])}건 · 남음 {len(diff['kept'])}건 · 새로 생김 {len(diff['introduced'])}건",
    ]
    for group, label in (("resolved", "해결"), ("introduced", "새로 생김"), ("kept", "남음")):
        items = diff[group]
        if not items:
            continue
        lines.append("")
        lines.append(f"{label} —")
        for item in items[:30]:
            lines.append(f"{_mark(item.get('severity', 'info'))} [{item['rule']}] "
                         f"{item['subject']}: {item['message']}")
    return "\n".join(lines)


def render_overview(audit: Audit | None = None) -> str:
    lines = [
        "# send-guard — 보내기 전에, 이 메일이 도착하는지",
        "",
        "메일 한 통은 세 도메인으로 인증됩니다: From(보이는 발신자), 반송(MAIL FROM), 서명(DKIM d=).",
        "DMARC 는 앞의 둘이 같은 조직인지 보고, 실패했을 때 무엇을 할지 정합니다.",
        "",
        f"규칙 {len(rules.RULES)}종 — " + ", ".join(
            f"{name} {len(items)}" for name, items in rules.by_area().items()),
        "",
        "읽는 것: DNS TXT/MX/A (DoH 또는 저장된 레코드) · 메일 헤더와 MIME",
        "하지 않는 것: 발송, 레코드 변경, DKIM 서명 검증, SMTP 메일함 확인",
        "",
        "한계:",
    ]
    lines.extend(f"- {item}" for item in LIMITS)
    if audit is not None:
        lines.append("")
        lines.append(f"지금 연 대상: {audit.bundle.domain} · 점수 {audit.score}/100 · "
                     f"판정 {audit.verdict}")
    return "\n".join(lines)


def render_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def render_lookalike(audit: Audit) -> str:
    report = audit.parts.get("lookalike")
    if report is None:
        return "변형 도메인 검사가 꺼져 있습니다(domain.json 의 lookalike.enabled)"
    facts = report.facts
    registered = facts.get("registered", [])
    unprotected = facts.get("unprotected", [])
    lines = [f"변형 {facts.get('permutations', 0)}개를 만들었고, 등록된 것 {len(registered)}개 · "
             f"DMARC 로 막지 못하는 것 {len(unprotected)}개"]
    if registered:
        lines.append("등록: " + ", ".join(registered[:12]))
    if unprotected:
        lines.append("인증 없음: " + ", ".join(f"{item['name']}({item['policy'] or '없음'})"
                                               for item in unprotected[:12]))
    lines.append("")
    lines.append(render_findings(sort_findings(report.findings), limit=20))
    return "\n".join(lines)
