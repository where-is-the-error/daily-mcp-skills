"""감사 — 응답 헤더 한 벌을 읽어, 브라우저가 실제로 적용할 정책을 계산하고 규칙으로 판정한다."""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import rules as rules_mod
from .cookies import (MAX_AGE_LIMIT, MAX_COOKIE_BYTES, SAMESITE_VALID, Cookie, domain_covers,
                      is_public_suffix, parse_cookies, valid_cookie_name)
from .csp import CSPAnalysis, analyze_csp
from .hsts import HstsInfo, parse_hsts
from .http_hdrs import HeaderSet, parse_headers_text
from .policy_headers import Facts, SENSITIVE_FEATURES, XFO_VALID, analyze_facts

DAY = 86400.0
USER_AGENT = "headers-guard/0.1 (+https://github.com/where-is-the-error/daily-mcp-skills)"


@dataclass
class Context:
    host: str | None = None
    scheme: str | None = None
    origin: str | None = None
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def label(self) -> str:
        parts = []
        if self.host:
            parts.append(f"호스트 {self.host}")
        if self.scheme:
            parts.append(f"스킴 {self.scheme}")
        if self.origin:
            parts.append(f"요청 Origin {self.origin}")
        return " · ".join(parts) if parts else "맥락 없음"


def parse_when(value: str | datetime | None) -> datetime:
    if value is None or value == "":
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = value.strip()
    if len(text) == 10:
        text += "T00:00:00+00:00"
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"시각을 읽지 못했습니다: {value!r} (예: 2026-12-22T09:00:00Z)") from exc
    return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def normalize_context(host: str | None = "", scheme: str | None = "",
                      origin: str | None = "") -> tuple[str | None, str | None, str | None]:
    host_text = (host or "").strip().lower()
    scheme_text = (scheme or "").strip().lower()
    if host_text:
        if "://" in host_text:
            parsed = urlsplit(host_text)
            host_text = (parsed.hostname or "").lower()
            if not scheme_text and parsed.scheme in ("http", "https"):
                scheme_text = parsed.scheme
        else:
            parsed = urlsplit("//" + host_text)
            host_text = (parsed.hostname or host_text).lower()
            if ":" in host_text and not host_text.startswith("["):
                host_text = host_text.split(":", 1)[0]
    if scheme_text and scheme_text not in ("http", "https"):
        raise ValueError(f"scheme 은 http 또는 https 여야 합니다: {scheme!r}")
    origin_text = (origin or "").strip().rstrip("/").lower() or None
    if origin_text and origin_text != "null" and not re.match(r"^https?://", origin_text):
        raise ValueError(f"origin 은 http(s)://… 꼴이어야 합니다: {origin!r}")
    return host_text or None, scheme_text or None, origin_text


class AuditError(ValueError):
    pass


@dataclass
class Finding:
    rule_id: str
    rule: rules_mod.Rule
    message: str

    @property
    def id(self) -> str:
        return self.rule_id

    @property
    def group(self) -> str:
        return self.rule.group

    @property
    def severity(self) -> str:
        return self.rule.severity

    @property
    def title(self) -> str:
        return self.rule.title

    @property
    def evidence(self) -> str:
        return self.message


@dataclass
class Audit:
    name: str
    raw: str
    hs: HeaderSet
    context: Context
    csp: CSPAnalysis
    hsts: HstsInfo
    cookies: list[Cookie]
    facts: Facts
    findings: list[Finding] = field(default_factory=list)
    source_path: str | None = None
    source_url: str | None = None
    http_status: int | None = None
    redirects: int = 0
    _seen: set[tuple[str, str]] = field(default_factory=set, repr=False)

    @property
    def score(self) -> int:
        total = 100
        for f in self.findings:
            total += rules_mod.WEIGHTS[f.severity]
        return max(0, total)

    def counts(self) -> dict[str, int]:
        out = {rules_mod.BLOCK: 0, rules_mod.WARN: 0, rules_mod.INFO: 0}
        for f in self.findings:
            out[f.severity] += 1
        return out

    @property
    def verdict(self) -> str:
        c = self.counts()
        if c[rules_mod.BLOCK]:
            return "hold"
        if c[rules_mod.WARN]:
            return "warn"
        return "pass"

    def by_group(self, group: str) -> list[Finding]:
        return [f for f in self.findings if f.group == group]

    def codes(self) -> list[str]:
        return [f.id for f in self.findings]

    def sorted_findings(self) -> list[Finding]:
        order = {"block": 0, "warn": 1, "info": 2}
        group_index = {g: i for i, g in enumerate(rules_mod.GROUPS)}
        return sorted(self.findings, key=lambda f: (order[f.severity], group_index[f.group]))

    def add(self, rule_id: str, message: str) -> None:
        rule = rules_mod.BY_ID.get(rule_id)
        if rule is None:
            raise KeyError(f"규칙 카탈로그에 없는 id: {rule_id}")
        key = (rule_id, message)
        if key in self._seen:
            return
        self._seen.add(key)
        self.findings.append(Finding(rule_id=rule_id, rule=rule, message=message))


