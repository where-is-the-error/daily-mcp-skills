"""Content-Security-Policy 를 읽는다 — 정책·지시어·토큰, 그리고 **브라우저가 실제로 적용할 유효 지시어**.

- 헤더가 여러 번·정책이 여러 개(쉼표 구분)면 브라우저는 **모든 정책을 만족**해야 허용한다.
- 지시어가 없으면 폴백 체인을 따라간다: `script-src-elem → script-src → default-src`.
  `frame-ancestors`·`base-uri`·`form-action` 은 **폴백하지 않는다**(없으면 제한 없음).
- 같은 정책 안에 같은 지시어가 두 번 나오면 **처음 것만** 쓰인다.
- nonce·해시가 있으면 같은 지시어의 `'unsafe-inline'` 은 무시되고, `'strict-dynamic'` 이 있으면
  호스트·스킴 목록도 무시된다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 지시어 → 폴백 체인 (CSP Level 3)
FALLBACK: dict[str, list[str]] = {
    "script-src-elem": ["script-src", "default-src"],
    "script-src-attr": ["script-src", "default-src"],
    "style-src-elem": ["style-src", "default-src"],
    "style-src-attr": ["style-src", "default-src"],
    "worker-src": ["child-src", "script-src", "default-src"],
    "frame-src": ["child-src", "default-src"],
    "child-src": ["default-src"],
    "connect-src": ["default-src"],
    "img-src": ["default-src"],
    "font-src": ["default-src"],
    "media-src": ["default-src"],
    "object-src": ["default-src"],
    "manifest-src": ["default-src"],
    "prefetch-src": ["default-src"],
    "script-src": ["default-src"],
    "style-src": ["default-src"],
}

STANDARD_DIRECTIVES = {
    "default-src", "script-src", "script-src-elem", "script-src-attr", "style-src",
    "style-src-elem", "style-src-attr", "img-src", "font-src", "connect-src", "media-src",
    "object-src", "frame-src", "child-src", "worker-src", "manifest-src", "prefetch-src",
    "base-uri", "form-action", "frame-ancestors", "sandbox", "report-uri", "report-to",
    "upgrade-insecure-requests", "block-all-mixed-content", "require-trusted-types-for",
    "trusted-types", "navigate-to", "plugin-types", "referrer", "webrtc",
}

DEPRECATED_DIRECTIVES = {
    "block-all-mixed-content": "info",  # 폐기 — 최신 브라우저는 무시
    "referrer": "warn",
    "plugin-types": "warn",
    "navigate-to": "info",
}

KEYWORDS = {
    "self", "unsafe-inline", "unsafe-eval", "strict-dynamic", "unsafe-hashes",
    "report-sample", "wasm-unsafe-eval", "inline-speculation-rules",
    "trusted-types-eval", "allow-duplicates",
}
UNQUOTED_KEYWORDS = {"self", "none", "unsafe-inline", "unsafe-eval", "strict-dynamic"}
SCHEMES = {"http", "https", "data", "blob", "filesystem", "mediastream", "ws", "wss"}
HOST_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?(?:\*\.)?[a-z0-9*_.-]+(?::\d+|\*)?(?:/.*)?$", re.IGNORECASE)
NAME_RE = re.compile(r"^[a-z0-9-]+$")


@dataclass
class SourceToken:
    raw: str
    kind: str  # none | keyword | nonce | hash | wildcard | scheme | host | unquoted_keyword | unknown_keyword | other
    value: str

    def __str__(self) -> str:
        return self.raw


@dataclass
class Policy:
    raw: str
    directives: dict[str, list[SourceToken]] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    unknown_directives: list[str] = field(default_factory=list)
    deprecated_directives: list[str] = field(default_factory=list)
    empty_parts: int = 0
    bad_names: list[str] = field(default_factory=list)

    def tokens(self, directive: str) -> list[SourceToken]:
        return self.directives.get(directive, [])

    def has(self, directive: str) -> bool:
        return directive in self.directives


def split_policies(header_values: list[str]) -> list[str]:
    """헤더 값 하나에 쉼표로 정책이 여럿일 수 있다 — 작은따옴표 밖의 쉼표에서 나눈다."""
    policies: list[str] = []
    for value in header_values:
        buf: list[str] = []
        in_quote = False
        for ch in value:
            if ch == "'":
                in_quote = not in_quote
                buf.append(ch)
            elif ch == "," and not in_quote:
                piece = "".join(buf).strip()
                if piece:
                    policies.append(piece)
                buf = []
            else:
                buf.append(ch)
        piece = "".join(buf).strip()
        if piece:
            policies.append(piece)
    return policies


def classify_token(raw: str) -> SourceToken:
    token = raw.strip()
    low = token.lower()
    if token == "*":
        return SourceToken(token, "wildcard", "*")
    if token.startswith("'") and token.endswith("'") and len(token) >= 3:
        inner = low[1:-1]
        if inner == "none":
            return SourceToken(token, "none", inner)
        if inner.startswith("nonce-"):
            return SourceToken(token, "nonce", inner[6:])
        if inner.startswith(("sha256-", "sha384-", "sha512-")):
            return SourceToken(token, "hash", inner)
        if inner in KEYWORDS:
            return SourceToken(token, "keyword", inner)
        return SourceToken(token, "unknown_keyword", inner)
    if low in UNQUOTED_KEYWORDS:
        return SourceToken(token, "unquoted_keyword", low)
    if low.endswith(":") and low[:-1] in SCHEMES:
        return SourceToken(token, "scheme", low[:-1])
    if "://" in low:
        scheme = low.split("://", 1)[0]
        if scheme in SCHEMES:
            return SourceToken(token, "host", low)
        return SourceToken(token, "other", low)
    if HOST_RE.match(token):
        return SourceToken(token, "host", low)
    return SourceToken(token, "other", low)


def parse_policy(text: str) -> Policy:
    policy = Policy(raw=text.strip())
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if not chunk:
            policy.empty_parts += 1
            continue
        parts = chunk.split(None, 1)
        name = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""
        if not NAME_RE.match(name):
            policy.bad_names.append(parts[0])
            continue
        if name in policy.directives:
            policy.duplicates.append(name)  # 첫 지시어가 이긴다 — 뒤엣것은 버린다
            continue
        tokens = [classify_token(tok) for tok in rest.split()] if rest else []
        policy.directives[name] = tokens
        policy.order.append(name)
        if name not in STANDARD_DIRECTIVES:
            policy.unknown_directives.append(name)
        if name in DEPRECATED_DIRECTIVES:
            policy.deprecated_directives.append(name)
    return policy


def effective(policy: Policy, directive: str) -> tuple[str | None, list[SourceToken]]:
    """이 정책에서 `directive` 에 실제로 적용되는 지시어와 토큰 (폴백 포함)."""
    name = directive.lower()
    if name in policy.directives:
        return name, policy.directives[name]
    for fallback in FALLBACK.get(name, []):
        if fallback in policy.directives:
            return fallback, policy.directives[fallback]
    return None, []


def has_kind(tokens: list[SourceToken], kind: str, value: str | None = None) -> bool:
    return any(t.kind == kind and (value is None or t.value == value) for t in tokens)


def has_nonce_or_hash(tokens: list[SourceToken]) -> bool:
    return any(t.kind in ("nonce", "hash") for t in tokens)


def strict_dynamic_effective(tokens: list[SourceToken]) -> bool:
    """'strict-dynamic' 은 nonce/해시와 함께일 때 힘이 있다."""
    return has_kind(tokens, "keyword", "strict-dynamic") and has_nonce_or_hash(tokens)


def unsafe_inline_effective(tokens: list[SourceToken]) -> bool:
    """nonce·해시·strict-dynamic 이 있으면 같은 지시어의 'unsafe-inline' 은 무시된다."""
    if not has_kind(tokens, "keyword", "unsafe-inline"):
        return False
    if has_nonce_or_hash(tokens) or has_kind(tokens, "keyword", "strict-dynamic"):
        return False
    return True


def allows_wildcard_hosts(tokens: list[SourceToken]) -> bool:
    """호스트·스킴을 가리지 않고 허용하는가 (`*`, `https:`, `http:` …). strict-dynamic 이면 무시."""
    if strict_dynamic_effective(tokens):
        return False
    if has_kind(tokens, "wildcard"):
        return True
    return any(t.kind == "scheme" and t.value in ("http", "https") for t in tokens)


def allows_scheme(tokens: list[SourceToken], scheme: str) -> bool:
    if strict_dynamic_effective(tokens):
        return False
    return has_kind(tokens, "scheme", scheme) or has_kind(tokens, "wildcard")


def has_insecure_host(tokens: list[SourceToken]) -> bool:
    if strict_dynamic_effective(tokens):
        return False
    if has_kind(tokens, "scheme", "http"):
        return True
    return any(t.kind == "host" and t.value.startswith("http://") for t in tokens)


def wildcard_subdomains(tokens: list[SourceToken]) -> list[str]:
    if strict_dynamic_effective(tokens):
        return []
    out: list[str] = []
    for t in tokens:
        if t.kind == "host":
            host = t.value.split("://", 1)[-1].split("/", 1)[0]
            if host.startswith("*."):
                out.append(t.raw)
    return out


@dataclass
class CSPAnalysis:
    enforcing: list[Policy] = field(default_factory=list)
    report_only: list[Policy] = field(default_factory=list)
    header_values: list[str] = field(default_factory=list)
    report_only_values: list[str] = field(default_factory=list)
    obsolete_headers: list[str] = field(default_factory=list)

    @property
    def present(self) -> bool:
        return bool(self.enforcing)

    @property
    def report_only_present(self) -> bool:
        return bool(self.report_only)

    @property
    def policy_count(self) -> int:
        return len(self.enforcing)

    @property
    def length(self) -> int:
        return sum(len(v) for v in self.header_values)

    def all_policies(self) -> list[Policy]:
        return self.enforcing + self.report_only

    # ------------------------------------------------------------- 스크립트
    def script_effective(self) -> list[tuple[Policy, str | None, list[SourceToken]]]:
        return [(p, *effective(p, "script-src")) for p in self.enforcing]

    def script_restricting(self) -> list[tuple[Policy, str, list[SourceToken]]]:
        return [(p, name, toks) for p, name, toks in self.script_effective() if name is not None]

    @property
    def script_unrestricted(self) -> bool:
        """어떤 집행 정책도 script-src/default-src 를 정의하지 않으면 스크립트는 전부 허용."""
        return self.present and not self.script_restricting()

    @property
    def script_unrestricted_on_report_only(self) -> bool:
        return (not self.present) and self.report_only_present and not any(
            effective(p, "script-src")[0] for p in self.report_only)

    def combined_permits_unsafe_inline(self) -> bool:
        restricting = self.script_restricting()
        return bool(restricting) and all(unsafe_inline_effective(toks) for _, _, toks in restricting)

    def any_unsafe_inline_raw(self) -> bool:
        return any(has_kind(toks, "keyword", "unsafe-inline") for _, _, toks in self.script_restricting())

    def any_unsafe_inline_ignored(self) -> bool:
        return any(has_kind(toks, "keyword", "unsafe-inline") and not unsafe_inline_effective(toks)
                   for _, _, toks in self.script_restricting())

    def combined_permits_unsafe_eval(self) -> bool:
        restricting = self.script_restricting()
        return bool(restricting) and all(has_kind(toks, "keyword", "unsafe-eval") for _, _, toks in restricting)

    def combined_allows_wildcard_hosts(self) -> bool:
        restricting = self.script_restricting()
        return bool(restricting) and all(allows_wildcard_hosts(toks) for _, _, toks in restricting)

    def combined_allows_scheme(self, scheme: str) -> bool:
        restricting = self.script_restricting()
        return bool(restricting) and all(allows_scheme(toks, scheme) for _, _, toks in restricting)

    def script_wildcard_subdomains(self) -> list[str]:
        out: list[str] = []
        for _, _, toks in self.script_restricting():
            for host in wildcard_subdomains(toks):
                if host not in out:
                    out.append(host)
        return out

    def script_has_insecure_host(self) -> bool:
        return any(has_insecure_host(toks) for _, _, toks in self.script_restricting())

    def strict_dynamic_without_nonce(self) -> bool:
        for _, _, toks in self.script_restricting():
            if has_kind(toks, "keyword", "strict-dynamic") and not has_nonce_or_hash(toks):
                return True
        return False

    def any_unsafe_hashes(self) -> bool:
        return any(has_kind(toks, "keyword", "unsafe-hashes")
                   for p in self.enforcing for toks in p.directives.values())

    def script_has_nonce_or_hash(self) -> bool:
        return any(has_nonce_or_hash(toks) for _, _, toks in self.script_restricting())

    # ------------------------------------------------------------- 스타일
    def style_restricting(self) -> list[tuple[Policy, str, list[SourceToken]]]:
        out = []
        for p in self.enforcing:
            name, toks = effective(p, "style-src")
            if name is not None:
                out.append((p, name, toks))
        return out

    def combined_permits_unsafe_inline_style(self) -> bool:
        restricting = self.style_restricting()
        return bool(restricting) and all(unsafe_inline_effective(toks) for _, _, toks in restricting)

    # ------------------------------------------------------------- 개별 지시어
    def object_blocked(self) -> bool:
        """어느 정책이든 object-src 를 'none' 하나로 막으면 오브젝트는 차단된다(교집합)."""
        for p in self.enforcing:
            name, toks = effective(p, "object-src")
            if name is not None and len(toks) == 1 and toks[0].kind == "none":
                return True
        return False

    def object_defined(self) -> bool:
        return any(effective(p, "object-src")[0] is not None for p in self.enforcing)

    def base_uri_defined(self) -> bool:
        return any(p.has("base-uri") for p in self.enforcing)

    def base_uri_wildcard(self) -> bool:
        for p in self.enforcing:
            for t in p.tokens("base-uri"):
                if t.kind == "wildcard" or (t.kind == "scheme" and t.value in ("http", "https")):
                    return True
        return False

    def form_action_defined(self) -> bool:
        return any(p.has("form-action") for p in self.enforcing)

    def form_action_wildcard(self) -> bool:
        for p in self.enforcing:
            for t in p.tokens("form-action"):
                if t.kind == "wildcard" or (t.kind == "scheme" and t.value in ("http", "https")):
                    return True
        return False

    def frame_ancestors_defs(self) -> list[list[SourceToken]]:
        return [p.tokens("frame-ancestors") for p in self.enforcing if p.has("frame-ancestors")]

    @property
    def frame_ancestors_present(self) -> bool:
        return bool(self.frame_ancestors_defs())

    def frame_ancestors_all_allow_all(self) -> bool:
        """frame-ancestors 를 정의한 모든 정책이 `*`/스킴만으로 전부 허용하는가."""
        defs = self.frame_ancestors_defs()
        if not defs:
            return False
        return all(any(t.kind == "wildcard" or (t.kind == "scheme" and t.value in ("http", "https"))
                       for t in toks) for toks in defs)

    def frame_ancestors_has_http(self) -> bool:
        for toks in self.frame_ancestors_defs():
            for t in toks:
                if t.kind == "scheme" and t.value == "http":
                    return True
                if t.kind == "host" and t.value.startswith("http://"):
                    return True
        return False

    def frame_ancestors_none(self) -> bool:
        for p in self.enforcing:
            toks = p.tokens("frame-ancestors")
            if len(toks) == 1 and toks[0].kind == "none":
                return True
        return False

    def frame_ancestors_self_only(self) -> bool:
        for p in self.enforcing:
            toks = p.tokens("frame-ancestors")
            if len(toks) == 1 and toks[0].kind == "keyword" and toks[0].value == "self":
                return True
        return False

    def frame_ancestors_invalid(self) -> list[str]:
        issues: list[str] = []
        for p in self.enforcing:
            if not p.has("frame-ancestors"):
                continue
            toks = p.tokens("frame-ancestors")
            if not toks:
                issues.append("빈 frame-ancestors")
            elif any(t.kind in ("unquoted_keyword", "unknown_keyword", "other") for t in toks):
                issues.append("알 수 없는 토큰: " + " ".join(t.raw for t in toks))
            elif any(t.kind == "none" for t in toks) and len(toks) > 1:
                issues.append("'none' 과 다른 값이 함께 있음")
        return issues

    @property
    def upgrade_insecure(self) -> bool:
        return any(p.has("upgrade-insecure-requests") for p in self.enforcing)

    @property
    def has_report(self) -> bool:
        return any(p.has("report-uri") or p.has("report-to") for p in self.enforcing)

    def deprecated_directives(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for p in self.enforcing:
            for name in p.deprecated_directives:
                out.append((name, DEPRECATED_DIRECTIVES[name]))
        return out

    def unknown_directives(self) -> list[str]:
        out: list[str] = []
        for p in self.enforcing:
            for name in p.unknown_directives:
                if name not in out:
                    out.append(name)
        return out

    def duplicate_directives(self) -> list[str]:
        out: list[str] = []
        for p in self.enforcing:
            for name in p.duplicates:
                if name not in out:
                    out.append(name)
        return out

    def unquoted_keywords(self) -> list[str]:
        out: list[str] = []
        for p in self.enforcing:
            for name, toks in p.directives.items():
                for t in toks:
                    if t.kind == "unquoted_keyword":
                        out.append(f"{name}: {t.raw}")
        return out

    def unknown_keywords(self) -> list[str]:
        out: list[str] = []
        for p in self.enforcing:
            for name, toks in p.directives.items():
                for t in toks:
                    if t.kind == "unknown_keyword":
                        out.append(f"{name}: {t.raw}")
        return out

    def none_with_others(self) -> list[str]:
        out: list[str] = []
        for p in self.enforcing:
            for name, toks in p.directives.items():
                if any(t.kind == "none" for t in toks) and len(toks) > 1:
                    out.append(name)
        return out

    def script_src_attr_unsafe_inline(self) -> bool:
        for p in self.enforcing:
            if p.has("script-src-attr") and unsafe_inline_effective(p.tokens("script-src-attr")):
                return True
        return False

    def malformed(self) -> list[str]:
        issues: list[str] = []
        for p in self.enforcing:
            if not p.directives:
                issues.append("지시어가 없는 정책")
            if p.bad_names:
                issues.append("지시어 이름이 잘못됨: " + ", ".join(p.bad_names))
        return issues

    def empty_part_policies(self) -> int:
        return sum(p.empty_parts for p in self.enforcing)


def analyze_csp(headers_values: list[str], report_only_values: list[str] | None = None,
                obsolete_values: list[str] | None = None) -> CSPAnalysis:
    enforcing = [parse_policy(piece) for piece in split_policies(headers_values)]
    report_only = [parse_policy(piece) for piece in split_policies(report_only_values or [])]
    return CSPAnalysis(enforcing=enforcing, report_only=report_only,
                       header_values=list(headers_values),
                       report_only_values=list(report_only_values or []),
                       obsolete_headers=list(obsolete_values or []))
