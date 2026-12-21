"""보안 헤더의 나머지 — 프레임·Referrer·Permissions·교차출처·CORS·MIME·노출·폐기·캐시.

여기 있는 함수들은 원시 헤더 값만 받아 **사실(fact)** 만 만든다. 판정은 `audit.py` 가 규칙으로 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .http_hdrs import HeaderSet

XFO_VALID = {"deny", "sameorigin"}
REFERRER_TOKENS = {
    "no-referrer", "no-referrer-when-downgrade", "origin", "origin-when-cross-origin",
    "same-origin", "strict-origin", "strict-origin-when-cross-origin", "unsafe-url",
}
COOP_VALID = {"same-origin", "same-origin-allow-popups", "unsafe-none", "noopener-allow-popups"}
COEP_VALID = {"require-corp", "credentialless", "unsafe-none"}
CORP_VALID = {"same-origin", "same-site", "cross-origin"}
DEPRECATED_FEATURES = {"interest-cohort", "floc", "fledge"}
SENSITIVE_FEATURES = {
    "camera", "microphone", "geolocation", "usb", "serial", "hid", "bluetooth", "payment",
    "clipboard-read", "clipboard-write", "display-capture", "screen-wake-lock",
}
ORIGIN_RE = re.compile(r"^https?://[^\s/]+(?::\d+)?$", re.IGNORECASE)
VERSION_RE = re.compile(r"\d")
CHARSET_RE = re.compile(r"charset\s*=\s*\"?([A-Za-z0-9._-]+)\"?", re.IGNORECASE)


@dataclass
class Facts:
    # 프레임
    xfo_values: list[str] = field(default_factory=list)
    xfo_kinds: list[str] = field(default_factory=list)
    xfo_allow_from: list[str] = field(default_factory=list)
    xfo_invalid: list[str] = field(default_factory=list)
    xfo_conflict: bool = False
    # Referrer-Policy
    referrer_values: list[str] = field(default_factory=list)
    referrer_tokens: list[str] = field(default_factory=list)
    referrer_effective: str | None = None
    referrer_invalid: list[str] = field(default_factory=list)
    referrer_multiple: bool = False
    # Permissions-Policy
    permissions_values: list[str] = field(default_factory=list)
    permission_features: dict[str, str] = field(default_factory=dict)
    permission_wildcard: list[str] = field(default_factory=list)
    permission_malformed: list[str] = field(default_factory=list)
    permission_deprecated: list[str] = field(default_factory=list)
    permission_duplicates: list[str] = field(default_factory=list)
    permission_empty: bool = False
    # 교차출처
    coop_values: list[str] = field(default_factory=list)
    coop_state: str = "missing"  # missing | valid | unsafe-none | invalid
    coep_values: list[str] = field(default_factory=list)
    coep_state: str = "missing"
    corp_values: list[str] = field(default_factory=list)
    corp_state: str = "missing"
    coop_invalid: list[str] = field(default_factory=list)
    coep_invalid: list[str] = field(default_factory=list)
    corp_invalid: list[str] = field(default_factory=list)
    # CORS
    acao_values: list[str] = field(default_factory=list)
    cors_invalid_origin: list[str] = field(default_factory=list)
    cors_multiple: bool = False
    acac_present: bool = False
    acac_true: bool = False
    acam_values: list[str] = field(default_factory=list)
    acah_values: list[str] = field(default_factory=list)
    vary_tokens: list[str] = field(default_factory=list)
    # MIME
    xcto_values: list[str] = field(default_factory=list)
    xcto_state: str = "missing"  # missing | nosniff | invalid
    content_type: str | None = None
    content_type_media: str | None = None
    content_type_charset: str | None = None
    # 노출
    server_values: list[str] = field(default_factory=list)
    server_versioned: list[str] = field(default_factory=list)
    x_powered_by: list[str] = field(default_factory=list)
    aspnet_versions: list[str] = field(default_factory=list)
    x_generator: list[str] = field(default_factory=list)
    via_values: list[str] = field(default_factory=list)
    x_debug: list[str] = field(default_factory=list)
    # 폐기
    xss_protection_values: list[str] = field(default_factory=list)
    expect_ct: list[str] = field(default_factory=list)
    pkp: list[str] = field(default_factory=list)
    feature_policy: list[str] = field(default_factory=list)
    # 캐시
    cache_control_values: list[str] = field(default_factory=list)
    cache_directives: dict[str, str | None] = field(default_factory=dict)
    pragma_values: list[str] = field(default_factory=list)


def parse_permissions(values: list[str]) -> tuple[dict[str, str], list[str], list[str], list[str],
                                                   list[str], list[str], bool]:
    features: dict[str, str] = {}
    wildcard: list[str] = []
    malformed: list[str] = []
    deprecated: list[str] = []
    duplicates: list[str] = []
    empty = True
    for value in values:
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            empty = False
            if "=" not in item:
                malformed.append(item)
                continue
            feature, allow = item.split("=", 1)
            feature = feature.strip().lower()
            allow = allow.strip()
            if not feature or not allow:
                malformed.append(item)
                continue
            if allow == "*":
                ok = True
            elif allow.startswith("(") and allow.endswith(")"):
                inner = allow[1:-1].strip()
                ok = True
                if inner:
                    tokens = [tok.strip('"') for tok in inner.split()]
                    if any(not (tok == "*" or tok == "self" or ORIGIN_RE.match(tok))
                           for tok in tokens):
                        malformed.append(item)
                        ok = False
                    if "*" in tokens:
                        wildcard.append(feature)
            else:
                malformed.append(item)
                ok = False
            if not ok:
                continue
            if allow == "*":
                wildcard.append(feature)
            if feature in features:
                duplicates.append(feature)
                continue
            features[feature] = allow
            if feature in DEPRECATED_FEATURES:
                deprecated.append(feature)
    return features, wildcard, malformed, deprecated, duplicates, [], empty


def analyze_facts(hs: HeaderSet) -> Facts:
    f = Facts()
    # ---- 프레임
    f.xfo_values = hs.get_all("x-frame-options")
    for value in f.xfo_values:
        low = value.strip().lower()
        if low in XFO_VALID:
            f.xfo_kinds.append(low)
        elif low.startswith("allow-from"):
            f.xfo_kinds.append("allow-from")
            f.xfo_allow_from.append(value.strip()[len("allow-from"):].strip())
        else:
            f.xfo_kinds.append("invalid")
            f.xfo_invalid.append(value)
    f.xfo_conflict = len({k for k in f.xfo_kinds if k in XFO_VALID}) > 1 or (
        len(f.xfo_values) > 1 and len(set(v.strip().lower() for v in f.xfo_values)) > 1)

    # ---- Referrer-Policy
    f.referrer_values = hs.get_all("referrer-policy")
    for value in f.referrer_values:
        for tok in value.split(","):
            tok = tok.strip().lower()
            if not tok:
                continue
            f.referrer_tokens.append(tok)
            if tok in REFERRER_TOKENS:
                f.referrer_effective = tok
            else:
                f.referrer_invalid.append(tok)
    f.referrer_multiple = len(f.referrer_tokens) > 1 or len(f.referrer_values) > 1

    # ---- Permissions-Policy
    f.permissions_values = hs.get_all("permissions-policy")
    (f.permission_features, f.permission_wildcard, f.permission_malformed,
     f.permission_deprecated, f.permission_duplicates, _, f.permission_empty) = parse_permissions(
        f.permissions_values)

    # ---- 교차출처
    f.coop_values = hs.get_all("cross-origin-opener-policy")
    if f.coop_values:
        lows = [v.strip().lower() for v in f.coop_values]
        if len(set(lows)) > 1 or any(low not in COOP_VALID for low in lows):
            f.coop_state = "invalid"
            f.coop_invalid = [v for v in f.coop_values if v.strip().lower() not in COOP_VALID]
        elif lows[0] == "unsafe-none":
            f.coop_state = "unsafe-none"
        else:
            f.coop_state = "valid"
    f.coep_values = hs.get_all("cross-origin-embedder-policy")
    if f.coep_values:
        lows = [v.strip().lower() for v in f.coep_values]
        if len(set(lows)) > 1 or any(low not in COEP_VALID for low in lows):
            f.coep_state = "invalid"
            f.coep_invalid = [v for v in f.coep_values if v.strip().lower() not in COEP_VALID]
        elif lows[0] == "unsafe-none":
            f.coep_state = "unsafe-none"
        else:
            f.coep_state = "valid"
    f.corp_values = hs.get_all("cross-origin-resource-policy")
    if f.corp_values:
        lows = [v.strip().lower() for v in f.corp_values]
        if len(set(lows)) > 1 or any(low not in CORP_VALID for low in lows):
            f.corp_state = "invalid"
            f.corp_invalid = [v for v in f.corp_values if v.strip().lower() not in CORP_VALID]
        elif lows[0] == "cross-origin":
            f.corp_state = "cross-origin"
        else:
            f.corp_state = "valid"

    # ---- CORS
    f.acao_values = hs.get_all("access-control-allow-origin")
    f.cors_multiple = len(f.acao_values) > 1
    for value in f.acao_values:
        low = value.strip().lower()
        if low == "*" or low == "null":
            continue
        if not ORIGIN_RE.match(value.strip()):
            f.cors_invalid_origin.append(value)
    acac = hs.get_all("access-control-allow-credentials")
    f.acac_present = bool(acac)
    f.acac_true = any(v.strip().lower() == "true" for v in acac)
    f.acam_values = hs.get_all("access-control-allow-methods")
    f.acah_values = hs.get_all("access-control-allow-headers")
    for value in hs.get_all("vary"):
        for tok in value.split(","):
            tok = tok.strip().lower()
            if tok:
                f.vary_tokens.append(tok)

    # ---- MIME
    f.xcto_values = hs.get_all("x-content-type-options")
    if f.xcto_values:
        lows = [v.strip().lower() for v in f.xcto_values]
        f.xcto_state = "nosniff" if all(low == "nosniff" for low in lows) else "invalid"
    ct = hs.first("content-type")
    if ct:
        f.content_type = ct
        f.content_type_media = ct.split(";", 1)[0].strip().lower()
        match = CHARSET_RE.search(ct)
        if match:
            f.content_type_charset = match.group(1).lower()

    # ---- 노출
    f.server_values = hs.get_all("server")
    f.server_versioned = [v for v in f.server_values if VERSION_RE.search(v)]
    f.x_powered_by = hs.get_all("x-powered-by")
    f.aspnet_versions = hs.get_all("x-aspnet-version") + hs.get_all("x-aspnetmvc-version")
    f.x_generator = hs.get_all("x-generator")
    f.via_values = hs.get_all("via")
    f.x_debug = hs.get_all("x-debug")

    # ---- 폐기
    f.xss_protection_values = hs.get_all("x-xss-protection")
    f.expect_ct = hs.get_all("expect-ct")
    f.pkp = hs.get_all("public-key-pins") + hs.get_all("public-key-pins-report-only")
    f.feature_policy = hs.get_all("feature-policy")

    # ---- 캐시
    f.cache_control_values = hs.get_all("cache-control")
    f.pragma_values = hs.get_all("pragma")
    for value in f.cache_control_values:
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                key, val = item.split("=", 1)
                f.cache_directives[key.strip().lower()] = val.strip().strip('"')
            else:
                f.cache_directives[item.lower()] = None
    return f


def is_cors_origin_valid(origin: str) -> bool:
    low = origin.strip().lower()
    return low in ("*", "null") or bool(ORIGIN_RE.match(origin.strip()))