def audit_text(text: str, name: str = "headers", host: str | None = None, scheme: str | None = None,
               origin: str | None = None, now: str | datetime | None = None) -> Audit:
    host_n, scheme_n, origin_n = normalize_context(host, scheme, origin)
    hs = parse_headers_text(text, name=name)
    csp = analyze_csp(
        hs.get_all("content-security-policy"),
        hs.get_all("content-security-policy-report-only"),
        hs.get_all("x-content-security-policy") + hs.get_all("x-webkit-csp"),
    )
    hsts = parse_hsts(hs.get_all("strict-transport-security"))
    cookies = parse_cookies(hs.get_all("set-cookie"))
    facts = analyze_facts(hs)
    audit = Audit(name=name, raw=text, hs=hs,
                  context=Context(host=host_n, scheme=scheme_n, origin=origin_n, now=parse_when(now)),
                  csp=csp, hsts=hsts, cookies=cookies, facts=facts)
    evaluate(audit)
    return audit


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")  # pragma: no cover


def audit_file(path: str | Path, name: str | None = None, host: str | None = None,
               scheme: str | None = None, origin: str | None = None,
               now: str | datetime | None = None) -> Audit:
    file = Path(path)
    if not file.exists():
        raise FileNotFoundError(str(file))
    if file.is_dir():
        raise AuditError(f"{file} 는 폴더입니다 — 파일을 주세요")
    text = _decode(file.read_bytes())
    audit = audit_text(text, name=name or file.name, host=host, scheme=scheme, origin=origin, now=now)
    audit.source_path = str(file)
    return audit


def _host_is_private(host: str) -> bool:
    if host in ("localhost", "localhost.localdomain"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True  # 이름을 못 풀면 안쪽일 수 있으니 막는다
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved
                or addr.is_multicast or addr.is_unspecified):
            return True
    return False


