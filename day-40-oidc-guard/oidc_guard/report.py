"""보고서 — 묶음을 사람이 읽는 줄로 만든다."""

from __future__ import annotations

import json

from . import audit as audit_mod
from . import jwtcodec as J
from . import model as M
from . import verify as V
from .rules import AREA_KO, AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, RULES, WARN, catalog_lines

LIMITATIONS = [
    "네트워크를 쓰지 않습니다 — discovery URL·JWKS 를 직접 받아 오지 않고, 받아 온 텍스트만 읽습니다",
    "서명 검증은 공개키(JWKS)·제공한 HS 비밀·기본 단어장까지만 합니다 — 미지원 알고리즘과 kid 가 맞지 않는 토큰은 '확인' 으로 남깁니다",
    "토큰의 `iss` 를 검증 기준으로 삼지 않습니다 — 기대한 issuer·audience 는 토큰 밖(검증 기준)에서 와야 합니다",
    "IdP 에 로그인하거나 실제 인가 코드 흐름을 돌리지 않습니다 — 서버가 정말 PKCE S256 을 받는지는 판정하지 않습니다",
    "발급자 서버 설정·키 회전 상태·폐기 목록은 알 수 없습니다",
    "암호화 토큰(JWE)은 복호화하지 않습니다",
    "HS* 비밀키는 제공하거나 흔한 단어장에서 찾을 때만 확인합니다 — 단어장에 없다고 강한 비밀은 아닙니다",
]


def header(bundle: M.Bundle) -> str:
    return bundle.summary()


def finding_line(f: audit_mod.Finding) -> str:
    loc = f" ({f.where})" if f.where else ""
    return f"  [{f.rule}] {f.detail}{loc}"


def finding_lines(result: audit_mod.AuditResult, limit: int | None = None) -> list[str]:
    ordered = result.by_severity()
    if limit is not None:
        ordered = ordered[:limit]
    out = [finding_line(f) for f in ordered]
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


def audit_text(bundle: M.Bundle, result: audit_mod.AuditResult, limit: int = 20,
               grouped: bool = False) -> str:
    lines = [header(bundle), result.summary_line()]
    lines.extend(grouped_lines(result, limit) if grouped else finding_lines(result, limit))
    lines.append("한계: " + " · ".join(LIMITATIONS[:3]))
    return "\n".join(lines)


def _json_block(title: str, obj) -> str:
    return f"{title}:\n" + json.dumps(obj, ensure_ascii=False, indent=2)


def token_decode_text(entry: M.TokenEntry) -> str:
    parsed = entry.parsed
    lines = [f"토큰 {entry.label} · 종류 {entry.kind} · 서명 검증 없음 (decoded ≠ verified)"]
    if parsed.error:
        lines.append(f"  읽지 못했다: {parsed.error} — {parsed.error_detail}")
        return "\n".join(lines)
    if parsed.kind == "jwe":
        lines.append("  JWE(암호화 토큰, 5칸) — 복호화하지 않는다")
        return "\n".join(lines)
    lines.append(_json_block("header", parsed.header))
    lines.append(_json_block("payload", parsed.payload))
    lines.append("표준 클레임:")
    payload = entry.payload()
    for claim in ("iss", "sub", "aud", "exp", "nbf", "iat", "jti", "nonce", "scope", "azp", "typ"):
        if claim in payload:
            lines.append(f"  {claim:<6} = {payload[claim]!r}")
    for claim in ("exp", "nbf", "iat", "auth_time"):
        value = V._int_value(payload.get(claim))
        if value is not None:
            lines.append(f"  {claim:<6} → {V.iso(value)} (UTC)")
    if parsed.signature is not None:
        lines.append(f"  signature: {len(parsed.signature)}바이트")
    if parsed.notices:
        lines.append("  흔적: " + ", ".join(f"{n.code}({n.detail})" for n in parsed.notices))
    if parsed.header_dups or parsed.payload_dups:
        lines.append("  중복 키: " + ", ".join(parsed.header_dups + parsed.payload_dups))
    return "\n".join(lines)


def token_expiry_text(entry: M.TokenEntry, now: int) -> str:
    payload = entry.payload()
    exp = V._int_value(payload.get("exp"))
    if exp is None:
        return "exp 없음 — 만료를 알 수 없다"
    if exp <= now:
        return f"만료됨 (exp {V.iso(exp)}, {now - exp}s 지남)"
    return f"유효 (exp {V.iso(exp)}, {exp - now}s 남음)"


def discovery_report_text(bundle: M.Bundle) -> str:
    doc = bundle.discovery
    if doc is None:
        return "discovery 문서가 없다"
    lines = [doc.summary()]
    if not doc.is_dict():
        return lines[0]
    from .oidc import ENDPOINT_KEYS
    for key in ENDPOINT_KEYS:
        value = doc.get(key)
        if isinstance(value, str) and value:
            lines.append(f"  {key:<44} {value}")
    for key in ("response_types_supported", "grant_types_supported", "code_challenge_methods_supported",
                "token_endpoint_auth_methods_supported", "id_token_signing_alg_values_supported",
                "subject_types_supported", "scopes_supported", "authorization_response_iss_parameter_supported"):
        if key in doc.raw:
            lines.append(f"  {key}: {doc.get(key)}")
    return "\n".join(lines)


