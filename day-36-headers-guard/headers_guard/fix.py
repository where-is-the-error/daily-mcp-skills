"""고치기 — 기계적으로 안전한 것만 새 헤더 파일에 쓴다. 원본 덮어쓰기 거부, 쓴 뒤 스스로 다시 잰다.

자동으로 하는 것: 폐기·노출 헤더 제거, 빠진 기준선 헤더 추가(XCTO·Referrer·HSTS·XFO),
쿠키에 Secure·HttpOnly(세션 이름)·SameSite=Lax·접두 조건 보정, 잘못된 CORS 조합 정리,
쿠키 응답의 Cache-Control private/no-store, 헤더 한 줄 정리.
자동으로 하지 않는 것: **CSP 정책**(사이트가 쓰는 출처를 알아야 한다 — `csp=` 로 사람이 준 값만 넣는다),
COOP/COEP/CORP·Permissions-Policy(기능을 끊을 수 있다), 쿠키 수명·Domain 정책.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

from . import audit as audit_mod
from . import rules as rules_mod
from .audit import Audit
from .cookies import SESSION_RE
from .csp import analyze_csp
from .http_hdrs import HeaderSet

ALLOWED_SUFFIXES = {".txt", ".headers", ".http", ".hdr", ".json", ".header"}
HSTS_FIXED = "max-age=31536000; includeSubDomains; preload"
REFERRER_FIXED = "strict-origin-when-cross-origin"

DISCLOSURE_HEADERS = ("server", "x-powered-by", "x-aspnet-version", "x-aspnetmvc-version",
                      "x-generator", "x-debug")
LEGACY_HEADERS = ("x-xss-protection", "expect-ct", "public-key-pins", "public-key-pins-report-only",
                  "feature-policy", "x-content-security-policy", "x-webkit-csp")

AUTO_RULES = {
    "parse-malformed-line", "parse-obs-fold", "parse-multiple-blocks",
    "csp-obsolete-x-header",
    "hsts-missing", "hsts-max-age-zero", "hsts-max-age-missing", "hsts-max-age-invalid",
    "hsts-max-age-short", "hsts-max-age-under-year", "hsts-include-subdomains-missing",
    "hsts-preload-missing", "hsts-duplicate", "hsts-unknown-directive",
    "cookie-missing-secure", "cookie-session-missing-httponly", "cookie-samesite-missing",
    "cookie-samesite-invalid", "cookie-samesite-none-without-secure", "cookie-domain-leading-dot",
    "cookie-prefix-secure-missing", "cookie-prefix-host-violation",
    "cookie-partitioned-without-secure",
    "frame-no-protection", "frame-xfo-invalid", "frame-xfo-allow-from",
    "frame-xfo-duplicate-conflict", "frame-xfo-conflict-csp", "frame-xfo-missing",
    "mime-nosniff-missing", "mime-nosniff-invalid",
    "referrer-missing", "referrer-unsafe-url", "referrer-no-referrer-when-downgrade",
    "referrer-origin-when-cross-origin", "referrer-invalid-token", "referrer-multiple-values",
    "cors-multiple-acao", "cors-wildcard-with-credentials", "cors-null-origin",
    "cors-invalid-origin",
    "disc-server-version", "disc-server-present", "disc-x-powered-by", "disc-aspnet-version",
    "disc-generator", "disc-x-debug",
    "legacy-xss-protection-on", "legacy-xss-protection-off", "legacy-expect-ct", "legacy-pkp",
    "legacy-feature-policy",
    "cache-cookie-without-private", "cache-public-with-cookie",
}


def is_auto(rule_id: str) -> bool:
    return rule_id in AUTO_RULES


@dataclass
class FixResult:
    out_path: str
    before: Audit
    after: Audit
    applied: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    csp_supplied: bool = False


def _fix_cookie_raw(raw: str, host: str | None) -> tuple[str, list[str]]:
    parts = [p.strip() for p in raw.split(";") if p.strip()]
    if not parts:
        return raw, []
    head = parts[0]
    name = head.split("=", 1)[0].strip() if "=" in head else head.strip()
    attrs = parts[1:]
    keys = [a.split("=", 1)[0].strip().lower() for a in attrs]
    changes: list[str] = []

    def has(key: str) -> bool:
        return key in keys

    def drop(key: str) -> None:
        nonlocal attrs, keys
        kept = [(a, k) for a, k in zip(attrs, keys) if k != key]
        attrs = [a for a, _ in kept]
        keys = [k for _, k in kept]

    def put_or_replace(key: str, text: str) -> None:
        nonlocal attrs, keys
        idx = keys.index(key) if key in keys else None
        if idx is None:
            attrs.append(text)
            keys.append(key)
        else:
            attrs[idx] = text

    if "secure" not in keys:
        attrs.append("Secure")
        keys.append("secure")
        changes.append("+Secure")
    if SESSION_RE.search(name) and "httponly" not in keys:
        attrs.append("HttpOnly")
        keys.append("httponly")
        changes.append("+HttpOnly")
    if "samesite" not in keys:
        attrs.append("SameSite=Lax")
        keys.append("samesite")
        changes.append("+SameSite=Lax")
    else:
        idx = keys.index("samesite")
        value = attrs[idx].split("=", 1)[1].strip().lower() if "=" in attrs[idx] else ""
        if value not in ("strict", "lax", "none"):
            attrs[idx] = "SameSite=Lax"
            changes.append("SameSite→Lax")
    if name.startswith("__Host-"):
        if "path" not in keys:
            attrs.append("Path=/")
            keys.append("path")
            changes.append("+Path=/")
        else:
            idx = keys.index("path")
            if attrs[idx].split("=", 1)[-1].strip() != "/":
                attrs[idx] = "Path=/"
                changes.append("Path→/")
        if "domain" in keys:
            drop("domain")
            changes.append("-Domain")
    if name.startswith("__Secure-") and "secure" not in keys:  # pragma: no cover — 위에서 붙임
        attrs.append("Secure")
        changes.append("+Secure")
    return "; ".join([head] + attrs), changes


def fix_headers(audit: Audit, out_path: str | Path, csp: str | None = None,
                overwrite: bool = False) -> FixResult:
    out = Path(out_path)
    if out.exists() and not overwrite:
        if audit.source_path and out.resolve() == Path(audit.source_path).resolve():
            raise ValueError(f"원본 덮어쓰기 거부: {out}")
        raise FileExistsError(f"이미 있는 파일: {out} — 새 경로를 주세요")
    if out.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("출력은 .txt · .headers · .http · .hdr · .json 으로 주세요")
    hs: HeaderSet = copy.deepcopy(audit.hs)
    ctx = audit.context
    applied: list[str] = []

    if csp is not None and csp.strip():
        hs.set_all("content-security-policy", [csp.strip()])
        applied.append("Content-Security-Policy 를 준 값으로 바꿈 (사람이 준 정책)")

    removed = hs.remove(*DISCLOSURE_HEADERS)
    if removed:
        applied.append(f"서버 정보 노출 헤더 {removed}개 제거 "
                       f"(웹서버에서도 꺼야 다시 붙지 않습니다)")
    removed = hs.remove(*LEGACY_HEADERS)
    if removed:
        applied.append(f"폐기된 헤더 {removed}개 제거")

    # ---- HSTS
    if ctx.scheme != "http":
        h = audit.hsts
        need_hsts = (not h.present or h.duplicate_headers or h.empty or not h.max_age_present
                     or h.max_age_invalid or h.max_age is None or h.max_age < 31536000
                     or not h.include_subdomains or not h.preload or h.unknown_directives)
        if need_hsts:
            current = hs.joined("strict-transport-security") if hs.has("strict-transport-security") else ""
            if current.strip() != HSTS_FIXED or hs.count("strict-transport-security") != 1:
                hs.set_all("strict-transport-security", [HSTS_FIXED])
                applied.append(f"Strict-Transport-Security: {HSTS_FIXED}")

    # ---- Referrer-Policy
    f = audit.facts
    weak = {None, "unsafe-url", "no-referrer-when-downgrade", "origin-when-cross-origin"}
    if (not f.referrer_values or f.referrer_effective in weak or f.referrer_invalid
            or f.referrer_multiple or len(f.referrer_values) > 1):
        if hs.joined("referrer-policy").strip().lower() != REFERRER_FIXED or hs.count("referrer-policy") != 1:
            hs.set_all("referrer-policy", [REFERRER_FIXED])
            applied.append(f"Referrer-Policy: {REFERRER_FIXED}")

    # ---- X-Content-Type-Options
    if f.xcto_state != "nosniff" or hs.count("x-content-type-options") != 1:
        hs.set_all("x-content-type-options", ["nosniff"])
        applied.append("X-Content-Type-Options: nosniff")

    # ---- CSP 를 다시 읽어 frame-ancestors 와 XFO 를 맞춘다
    csp_after = analyze_csp(hs.get_all("content-security-policy"),
                            hs.get_all("content-security-policy-report-only"))
    desired_xfo: str | None = "SAMEORIGIN"
    if csp_after.present and csp_after.frame_ancestors_present:
        if csp_after.frame_ancestors_none():
            desired_xfo = "DENY"
        elif csp_after.frame_ancestors_self_only():
            desired_xfo = "SAMEORIGIN"
        else:
            desired_xfo = None
    if desired_xfo is not None:
        current_xfo = hs.get_all("x-frame-options")
        if len(current_xfo) != 1 or current_xfo[0].strip().upper() != desired_xfo:
            # 같은 뜻이면 유지
            if not (len(current_xfo) == 1 and current_xfo[0].strip().lower() in
                    (desired_xfo.lower(),)):
                hs.set_all("x-frame-options", [desired_xfo])
                applied.append(f"X-Frame-Options: {desired_xfo}")
    else:
        invalid_xfo = any(k in ("invalid", "allow-from") for k in f.xfo_kinds)
        if invalid_xfo or len(hs.get_all("x-frame-options")) > 1:
            hs.remove("x-frame-options")
            applied.append("X-Frame-Options: 읽을 수 없는 값 제거 (CSP frame-ancestors 가 기준)")

    # ---- 쿠키
    cookies = hs.get_all("set-cookie")
    if cookies:
        new_cookies: list[str] = []
        changed = 0
        details: list[str] = []
        for raw in cookies:
            fixed, changes = _fix_cookie_raw(raw, ctx.host)
            name = raw.split("=", 1)[0].split(";", 1)[0].strip()
            if changes:
                changed += 1
                details.append(f"{name or '(이름 없음)'}: {', '.join(changes)}")
            new_cookies.append(fixed)
        if changed:
            hs.set_all("set-cookie", new_cookies)
            applied.append(f"쿠키 {changed}개 보정 — " + " · ".join(details))

    # ---- CORS — null·읽을 수 없는 값·중복을 걷어내고 유효한 첫 값만 남긴다
    from .policy_headers import ORIGIN_RE
    acao = hs.get_all("access-control-allow-origin")
    if acao:
        kept: list[str] = []
        removed_null = removed_invalid = removed_dup = 0
        for value in acao:
            low = value.strip().lower()
            if low == "null":
                removed_null += 1
                continue
            if not (low == "*" or ORIGIN_RE.match(value.strip())):
                removed_invalid += 1
                continue
            if value.strip() in kept:
                removed_dup += 1
                continue
            kept.append(value.strip())
        if removed_null or removed_invalid or removed_dup:
            if kept:
                hs.set_all("access-control-allow-origin", kept)
            else:
                hs.remove("access-control-allow-origin")
            if removed_null:
                applied.append("Access-Control-Allow-Origin: null 제거 (누구나 만들 수 있는 출처)")
            if removed_invalid:
                applied.append("출처 꼴이 아닌 Access-Control-Allow-Origin 값 제거")
            if removed_dup:
                applied.append(f"Access-Control-Allow-Origin 중복 {removed_dup}개 → 하나만")
    acao = hs.get_all("access-control-allow-origin")
    acac = hs.get_all("access-control-allow-credentials")
    if any(v.strip() == "*" for v in acao) and any(v.strip().lower() == "true" for v in acac):
        hs.remove("access-control-allow-credentials")
        applied.append("Access-Control-Allow-Credentials 제거 (ACAO * 와 함께면 브라우저가 거부)")

    # ---- 캐시
    if hs.get_all("set-cookie"):
        cc = []
        for value in hs.get_all("cache-control"):
            cc += [x.strip().lower() for x in value.split(",") if x.strip()]
        if "private" not in cc and "no-store" not in cc or "public" in cc:
            hs.set_all("cache-control", ["private, no-store"])
            applied.append("Cache-Control: private, no-store (Set-Cookie 가 있는 응답)")

    out.parent.mkdir(parents=True, exist_ok=True)
    text = hs.to_text()
    out.write_text(text, encoding="utf-8")
    after = audit_mod.audit_text(text, name=out.name, host=ctx.host, scheme=ctx.scheme,
                                 origin=ctx.origin, now=ctx.now)
    after.source_path = str(out)
    manual = sorted({f.id for f in after.findings if not is_auto(f.id)})
    return FixResult(out_path=str(out), before=audit, after=after, applied=applied,
                     manual=manual, csp_supplied=bool(csp and csp.strip()))


@dataclass
class Comparison:
    before: Audit
    after: Audit
    before_codes: list[str]
    after_codes: list[str]
    resolved: list[str]
    remaining: list[str]
    added: list[str]
    headers_added: list[str]
    headers_removed: list[str]
    headers_changed: list[str]


def compare_audits(before: Audit, after: Audit) -> Comparison:
    b = sorted({f.id for f in before.findings})
    a = sorted({f.id for f in after.findings})
    names_b = {h.name for h in before.hs.headers}
    names_a = {h.name for h in after.hs.headers}
    changed: list[str] = []
    for name in sorted(names_a & names_b):
        if before.hs.get_all(name) != after.hs.get_all(name):
            changed.append(name)
    return Comparison(before=before, after=after, before_codes=b, after_codes=a,
                      resolved=[c for c in b if c not in a],
                      remaining=[c for c in b if c in a],
                      added=[c for c in a if c not in b],
                      headers_added=sorted(names_a - names_b),
                      headers_removed=sorted(names_b - names_a),
                      headers_changed=changed)


def severity_of(rule_id: str) -> str:
    rule = rules_mod.BY_ID.get(rule_id)
    return rule.severity if rule else "info"