def fetch_headers(url: str, *, allow_private: bool = False, timeout: float = 12.0,
                  origin: str | None = None, now: str | datetime | None = None,
                  transport: httpx.BaseTransport | None = None) -> Audit:
    """URL 을 GET 으로 한 번 받아 **최종 응답**의 헤더를 잰다(본문은 읽지 않는다)."""
    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise AuditError("http 또는 https URL 만 받습니다")
    if not parsed.hostname:
        raise AuditError("호스트가 없는 URL 입니다")
    if transport is None and not allow_private and _host_is_private(parsed.hostname):
        raise AuditError(f"{parsed.hostname} 는 사설·로컬 주소입니다 — 공개 호스트만 조회합니다")
    headers: list[tuple[str, str]] = []
    status = 0
    final_url = url
    redirects = 0
    client_kwargs = {"follow_redirects": True, "timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport
    with httpx.Client(**client_kwargs) as client:
        with client.stream("GET", url.strip(), headers={"User-Agent": USER_AGENT}) as response:
            status = response.status_code
            final_url = str(response.url)
            redirects = len(response.history)
            headers = list(response.headers.multi_items())
    lines = [f"HTTP/1.1 {status} ({'redirect' if redirects else 'direct'})"]
    lines += [f"{k}: {v}" for k, v in headers]
    final = urlsplit(final_url)
    audit = audit_text("\n".join(lines) + "\n", name=final_url, host=final.hostname,
                       scheme=final.scheme, origin=origin, now=now)
    audit.source_url = final_url
    audit.http_status = status
    audit.redirects = redirects
    return audit


# ------------------------------------------------------------------ 규칙 판정
def evaluate(a: Audit) -> None:
    hs, csp, hsts, facts, ctx = a.hs, a.csp, a.hsts, a.facts, a.context

    # ---- 헤더 형식
    if not hs.headers:
        a.add("parse-no-headers", f"헤더 0개 (형식 {hs.source_format})")
        return
    if hs.notes.get("malformed"):
        a.add("parse-malformed-line", f"헤더 꼴이 아닌 줄 {hs.notes['malformed']}개")
    if hs.notes.get("obs_fold"):
        a.add("parse-obs-fold", f"이어진 줄 {hs.notes['obs_fold']}개")
    if hs.blocks > 1:
        a.add("parse-multiple-blocks", f"HTTP 블록 {hs.blocks}개 — 마지막 블록을 쟀다")

    # ---- CSP
    if csp.obsolete_headers:
        a.add("csp-obsolete-x-header", ", ".join(sorted(set(v[:60] for v in csp.obsolete_headers))))
    if not csp.present:
        if csp.report_only_present:
            a.add("csp-report-only-only",
                  f"Report-Only 정책 {len(csp.report_only)}개 · 집행 정책 0개")
        else:
            a.add("csp-missing", "Content-Security-Policy 헤더 없음")
    else:
        if csp.script_unrestricted:
            a.add("csp-script-unrestricted",
                  f"정책 {csp.policy_count}개 어디에도 script-src/default-src 없음")
        if csp.combined_permits_unsafe_inline():
            a.add("csp-unsafe-inline-script",
                  f"스크립트 지시어가 'unsafe-inline' 을 유효하게 허용 (정책 {csp.policy_count}개)")
        elif csp.any_unsafe_inline_raw():
            why = "nonce·해시가 있어 무시됨" if csp.any_unsafe_inline_ignored() else "다른 정책이 막고 있음"
            a.add("csp-unsafe-inline-ignored", f"script 지시어에 'unsafe-inline' 토큰 — {why}")
        if csp.combined_permits_unsafe_eval():
            a.add("csp-unsafe-eval", "스크립트 지시어가 'unsafe-eval' 을 허용")
        if csp.combined_allows_wildcard_hosts():
            a.add("csp-wildcard-script", "스크립트 지시어에 * 또는 http/https 스킴 전체 허용")
        if csp.combined_allows_scheme("data"):
            a.add("csp-data-script", "스크립트 지시어에 data: 허용")
        subs = csp.script_wildcard_subdomains()
        if subs:
            a.add("csp-wildcard-subdomain-script", ", ".join(subs))
        if csp.script_has_insecure_host():
            a.add("csp-http-script", "스크립트 지시어에 http:// 출처")
        if csp.strict_dynamic_without_nonce():
            a.add("csp-strict-dynamic-without-nonce", "'strict-dynamic' 에 nonce·해시 없음")
        if csp.combined_permits_unsafe_inline_style():
            a.add("csp-unsafe-inline-style", "스타일 지시어가 'unsafe-inline' 을 유효하게 허용")
        if not csp.object_blocked():
            message = "object-src 없음 (default-src 로도 안 막힘)" if not csp.object_defined() \
                else "object-src 가 'none' 하나로 막혀 있지 않음"
            a.add("csp-object-src-missing", message)
        if not csp.base_uri_defined():
            a.add("csp-base-uri-missing", "base-uri 지시어 없음")
        elif csp.base_uri_wildcard():
            a.add("csp-base-uri-wildcard", "base-uri 에 * 또는 스킴 전체 허용")
        if not csp.form_action_defined():
            a.add("csp-form-action-missing", "form-action 지시어 없음")
        elif csp.form_action_wildcard():
            a.add("csp-form-action-wildcard", "form-action 에 * 또는 스킴 전체 허용")
        if not csp.upgrade_insecure:
            a.add("csp-upgrade-insecure-missing", "upgrade-insecure-requests 없음")
        if not csp.has_report:
            a.add("csp-report-missing", "report-uri·report-to 없음")
        for name in csp.none_with_others():
            a.add("csp-none-with-others", f"{name} 에 'none' 과 다른 출처가 함께 있음")
        for name in csp.duplicate_directives():
            a.add("csp-duplicate-directive", f"{name} 가 두 번 — 첫 것만 쓰임")
        for name in csp.unknown_directives():
            a.add("csp-unknown-directive", name)
        for name, _severity in csp.deprecated_directives():
            a.add("csp-deprecated-directive", name)
        for token in csp.unquoted_keywords():
            a.add("csp-unquoted-keyword", token)
        for token in csp.unknown_keywords():
            a.add("csp-unknown-keyword", token)
        for issue in csp.malformed():
            a.add("csp-malformed-policy", issue)
        if csp.empty_part_policies():
            a.add("csp-empty-part", f"빈 지시어 구간 {csp.empty_part_policies()}개")

    # ---- HSTS
    if not hsts.present:
        a.add("hsts-missing", "Strict-Transport-Security 헤더 없음")
    else:
        if hsts.duplicate_headers:
            a.add("hsts-duplicate", f"Strict-Transport-Security 헤더 {len(hsts.values)}개 — 브라우저는 무시")
        if hsts.empty:
            a.add("hsts-max-age-missing", "빈 값")
        else:
            if not hsts.max_age_present:
                a.add("hsts-max-age-missing", "max-age 지시어 없음")
            elif hsts.max_age_invalid:
                a.add("hsts-max-age-invalid", f"{hsts.values[0]!r} 의 max-age")
            elif hsts.max_age == 0:
                a.add("hsts-max-age-zero", "max-age=0")
            elif hsts.max_age < 15552000:
                a.add("hsts-max-age-short", f"max-age={hsts.max_age} ({hsts.max_age / DAY:.0f}일)")
            elif hsts.max_age < 31536000:
                a.add("hsts-max-age-under-year", f"max-age={hsts.max_age} ({hsts.max_age / DAY:.0f}일)")
            if not hsts.include_subdomains:
                a.add("hsts-include-subdomains-missing", "includeSubDomains 없음")
            if not hsts.preload:
                a.add("hsts-preload-missing", "preload 없음")
            for token in hsts.unknown_directives:
                a.add("hsts-unknown-directive", token)
        if ctx.scheme == "http":
            a.add("hsts-over-http", "HTTP 응답의 HSTS")

    # ---- 쿠키
    name_counts: dict[str, int] = {}
    for c in a.cookies:
        label = c.name or "(이름 없음)"
        if not c.valid_pair:
            a.add("cookie-invalid-pair", f"{label!r} — '이름=값' 이 아님")
        if not valid_cookie_name(c.name):
            a.add("cookie-invalid-name", f"{label!r}")
        if not c.secure:
            a.add("cookie-missing-secure", label)
        if not c.httponly:
            if c.session_like:
                a.add("cookie-session-missing-httponly", label)
            else:
                a.add("cookie-missing-httponly", label)
        if c.samesite_raw is None:
            a.add("cookie-samesite-missing", label)
        elif c.samesite not in SAMESITE_VALID:
            a.add("cookie-samesite-invalid", f"{label}: SameSite={c.samesite_raw}")
        elif c.samesite == "none":
            if not c.secure:
                a.add("cookie-samesite-none-without-secure", label)
            a.add("cookie-samesite-none", label)
        if c.name.startswith("__Secure-") and not c.secure:
            a.add("cookie-prefix-secure-missing", label)
        if c.name.startswith("__Host-"):
            problems = []
            if not c.secure:
                problems.append("Secure 없음")
            if c.path != "/":
                problems.append(f"Path={c.path!r} (Path=/ 필요)")
            if c.domain:
                problems.append(f"Domain={c.domain} (Domain 금지)")
            if problems:
                a.add("cookie-prefix-host-violation", f"{label}: " + ", ".join(problems))
        if c.domain:
            if c.domain.startswith("."):
                a.add("cookie-domain-leading-dot", f"{label}: Domain={c.domain}")
            dom = c.domain_stripped
            if dom and is_public_suffix(dom):
                a.add("cookie-domain-public-suffix", f"{label}: Domain={c.domain}")
            elif dom and ctx.host and not domain_covers(ctx.host, dom):
                a.add("cookie-domain-mismatch", f"{label}: Domain={c.domain} · 호스트 {ctx.host}")
        lifetime = c.lifetime_seconds(ctx.now)
        if lifetime is not None and lifetime > MAX_AGE_LIMIT:
            a.add("cookie-lifetime-over-400d", f"{label}: {lifetime / DAY:.0f}일")
        if c.expired(ctx.now):
            a.add("cookie-expired", f"{label}: 지난 시각")
        if c.size > MAX_COOKIE_BYTES:
            a.add("cookie-too-large", f"{label}: {c.size}B")
        if c.partitioned and not c.secure:
            a.add("cookie-partitioned-without-secure", label)
        if c.name:
            name_counts[c.name] = name_counts.get(c.name, 0) + 1
    for name, count in name_counts.items():
        if count > 1:
            a.add("cookie-duplicate-name", f"{name} × {count}")

    # ---- 프레임
    xfo_valid = [k for k in facts.xfo_kinds if k in XFO_VALID]
    fa_present = csp.present and csp.frame_ancestors_present
    if not fa_present and not xfo_valid:
        a.add("frame-no-protection", "frame-ancestors 도 유효한 X-Frame-Options 도 없음")
    if fa_present:
        if csp.frame_ancestors_all_allow_all():
            a.add("frame-ancestors-star", "frame-ancestors 가 *·스킴으로 모두 허용")
        if csp.frame_ancestors_has_http():
            a.add("frame-ancestors-http", "frame-ancestors 에 http: 출처")
        for issue in csp.frame_ancestors_invalid():
            a.add("frame-ancestors-invalid", issue)
        if not facts.xfo_values:
            a.add("frame-xfo-missing", "frame-ancestors 는 있고 X-Frame-Options 는 없음")
    if facts.xfo_values:
        if facts.xfo_conflict:
            a.add("frame-xfo-duplicate-conflict", " · ".join(facts.xfo_values))
        if "invalid" in facts.xfo_kinds:
            a.add("frame-xfo-invalid", ", ".join(facts.xfo_invalid))
        if "allow-from" in facts.xfo_kinds:
            a.add("frame-xfo-allow-from", ", ".join(facts.xfo_allow_from) or "(비어 있음)")
        if xfo_valid and fa_present:
            kind = xfo_valid[0]
            conflict = (kind == "deny" and csp.frame_ancestors_self_only()) or (
                kind == "sameorigin" and csp.frame_ancestors_none())
            if conflict:
                a.add("frame-xfo-conflict-csp",
                      f"X-Frame-Options: {kind} vs CSP frame-ancestors")

    # ---- MIME
    if facts.xcto_state == "missing":
        a.add("mime-nosniff-missing", "X-Content-Type-Options 없음")
    elif facts.xcto_state == "invalid":
        a.add("mime-nosniff-invalid", ", ".join(facts.xcto_values))
    if not facts.content_type:
        a.add("mime-content-type-missing", "Content-Type 없음")
    elif facts.content_type_media == "text/html" and not facts.content_type_charset:
        a.add("mime-charset-missing", facts.content_type)

    # ---- Referrer-Policy
    if not facts.referrer_values:
        a.add("referrer-missing", "Referrer-Policy 없음")
    else:
        eff = facts.referrer_effective
        if eff == "unsafe-url":
            a.add("referrer-unsafe-url", "Referrer-Policy: unsafe-url")
        elif eff == "no-referrer-when-downgrade":
            a.add("referrer-no-referrer-when-downgrade", "Referrer-Policy: no-referrer-when-downgrade")
        elif eff == "origin-when-cross-origin":
            a.add("referrer-origin-when-cross-origin", "Referrer-Policy: origin-when-cross-origin")
        if facts.referrer_invalid:
            a.add("referrer-invalid-token", ", ".join(facts.referrer_invalid))
        elif not facts.referrer_tokens:
            a.add("referrer-invalid-token", "(빈 값)")
        if facts.referrer_multiple:
            a.add("referrer-multiple-values", " · ".join(facts.referrer_tokens))

    # ---- Permissions-Policy
    if not facts.permissions_values:
        a.add("permission-missing", "Permissions-Policy 없음")
    else:
        if facts.permission_wildcard:
            listed = ", ".join(facts.permission_wildcard)
            sensitive = [f for f in facts.permission_wildcard if f in SENSITIVE_FEATURES]
            if sensitive:
                a.add("permission-wildcard", "민감 기능 전체 허용: " + ", ".join(sensitive))
            elif listed:
                a.add("permission-wildcard", "전체 허용(*): " + listed)
        for item in facts.permission_malformed:
            a.add("permission-malformed", item)
        if facts.permission_empty:
            a.add("permission-malformed", "(빈 헤더)")
        for feature in facts.permission_deprecated:
            a.add("permission-deprecated-feature", feature)
        for feature in facts.permission_duplicates:
            a.add("permission-duplicate-feature", feature)

    # ---- 교차출처 격리
    if facts.coop_state == "missing":
        a.add("coop-missing", "Cross-Origin-Opener-Policy 없음")
    elif facts.coop_state == "invalid":
        a.add("coop-invalid", ", ".join(facts.coop_invalid) or " · ".join(facts.coop_values))
    elif facts.coop_state == "unsafe-none":
        a.add("coop-unsafe-none", "Cross-Origin-Opener-Policy: unsafe-none")
    if facts.coep_state == "missing":
        a.add("coep-missing", "Cross-Origin-Embedder-Policy 없음")
    elif facts.coep_state == "invalid":
        a.add("coep-invalid", ", ".join(facts.coep_invalid) or " · ".join(facts.coep_values))
    if facts.corp_state == "missing":
        a.add("corp-missing", "Cross-Origin-Resource-Policy 없음")
    elif facts.corp_state == "invalid":
        a.add("corp-invalid", ", ".join(facts.corp_invalid) or " · ".join(facts.corp_values))
    coop_strict = any(v.lower() == "same-origin" for v in facts.coop_values)
    coep_iso = any(v.lower() in ("require-corp", "credentialless") for v in facts.coep_values)
    if coop_strict != coep_iso:
        a.add("isolation-incomplete",
              f"COOP same-origin {'있음' if coop_strict else '없음'} · "
              f"COEP require-corp/credentialless {'있음' if coep_iso else '없음'}")

    # ---- CORS
    acao = [v.strip() for v in facts.acao_values]
    if facts.cors_multiple:
        a.add("cors-multiple-acao", " · ".join(acao))
    if facts.cors_invalid_origin:
        a.add("cors-invalid-origin", ", ".join(facts.cors_invalid_origin))
    has_star = any(v == "*" for v in acao)
    has_null = any(v.lower() == "null" for v in acao)
    if has_star:
        a.add("cors-wildcard-origin", "Access-Control-Allow-Origin: *")
        if facts.acac_true:
            a.add("cors-wildcard-with-credentials", "ACAO * + Access-Control-Allow-Credentials: true")
    if has_null:
        a.add("cors-null-origin", "Access-Control-Allow-Origin: null")
    if ctx.origin:
        if any(v.lower() == ctx.origin for v in acao):
            if "origin" not in facts.vary_tokens:
                a.add("cors-missing-vary-origin", f"ACAO == 요청 Origin · Vary: Origin 없음")
            a.add("cors-reflected-origin", f"ACAO 가 요청 Origin {ctx.origin} 과 같음")
    if facts.acac_true:
        if any(v.strip() == "*" for v in facts.acam_values):
            a.add("cors-wildcard-methods-credentials", "Access-Control-Allow-Methods: *")
        if any(v.strip() == "*" for v in facts.acah_values):
            a.add("cors-wildcard-headers-credentials", "Access-Control-Allow-Headers: *")

    # ---- 서버 정보 노출
    if facts.server_values:
        if facts.server_versioned:
            a.add("disc-server-version", ", ".join(facts.server_versioned))
        else:
            a.add("disc-server-present", ", ".join(facts.server_values))
    if facts.x_powered_by:
        a.add("disc-x-powered-by", ", ".join(facts.x_powered_by))
    if facts.aspnet_versions:
        a.add("disc-aspnet-version", ", ".join(facts.aspnet_versions))
    if facts.x_generator:
        a.add("disc-generator", ", ".join(facts.x_generator))
    if facts.x_debug:
        a.add("disc-x-debug", ", ".join(facts.x_debug))

    # ---- 폐기된 헤더
    for value in facts.xss_protection_values:
        low = value.strip().lower()
        if low == "0" or low.startswith("0;"):
            a.add("legacy-xss-protection-off", value)
        else:
            a.add("legacy-xss-protection-on", value)
    if facts.expect_ct:
        a.add("legacy-expect-ct", ", ".join(facts.expect_ct))
    if facts.pkp:
        a.add("legacy-pkp", ", ".join(facts.pkp))
    if facts.feature_policy:
        a.add("legacy-feature-policy", ", ".join(facts.feature_policy))

    # ---- 캐시
    if a.cookies:
        cc = facts.cache_directives
        if "private" not in cc and "no-store" not in cc:
            shown = ", ".join(facts.cache_control_values) or "(없음)"
            a.add("cache-cookie-without-private", f"Cache-Control: {shown}")
        if "public" in cc:
            a.add("cache-public-with-cookie", "Cache-Control: public + Set-Cookie")