def jwks_report_text(bundle: M.Bundle) -> str:
    jwks = bundle.jwks
    if jwks is None:
        return "JWKS 가 없다"
    lines = [jwks.summary()]
    for key in jwks.keys:
        bits = f"{key.bits}bit" if key.bits else "-"
        extras = []
        if key.exponent is not None:
            extras.append(f"e={key.exponent}")
        if key.crv:
            extras.append(f"crv={key.crv}")
        if key.private_members:
            extras.append("개인키 재료: " + ",".join(key.private_members))
        if key.x5c_cert is not None:
            extras.append(f"x5c 만료 {key.x5c_not_after:%Y-%m-%d}")
        if key.x5c_error:
            extras.append(f"x5c 오류 {key.x5c_error}")
        if key.params_error:
            extras.append(f"오류: {key.params_error}")
        lines.append(f"  #{key.index} kid={key.kid!r} kty={key.kty} alg={key.alg} use={key.use} {bits} "
                     + " ".join(extras))
    return "\n".join(lines)


def verify_text(bundle: M.Bundle, entry: M.TokenEntry) -> str:
    res = V.verify_token(bundle, entry)
    sig = res.signature
    lines = [f"검증 {entry.label}: {'수락' if res.accepted else '거부'}"
             + ("" if sig is None else f" · 서명 {sig.status} ({sig.detail})")]
    for check in res.checks:
        mark = "✓" if check.ok else "✗"
        lines.append(f"  {mark} {check.name:<10} {check.detail}")
    if any(c.name == "exp" for c in res.checks) or any(c.name == "exp_present" for c in res.checks):
        lines.append("  " + token_expiry_text(entry, bundle.expected.resolved_now()))
    return "\n".join(lines)


def compare_text(before: audit_mod.AuditResult, after: audit_mod.AuditResult) -> str:
    diff = audit_mod.compare_audits(before, after)
    return (f"전: 점수 {diff['before_score']}/100 · {before.verdict_ko()} "
            f"(막음 {diff['before_counts'].get(BLOCK, 0)} · 주의 {diff['before_counts'].get(WARN, 0)} · "
            f"참고 {diff['before_counts'].get(NOTE, 0)} · 확인 {diff['before_counts'].get(HOLD, 0)})\n"
            f"후: 점수 {diff['after_score']}/100 · {after.verdict_ko()} "
            f"(막음 {diff['after_counts'].get(BLOCK, 0)} · 주의 {diff['after_counts'].get(WARN, 0)} · "
            f"참고 {diff['after_counts'].get(NOTE, 0)} · 확인 {diff['after_counts'].get(HOLD, 0)})\n"
            f"해결 {len(diff['resolved'])}종 · 새로 생김 {len(diff['new'])}종 · 남음 {len(diff['remaining'])}종"
            + (f" — 남음: {', '.join(diff['remaining'][:12])}" if diff["remaining"] else "")
            + (f"\n새로 생김: {', '.join(diff['new'])}" if diff["new"] else ""))


def harden_plan_text(plan: dict) -> str:
    lines = ["고치기 계획 — 자동 수정과 사람이 정할 것을 나눈다"]
    lines.append(f"  자동 수정 가능 {len(plan['auto'])}종: " + (", ".join(plan["auto"]) or "없음"))
    lines.append(f"  사람이 정한다 {len(plan['human'])}종: " + (", ".join(plan["human"]) or "없음"))
    lines.append("  자동 수정은 discovery·JWKS 의 새 파일에만 쓰고 다시 읽어 채점한다. 토큰은 고치지 않는다.")
    return "\n".join(lines)


def verification_text(steps: list[str]) -> str:
    return "검증 계획 (실행하지 않음):\n" + "\n".join("  " + s for s in steps)


def catalog_text(area: str | None = None) -> str:
    return "\n".join(catalog_lines(area))


def explain_text(rule_id: str) -> str:
    r = RULES[rule_id]
    return (f"[{r.id}] {r.title}\n"
            f"  영역: {r.area} · {AREA_KO[r.area]} · 심각도: {r.severity} ({LABEL_KO[r.severity]}, −{audit_mod.PENALTY[r.severity]})\n"
            f"  할 일: {r.hint}\n"
            f"  근거: {r.basis}")


def overview_text(tool_count: int) -> str:
    counts: dict[str, int] = {}
    for r in RULES.values():
        counts[r.severity] = counts.get(r.severity, 0) + 1
    return "\n".join([
        "oidc-guard — OIDC discovery · JWKS · JWT 를 믿기 전에 읽고 재는 MCP",
        f"규칙 {len(RULES)}종 (막음 {counts.get(BLOCK, 0)} · 주의 {counts.get(WARN, 0)} · "
        f"참고 {counts.get(NOTE, 0)} · 확인 {counts.get(HOLD, 0)}) · 영역 {len(AREA_ORDER)}개 · 툴 {tool_count}개",
        "영역: " + " · ".join(f"{AREA_KO[a]}({a})" for a in AREA_ORDER),
        "",
        "읽는 것: discovery 문서(/.well-known/openid-configuration) · JWKS · JWT(헤더·클레임) ·",
        "          RFC 9728 보호 리소스 메타데이터 · 검증 기준(기대 issuer·audience·허용 alg·leeway)",
        "하는 것: 디코딩(검증 아님) · 서명 확인(공개키·제공한 HS 비밀·기본 단어장) · 클레임 판정 ·",
        "          점수·판정(통과/주의/보류) · 자동 수정본을 새 파일에 쓰고 다시 채점 · 검증 계획",
        "하지 않는 것: 네트워크 · IdP 로그인 · 토큰 재서명 · JWE 복호화 · 발급자 서버 설정 판정",
        "모르는 것은 '확인(hold)' 으로 남기고 통과로 바꾸지 않는다.",
    ])
