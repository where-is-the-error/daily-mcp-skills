"""사람이 읽는 보고서 — 모든 보고서 끝에 이 도구가 판정하지 않는 것을 붙인다."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import fix as fix_mod
from . import rules as rules_mod
from .audit import Audit
from .cookies import Cookie
from .csp import Policy, SourceToken, effective

VERDICT_KO = {"pass": "통과", "warn": "주의", "hold": "보류"}
SEVERITY_KO = {"block": "막음", "warn": "주의", "info": "참고"}
SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
AREA_KO = rules_mod.GROUP_KO

LIMITS = (
    "한계: 응답 헤더 한 벌만 봅니다 — 서버 안에서 헤더가 어떻게 붙는지(미들웨어 순서, 프록시가 덮어쓰는지)와 "
    "브라우저마다 다른 지시어 지원, 실제 본문·스크립트가 그 정책에서 도는지는 확인하지 않습니다. "
    "쿠키 값은 읽지도 출력하지도 않으며(길이만), 공개 접미사는 짧은 목록으로만 근사합니다. "
    "CORS 는 응답 헤더만으로 판단하므로 서버의 허용 목록·인증 로직은 모릅니다. "
    "Permissions-Policy 기능 이름의 최신 목록과 브라우저별 지원도 완전하지 않습니다. "
    "읽지 못한 것은 통과가 아닙니다."
)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def summary(audit: Audit) -> str:
    c = audit.counts()
    return (f"점수 {audit.score}/100 · 판정 {VERDICT_KO[audit.verdict]} "
            f"(막음 {c['block']} · 주의 {c['warn']} · 참고 {c['info']})")


def header(audit: Audit) -> str:
    hs = audit.hs
    parts = [audit.name, f"{len(audit.raw):,}B",
             f"헤더 {len(hs.headers)}개 (이름 {len(hs.names())}개)"]
    if hs.status_line:
        parts.append(hs.status_line.split(" ", 1)[0] if hs.status_line.startswith("HTTP/") else "HTTP")
    if audit.http_status is not None:
        parts.append(f"HTTP {audit.http_status}" + (f" · 리다이렉트 {audit.redirects}" if audit.redirects else ""))
    if audit.context.host:
        parts.append(f"호스트 {audit.context.host}")
    if audit.context.scheme:
        parts.append(f"스킴 {audit.context.scheme}")
    parts.append(_iso(audit.context.now))
    if hs.blocks > 1:
        parts.append(f"블록 {hs.blocks}개 중 마지막")
    return " · ".join(parts)


def group_table(audit: Audit) -> str:
    rows = [f"{'영역':<16}{'막음':>5}{'주의':>5}{'참고':>5}"]
    for group in rules_mod.GROUPS:
        fs = audit.by_group(group)
        if not fs and not audit.hs.headers:
            continue
        rows.append(f"{AREA_KO[group]:<16}"
                    f"{sum(1 for x in fs if x.severity == 'block'):>5}"
                    f"{sum(1 for x in fs if x.severity == 'warn'):>5}"
                    f"{sum(1 for x in fs if x.severity == 'info'):>5}")
    return "\n".join(rows)


def findings(audit: Audit, groups: list[str] | None = None, limit: int = 6,
             severity: str | None = None) -> str:
    chosen = [f for f in audit.sorted_findings()
              if (not groups or f.group in groups) and (not severity or f.severity == severity)]
    if not chosen:
        return "걸린 것이 없습니다."
    lines: list[str] = []
    per_group: dict[str, int] = {}
    current = None
    for f in chosen:
        if groups is None and f.group != current:
            current = f.group
            lines.append("")
            lines.append(f"[{AREA_KO[f.group]}]")
        per_group[f.group] = per_group.get(f.group, 0) + 1
        if per_group[f.group] > limit:
            continue
        lines.append(f"{SEVERITY_MARK[f.severity]} [{f.id}] {f.rule.title}")
        if f.evidence:
            lines.append(f"    측정 {f.evidence}")
        lines.append(f"    할 일 {f.rule.advice}")
    hidden = sum(max(0, c - limit) for c in per_group.values())
    if hidden:
        lines.append(f"... {hidden}건 더 (limit 을 올리면 보입니다)")
    return "\n".join(lines).strip("\n")


def first_advice(audit: Audit, n: int = 5) -> str:
    picked = [f for f in audit.sorted_findings() if f.severity in ("block", "warn")][:n]
    if not picked:
        return "고칠 것 없음"
    return "\n".join(f"  {SEVERITY_MARK[f.severity]} [{f.id}] {f.rule.advice}" for f in picked)


# ---------------------------------------------------------------------- 영역별
def _tokens_text(tokens: list[SourceToken]) -> str:
    if not tokens:
        return "(없음 — 아무것도 허용하지 않음)"
    return " ".join(t.raw for t in tokens)


def _policy_line(policy: Policy, index: int) -> list[str]:
    lines = [f"정책 #{index + 1} · 지시어 {len(policy.directives)}개 · {len(policy.raw)}자"]
    for name in policy.order:
        lines.append(f"  {name}: {_tokens_text(policy.directives[name])}")
    if policy.duplicates:
        lines.append(f"  중복 지시어(뒤엣것 무시): {', '.join(policy.duplicates)}")
    if policy.unknown_directives:
        lines.append(f"  모르는 지시어: {', '.join(policy.unknown_directives)}")
    if policy.deprecated_directives:
        lines.append(f"  폐기된 지시어: {', '.join(policy.deprecated_directives)}")
    if policy.bad_names:
        lines.append(f"  잘못된 지시어 이름: {', '.join(policy.bad_names)}")
    return lines


def csp_text(audit: Audit) -> str:
    csp = audit.csp
    if not csp.present and not csp.report_only_present and not csp.obsolete_headers:
        return "Content-Security-Policy 헤더가 없습니다 — 스크립트 출처를 제한하지 않습니다."
    lines: list[str] = []
    if csp.obsolete_headers:
        lines.append("폐기된 옛 헤더(무시됨): " + " · ".join(v[:70] for v in csp.obsolete_headers))
    if csp.present:
        lines.append(f"집행 정책 {len(csp.enforcing)}개 · 헤더 {len(csp.header_values)}개 · {csp.length}자")
        if len(csp.enforcing) > 1:
            lines.append("정책이 여럿이면 브라우저는 **모든 정책을 만족**해야 허용합니다(교집합).")
        for index, policy in enumerate(csp.enforcing):
            lines.extend(_policy_line(policy, index))
        lines.append("")
        lines.append("[유효 지시어 — 폴백 포함]")
        for directive in ("script-src-elem", "script-src", "script-src-attr", "style-src",
                          "object-src", "base-uri", "form-action", "frame-ancestors",
                          "connect-src", "img-src", "default-src"):
            per = []
            for index, policy in enumerate(csp.enforcing):
                via, toks = effective(policy, directive)
                per.append(f"#{index + 1}→{via or '없음'}" + (f" [{_tokens_text(toks)}]" if via else ""))
            lines.append(f"  {directive}: " + " | ".join(per))
        lines.append("")
        lines.append("[결론]")
        if csp.script_unrestricted:
            lines.append("  스크립트: 제한 없음 (script-src·default-src 없음)")
        else:
            lines.append("  스크립트 'unsafe-inline' 유효: " + ("예" if csp.combined_permits_unsafe_inline() else "아니오"))
            lines.append("  스크립트 'unsafe-eval' 유효: " + ("예" if csp.combined_permits_unsafe_eval() else "아니오"))
            lines.append("  스크립트 *·스킴 전체 허용: " + ("예" if csp.combined_allows_wildcard_hosts() else "아니오"))
            lines.append("  nonce/해시: " + ("있음" if csp.script_has_nonce_or_hash() else "없음"))
        lines.append("  object-src 'none' 으로 차단: " + ("예" if csp.object_blocked() else "아니오"))
        lines.append("  base-uri 제한: " + ("예" if csp.base_uri_defined() and not csp.base_uri_wildcard() else "아니오"))
        lines.append("  form-action 제한: " + ("예" if csp.form_action_defined() and not csp.form_action_wildcard() else "아니오"))
        lines.append("  frame-ancestors: " + ("있음" if csp.frame_ancestors_present else "없음"))
        lines.append("  report-uri/report-to: " + ("있음" if csp.has_report else "없음"))
    if csp.report_only_present:
        lines.append("")
        lines.append(f"Report-Only 정책 {len(csp.report_only)}개 — 위반만 보고하고 막지 않습니다.")
        for index, policy in enumerate(csp.report_only):
            lines.extend(_policy_line(policy, index))
    return "\n".join(lines)


def csp_effective_text(audit: Audit, directive: str = "script-src") -> str:
    csp = audit.csp
    directive = directive.strip().lower()
    if not csp.present:
        return "집행 중인 CSP 가 없습니다 — 이 지시어로 막는 것이 없습니다."
    lines = [f"지시어 {directive}"]
    for index, policy in enumerate(csp.enforcing):
        via, toks = effective(policy, directive)
        if via is None:
            lines.append(f"  정책 #{index + 1}: 이 지시어도 폴백도 없음 → 제한 없음")
        else:
            chain = f"{directive} → {via}" if via != directive else directive
            lines.append(f"  정책 #{index + 1}: {chain} = {_tokens_text(toks)}")
    if len(csp.enforcing) > 1:
        lines.append("  → 브라우저는 모든 정책을 만족한 요청만 허용합니다(교집합).")
    if directive in ("script-src", "script-src-elem", "script-src-attr"):
        restricting = csp.script_restricting()
        if not restricting:
            lines.append("결론: 스크립트 제한 없음 — 어떤 스크립트든 실행됩니다.")
        else:
            lines.append("결론: 'unsafe-inline' 유효=" + ("예" if csp.combined_permits_unsafe_inline() else "아니오")
                         + " · 'unsafe-eval' 유효=" + ("예" if csp.combined_permits_unsafe_eval() else "아니오")
                         + " · 전체 허용=" + ("예" if csp.combined_allows_wildcard_hosts() else "아니오"))
    return "\n".join(lines)


def hsts_text(audit: Audit) -> str:
    h = audit.hsts
    if not h.present:
        return "Strict-Transport-Security 헤더가 없습니다."
    lines = [f"원문: {h.values[0] if h.values else '(빈 값)'}"
             + (f" · 헤더 {len(h.values)}개" if len(h.values) > 1 else "")]
    if h.duplicate_headers:
        lines.append("헤더가 두 번 이상 — RFC 는 이 경우 HSTS 를 전부 무시하라고 합니다.")
    lines.append("max-age " + (f"{h.max_age:,}초 ({h.max_age / 86400:.0f}일)" if h.max_age is not None
                              else ("읽지 못함" if h.max_age_present else "없음")))
    lines.append(f"includeSubDomains {'있음' if h.include_subdomains else '없음'} · "
                 f"preload {'있음' if h.preload else '없음'}")
    if h.unknown_directives:
        lines.append("모르는 지시어: " + ", ".join(h.unknown_directives))
    if audit.context.scheme == "http":
        lines.append("HTTP 응답의 HSTS 는 브라우저가 무시합니다.")
    if h.max_age is not None:
        lines.append("preload 등재 조건(1년+includeSubDomains+preload): "
                     + ("충족" if h.max_age >= 31536000 and h.include_subdomains and h.preload else "미충족"))
    return "\n".join(lines)


def _cookie_line(c: Cookie, now) -> str:
    state = "지남" if c.expired(now) else "유효"
    life = c.lifetime_seconds(now)
    life_txt = "세션" if life is None else (f"{life / 86400:.0f}일" if life > 0 else f"{life:.0f}초")
    return (f"  {c.name or '(이름 없음)'} · 값 {c.value_preview} · {c.attributes_text()} · "
            f"수명 {life_txt}({state}) · {c.size}B")


def cookie_text(audit: Audit) -> str:
    if not audit.cookies:
        return "Set-Cookie 가 없습니다."
    lines = [f"Set-Cookie {len(audit.cookies)}개 (값은 길이만 표시)"]
    for c in audit.cookies:
        lines.append(_cookie_line(c, audit.context.now))
        if c.unknown_attrs:
            lines.append(f"      모르는 속성: {', '.join(c.unknown_attrs)}")
        if c.invalid_attrs:
            lines.append(f"      읽지 못한 속성: {', '.join(c.invalid_attrs)}")
        if c.duplicate_attrs:
            lines.append(f"      중복 속성: {', '.join(c.duplicate_attrs)}")
    return "\n".join(lines)


def frame_text(audit: Audit) -> str:
    f = audit.facts
    csp = audit.csp
    lines = ["X-Frame-Options: " + (", ".join(f.xfo_values) if f.xfo_values else "(없음)")]
    if csp.present:
        defs = csp.frame_ancestors_defs()
        lines.append("CSP frame-ancestors: " + (" | ".join(_tokens_text(t) for t in defs) if defs else "(없음)"))
    else:
        lines.append("CSP frame-ancestors: (집행 CSP 없음)")
    lines.append("보호: " + ("있음" if (f.xfo_kinds and any(k in ('deny', 'sameorigin') for k in f.xfo_kinds))
                          or (csp.present and csp.frame_ancestors_present and not csp.frame_ancestors_all_allow_all())
                          else "없음"))
    return "\n".join(lines)


def browser_text(audit: Audit) -> str:
    f = audit.facts
    lines = [
        f"X-Content-Type-Options: {', '.join(f.xcto_values) if f.xcto_values else '(없음)'}",
        f"Content-Type: {f.content_type or '(없음)'}"
        + (f" · media={f.content_type_media} · charset={f.content_type_charset or '없음'}"
           if f.content_type else ""),
        f"Referrer-Policy: {', '.join(f.referrer_values) if f.referrer_values else '(없음)'}"
        + (f" → 적용 {f.referrer_effective}" if f.referrer_effective else ""),
        f"Permissions-Policy: " + (", ".join(f"{k}={v}" for k, v in f.permission_features.items())
                                   if f.permission_features else "(없음)")
        + (f" · 전체 허용 {', '.join(f.permission_wildcard)}" if f.permission_wildcard else ""),
        f"COOP: {', '.join(f.coop_values) if f.coop_values else '(없음)'} ({f.coop_state})",
        f"COEP: {', '.join(f.coep_values) if f.coep_values else '(없음)'} ({f.coep_state})",
        f"CORP: {', '.join(f.corp_values) if f.corp_values else '(없음)'} ({f.corp_state})",
    ]
    return "\n".join(lines)


def cors_text(audit: Audit) -> str:
    f = audit.facts
    if not (f.acao_values or f.acac_present or f.acam_values or f.acah_values):
        return "CORS 헤더가 없습니다 (교차출처 요청을 허용하지 않음)."
    lines = [
        "Access-Control-Allow-Origin: " + (", ".join(f.acao_values) if f.acao_values else "(없음)"),
        "Access-Control-Allow-Credentials: " + ("true" if f.acac_true else ("false" if f.acac_present else "(없음)")),
        "Access-Control-Allow-Methods: " + (", ".join(f.acam_values) if f.acam_values else "(없음)"),
        "Access-Control-Allow-Headers: " + (", ".join(f.acah_values) if f.acah_values else "(없음)"),
        "Vary: " + (", ".join(f.vary_tokens) if f.vary_tokens else "(없음)"),
    ]
    if audit.context.origin:
        lines.append(f"요청 Origin 맥락: {audit.context.origin}")
    if any(v == "*" for v in f.acao_values) and f.acac_true:
        lines.append("결론: ACAO * 와 credentials — 브라우저가 응답을 거부합니다.")
    elif any(v == "*" for v in f.acao_values):
        lines.append("결론: 모든 출처 허용 (인증 없음).")
    elif f.acao_values:
        lines.append("결론: 구체 출처 허용 — 허용 목록이 맞는지 사람이 확인하세요.")
    return "\n".join(lines)


def disclosure_text(audit: Audit) -> str:
    f = audit.facts
    lines = [
        "Server: " + (", ".join(f.server_values) if f.server_values else "(없음)")
        + (f" — 버전 노출: {', '.join(f.server_versioned)}" if f.server_versioned else ""),
        "X-Powered-By: " + (", ".join(f.x_powered_by) if f.x_powered_by else "(없음)"),
        "ASP.NET 버전 헤더: " + (", ".join(f.aspnet_versions) if f.aspnet_versions else "(없음)"),
        "X-Generator: " + (", ".join(f.x_generator) if f.x_generator else "(없음)"),
        "X-Debug: " + (", ".join(f.x_debug) if f.x_debug else "(없음)"),
        "폐기 헤더 — X-XSS-Protection: " + (", ".join(f.xss_protection_values) or "(없음)")
        + " · Expect-CT: " + (", ".join(f.expect_ct) or "(없음)")
        + " · Public-Key-Pins: " + (", ".join(f.pkp) or "(없음)")
        + " · Feature-Policy: " + (", ".join(f.feature_policy) or "(없음)"),
        "Cache-Control: " + (", ".join(f.cache_control_values) if f.cache_control_values else "(없음)")
        + (f" · Set-Cookie {len(audit.cookies)}개" if audit.cookies else ""),
    ]
    return "\n".join(lines)


def header_detail(audit: Audit, name: str) -> str:
    key = name.strip().lower()
    values = audit.hs.get_all(key)
    if not values:
        raise ValueError(f"그런 헤더가 없습니다: {name}")
    lines = [f"{name} × {len(values)}"]
    if key == "set-cookie":
        for c in audit.cookies:
            lines.append(_cookie_line(c, audit.context.now))
    else:
        for value in values:
            lines.append(f"  {value}")
    return "\n".join(lines)


def fix_actions_text(audit: Audit) -> str:
    auto: list[str] = []
    manual: list[str] = []
    for f in audit.sorted_findings():
        (auto if fix_mod.is_auto(f.id) else manual).append(f.id)
    # 중복 제거(순서 유지)
    auto = list(dict.fromkeys(auto))
    manual = list(dict.fromkeys(manual))
    lines = ["[자동] 새 헤더 파일을 쓰면 없어지는 것"]
    if auto:
        for rid in auto:
            rule = rules_mod.BY_ID[rid]
            lines.append(f"  - [{rid}] {rule.title} → {rule.advice}")
    else:
        lines.append("  (없음)")
    lines.append("")
    lines.append("[사람] 정책을 정해야 하는 것 (CSP 출처·기능 허용·수명 등)")
    if manual:
        for rid in manual:
            rule = rules_mod.BY_ID[rid]
            lines.append(f"  - [{rid}] {rule.title} → {rule.advice}")
    else:
        lines.append("  (없음)")
    lines.append("")
    lines.append("CSP 는 write_fixed_headers(csp=\"...\") 처럼 사람이 정한 값을 넣을 수 있습니다.")
    return "\n".join(lines)


def fix_result_text(res: fix_mod.FixResult) -> str:
    cmp_ = fix_mod.compare_audits(res.before, res.after)
    lines = [
        f"새 파일 {res.out_path} · 점수 {res.before.score} → {res.after.score} · 판정 "
        f"{VERDICT_KO[res.before.verdict]} → {VERDICT_KO[res.after.verdict]}",
        f"자동으로 바꾼 것 {len(res.applied)}개:" if res.applied else "자동으로 바꾼 것 0개",
    ]
    for item in res.applied:
        lines.append(f"  - {item}")
    lines.append(f"해결 {len(cmp_.resolved)}개" + (f" ({', '.join(cmp_.resolved)})" if cmp_.resolved else ""))
    lines.append(f"남은 규칙 {len(cmp_.remaining)}개" + (f" ({', '.join(cmp_.remaining)})" if cmp_.remaining else ""))
    lines.append(f"새로 생김 {len(cmp_.added)}개" + (f" ({', '.join(cmp_.added)})" if cmp_.added else ""))
    remaining_after = sorted({f.id for f in res.after.findings})
    if remaining_after:
        lines.append("남은 규칙 자세히:")
        for rid in remaining_after:
            rule = rules_mod.BY_ID[rid]
            lines.append(f"  - {SEVERITY_MARK[rule.severity]} [{rid}] {rule.title}")
    return "\n".join(lines)


def compare_text(cmp_: fix_mod.Comparison) -> str:
    b, a = cmp_.before, cmp_.after
    lines = [
        f"before {b.score}/100 {VERDICT_KO[b.verdict]} (막음 {b.counts()['block']} · 주의 {b.counts()['warn']}) → "
        f"after {a.score}/100 {VERDICT_KO[a.verdict]} (막음 {a.counts()['block']} · 주의 {a.counts()['warn']})",
        f"해결 {len(cmp_.resolved)}개" + (f" ({', '.join(cmp_.resolved)})" if cmp_.resolved else ""),
        f"남음 {len(cmp_.remaining)}개" + (f" ({', '.join(cmp_.remaining)})" if cmp_.remaining else ""),
        f"새로 생김 {len(cmp_.added)}개" + (f" ({', '.join(cmp_.added)})" if cmp_.added else ""),
    ]
    if cmp_.headers_added:
        lines.append("헤더 추가: " + ", ".join(cmp_.headers_added))
    if cmp_.headers_removed:
        lines.append("헤더 제거: " + ", ".join(cmp_.headers_removed))
    if cmp_.headers_changed:
        lines.append("헤더 변경: " + ", ".join(cmp_.headers_changed))
    return "\n".join(lines)


def to_json(audit: Audit) -> str:
    data = {
        "name": audit.name,
        "bytes": len(audit.raw),
        "headers": len(audit.hs.headers),
        "score": audit.score,
        "verdict": audit.verdict,
        "counts": audit.counts(),
        "context": {"host": audit.context.host, "scheme": audit.context.scheme,
                    "origin": audit.context.origin, "now": _iso(audit.context.now)},
        "http_status": audit.http_status,
        "redirects": audit.redirects,
        "parse_notes": audit.hs.notes,
        "csp": {
            "enforcing_policies": len(audit.csp.enforcing),
            "report_only_policies": len(audit.csp.report_only),
            "script_unrestricted": audit.csp.script_unrestricted if audit.csp.present else None,
            "unsafe_inline_script": audit.csp.combined_permits_unsafe_inline(),
            "unsafe_eval": audit.csp.combined_permits_unsafe_eval(),
            "wildcard_script": audit.csp.combined_allows_wildcard_hosts(),
            "object_blocked": audit.csp.object_blocked(),
            "frame_ancestors": audit.csp.frame_ancestors_present,
            "directives": [p.order for p in audit.csp.enforcing],
        },
        "hsts": {
            "present": audit.hsts.present, "max_age": audit.hsts.max_age,
            "include_subdomains": audit.hsts.include_subdomains, "preload": audit.hsts.preload,
            "duplicate": audit.hsts.duplicate_headers,
        },
        "cookies": [
            {"name": c.name, "value_len": c.value_len, "secure": c.secure, "httponly": c.httponly,
             "samesite": c.samesite, "domain": c.domain, "path": c.path, "max_age": c.max_age,
             "size": c.size}
            for c in audit.cookies
        ],
        "findings": [
            {"id": f.id, "group": f.group, "severity": f.severity, "title": f.rule.title,
             "message": f.message, "owasp": f.rule.owasp, "cheat_sheet": f.rule.cheat}
            for f in audit.sorted_findings()
        ],
        "limits": LIMITS,
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def overview_text(tool_count: int = 21) -> str:
    c = rules_mod.count_by_severity()
    return (
        "headers-guard — 사이트를 열기 전에 '브라우저가 이 응답 헤더를 정말 그렇게 읽는지' 재는 MCP.\n"
        f"규칙 {len(rules_mod.RULES)}종({len(rules_mod.GROUPS)}영역: 막음 {c['block']}·주의 {c['warn']}·참고 {c['info']}) · "
        f"툴 {tool_count}개 · 런타임 의존성 httpx·mcp 뿐.\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0 · 판정: 막음이 있으면 보류, 주의만 있으면 주의.\n"
        "CSP 는 지시어 폴백(script-src-elem → script-src → default-src)과 multiple policy 교집합, "
        "nonce·해시가 있으면 'unsafe-inline' 무시, 'strict-dynamic' 의 호스트 무시를 계산합니다. "
        "Set-Cookie 는 속성만 읽고 값은 절대 출력하지 않습니다. 고칠 수 있는 것은 새 헤더 파일에 쓰고 다시 재며 "
        "원본 덮어쓰기는 거부합니다.\n"
        "한계: " + LIMITS.replace("한계: ", "")
    )
