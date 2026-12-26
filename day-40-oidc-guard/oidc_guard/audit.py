"""규칙 엔진 — OIDC 묶음 하나를 재서 점수·판정·걸린 규칙을 낸다.

서명을 '확인'하는 것과 클레임을 '판정'하는 것은 따로다. 확인하지 못한 것은 확인(hold)으로 남긴다.
네트워크를 쓰지 않고, 토큰·키·문서를 밖으로 보내지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import jwtcodec as J
from . import jwks as JW
from . import oidc as O
from . import verify as V
from .model import Bundle, Expected
from .rules import AREA_ORDER, BLOCK, HOLD, LABEL_KO, NOTE, PENALTY, RULES, WARN

SEVERITY_ORDER = {BLOCK: 0, HOLD: 1, WARN: 2, NOTE: 3}
JWE_ALGS = frozenset({
    "RSA-OAEP", "RSA-OAEP-256", "RSA1_5", "A128KW", "A192KW", "A256KW", "dir",
    "ECDH-ES", "ECDH-ES+A128KW", "ECDH-ES+A192KW", "ECDH-ES+A256KW",
    "A128GCMKW", "A192GCMKW", "A256GCMKW", "PBES2-HS256+A128KW", "PBES2-HS384+A192KW",
    "PBES2-HS512+A256KW", "A128GCM", "A192GCM", "A256GCM", "A128CBC-HS256",
    "A192CBC-HS384", "A256CBC-HS512",
})
KNOWN_AUTH_METHODS = frozenset({
    "client_secret_basic", "client_secret_post", "client_secret_jwt", "private_key_jwt",
    "tls_client_auth", "self_signed_tls_client_auth", "none",
})
ALLOWED_TYPS = frozenset({"jwt", "at+jwt", "application/at+jwt", "jose", "application/jose", "jose+json"})
TIME_MIN, TIME_MAX = 946684800, 4102444800   # 2000-01-01 ~ 2100-01-01
MILLIS_THRESHOLD = 10 ** 11


@dataclass
class Finding:
    rule: str
    detail: str
    where: str | None
    severity: str
    title: str
    hint: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "title": self.title,
                "detail": self.detail, "where": self.where, "hint": self.hint}


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"      # pass | warn | hold
    counts: dict = field(default_factory=dict)
    area_counts: dict = field(default_factory=dict)

    @property
    def rules_hit(self) -> set[str]:
        return {f.rule for f in self.findings}

    def by_severity(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.where or ""))

    def verdict_ko(self) -> str:
        return {"pass": "통과", "warn": "주의", "hold": "보류"}[self.verdict]

    def summary_line(self) -> str:
        c = self.counts
        return (f"점수 {self.score}/100 · 판정 {self.verdict_ko()} "
                f"(막음 {c.get(BLOCK, 0)} · 주의 {c.get(WARN, 0)} · 참고 {c.get(NOTE, 0)} · "
                f"확인 {c.get(HOLD, 0)})")

    def as_dict(self) -> dict:
        return {"score": self.score, "verdict": self.verdict, "verdict_ko": self.verdict_ko(),
                "counts": dict(self.counts), "area_counts": dict(self.area_counts),
                "findings": [f.as_dict() for f in self.findings]}


class _Collector:
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def add(self, rule_id: str, detail: str = "", where: str | None = None) -> None:
        rule = RULES[rule_id]
        self.findings.append(Finding(rule=rule.id, detail=detail, where=where, severity=rule.severity,
                                     title=rule.title, hint=rule.hint))


def _kid_injection(kid: str) -> bool:
    return ("\\" in kid or "://" in kid or kid.startswith("/")
            or ".." in kid.split("/"))


def _time_ok(value: int) -> bool:
    return TIME_MIN <= value <= TIME_MAX


# --------------------------------------------------------------------------- parse + header


def _check_parse(c: _Collector, entry, where: str) -> bool:
    parsed = entry.parsed
    codes = parsed.notice_codes()
    if "bearer_prefix" in codes:
        c.add("parse-bearer-prefix", "Bearer 접두사", where)
    if "whitespace" in codes:
        c.add("parse-whitespace", "공백·줄바꿈", where)
    if "non_ascii" in codes:
        c.add("parse-non-ascii", "비ASCII 문자", where)
    if "padding" in codes:
        c.add("parse-b64url-padding", "'=' 패딩", where)
    if parsed.error:
        c.add(parsed.error, parsed.error_detail, where)
        return False
    if parsed.kind == "jwe":
        c.add("parse-jwe-encrypted", "다섯 칸 — 암호화된 토큰이다", where)
        return False
    if "segment_too_large" in codes:
        name = next(n.detail for n in parsed.notices if n.code == "segment_too_large")
        c.add("parse-segment-too-large", name, where)
    if "signature_empty" in codes:
        c.add("parse-signature-empty", "signature 칸이 비었다", where)
    dups = parsed.header_dups + parsed.payload_dups
    if dups:
        c.add("parse-json-duplicate-key", f"중복 키: {', '.join(sorted(set(dups)))}", where)
    return True


def _check_header(c: _Collector, entry, bundle: Bundle, sig: V.SigResult, where: str) -> None:
    header = entry.header()
    jwks = bundle.jwks
    alg = header.get("alg")
    if "alg" not in header or alg is None:
        c.add("hdr-alg-missing", "alg 없음", where)
    elif not isinstance(alg, str):
        c.add("hdr-alg-not-string", f"alg={alg!r}", where)
    elif alg.lower() == "none":
        c.add("hdr-alg-none", "alg: none", where)
    elif alg not in J.JWS_ALGS:
        c.add("hdr-alg-unknown", f"alg={alg!r}", where)
    elif alg in J.HMAC_ALGS:
        c.add("hdr-alg-hs-symmetric", f"alg={alg}", where)
        if jwks is not None and jwks.keys and not any(k.kty == "oct" for k in jwks.keys) \
                and jwks.sig_keys():
            c.add("hdr-alg-hs-with-asymmetric-jwks", f"토큰 alg={alg} · JWKS 는 비대칭 키 {len(jwks.keys)}개", where)

    typ = header.get("typ")
    if typ is None or typ == "":
        c.add("hdr-typ-missing", "typ 없음", where)
    elif not isinstance(typ, str) or typ.lower() not in ALLOWED_TYPS:
        c.add("hdr-typ-unexpected", f"typ={typ!r}", where)
    elif typ.lower() in J.ACCESS_TOKEN_TYPS:
        c.add("hdr-typ-access-token", f"typ={typ}", where)

    kid = header.get("kid")
    if "kid" not in header or kid is None or kid == "":
        if jwks is not None and len(jwks.keys) > 1:
            c.add("hdr-kid-missing", f"JWKS 키 {len(jwks.keys)}개 · 토큰에 kid 없음", where)
    elif not isinstance(kid, str):
        c.add("hdr-kid-not-string", f"kid={kid!r}", where)
    else:
        if _kid_injection(kid):
            c.add("hdr-kid-path-injection", f"kid={kid!r}", where)
        if sig.status == "kid-not-found":
            c.add("hdr-kid-not-in-jwks", f"kid={kid!r} (JWKS 키 {len(jwks.keys)}개)", where)

    if "jku" in header:
        c.add("hdr-jku-present", f"jku={header.get('jku')!r}", where)
    if "x5u" in header:
        c.add("hdr-x5u-present", f"x5u={header.get('x5u')!r}", where)
    if "jwk" in header:
        c.add("hdr-jwk-embedded", "jwk 헤더", where)
    if header.get("crit"):
        c.add("hdr-crit-present", f"crit={header.get('crit')!r}", where)
    if header.get("b64") is False:
        c.add("hdr-b64-false", "b64: false", where)
    if "x5c" in header:
        c.add("hdr-x5c-present", "x5c 헤더", where)
    if "cty" in header:
        c.add("hdr-cty-nested", f"cty={header.get('cty')!r}", where)

    if isinstance(alg, str) and sig.key is not None and sig.key.alg and sig.key.alg != alg:
        c.add("hdr-alg-key-mismatch", f"토큰 alg={alg} · 키 alg={sig.key.alg}", where)


# --------------------------------------------------------------------------- claims


def _check_claims(c: _Collector, entry, bundle: Bundle, where: str) -> None:
    payload = entry.payload()
    expected = bundle.expected
    now = expected.resolved_now()
    leeway = expected.leeway_s or 0
    kind = entry.kind

    exp_val = None
    if "exp" not in payload:
        c.add("claim-exp-missing", "exp 없음", where)
    else:
        raw = payload["exp"]
        if not isinstance(raw, int) or isinstance(raw, bool):
            c.add("claim-exp-type", f"exp={raw!r} ({type(raw).__name__})", where)
        exp_val = V._int_value(raw)
        if exp_val is None:
            c.add("claim-time-out-of-range", f"exp={raw!r} 를 시각으로 읽을 수 없다", where)
        else:
            if exp_val > MILLIS_THRESHOLD:
                c.add("claim-exp-in-millis", f"exp={exp_val}", where)
            if not _time_ok(exp_val):
                c.add("claim-time-out-of-range", f"exp={V.iso(exp_val)}", where)
            if exp_val <= now - leeway:
                c.add("claim-exp-expired", f"exp {V.iso(exp_val)} · 기준 {V.iso(now)} · leeway {leeway}s", where)

    iat_val = None
    if "iat" not in payload:
        c.add("claim-iat-missing", "iat 없음", where)
    else:
        raw = payload["iat"]
        if not isinstance(raw, int) or isinstance(raw, bool):
            c.add("claim-iat-type", f"iat={raw!r} ({type(raw).__name__})", where)
        iat_val = V._int_value(raw)
        if iat_val is not None:
            if not _time_ok(iat_val):
                c.add("claim-time-out-of-range", f"iat={V.iso(iat_val)}", where)
            if iat_val > now + leeway:
                c.add("claim-iat-future", f"iat {V.iso(iat_val)} > {V.iso(now)} + {leeway}s", where)
            if exp_val is not None and iat_val > exp_val:
                c.add("claim-iat-after-exp", f"iat {V.iso(iat_val)} > exp {V.iso(exp_val)}", where)

    nbf_val = None
    if "nbf" not in payload:
        c.add("claim-nbf-missing", "nbf 없음", where)
    else:
        raw = payload["nbf"]
        if not isinstance(raw, int) or isinstance(raw, bool):
            c.add("claim-nbf-type", f"nbf={raw!r} ({type(raw).__name__})", where)
        nbf_val = V._int_value(raw)
        if nbf_val is not None:
            if not _time_ok(nbf_val):
                c.add("claim-time-out-of-range", f"nbf={V.iso(nbf_val)}", where)
            if nbf_val > now + leeway:
                c.add("claim-nbf-future", f"nbf {V.iso(nbf_val)} > {V.iso(now)} + {leeway}s", where)
            if exp_val is not None and nbf_val > exp_val:
                c.add("claim-nbf-after-exp", f"nbf {V.iso(nbf_val)} > exp {V.iso(exp_val)}", where)

    if exp_val is not None:
        base = iat_val if iat_val is not None else now
        life = exp_val - base
        if life > expected.max_lifetime_s:
            c.add("claim-lifetime-long", f"수명 {life}s > 기준 {expected.max_lifetime_s}s", where)

    # iss ------------------------------------------------------------------
    iss = payload.get("iss")
    if "iss" not in payload:
        c.add("claim-iss-missing", "iss 없음", where)
    elif not isinstance(iss, str):
        c.add("claim-iss-type", f"iss={iss!r}", where)
    else:
        if not O.is_https(iss):
            c.add("claim-iss-not-https", f"iss={iss!r}", where)
        if expected.issuer and iss != expected.issuer:
            basis = " (끝 슬래시만 다르다)" if iss.rstrip("/") == expected.issuer.rstrip("/") else ""
            c.add("claim-iss-mismatch", f"토큰 {iss!r} ≠ 기대 {expected.issuer!r}{basis}", where)

    # sub ------------------------------------------------------------------
    sub = payload.get("sub")
    if "sub" not in payload:
        c.add("claim-sub-missing", "sub 없음", where)
    elif not isinstance(sub, str):
        c.add("claim-sub-type", f"sub={sub!r}", where)
    elif len(sub) > 255:
        c.add("claim-sub-too-long", f"sub {len(sub)}자", where)

    # aud ------------------------------------------------------------------
    aud = payload.get("aud")
    if "aud" not in payload:
        c.add("claim-aud-missing", "aud 없음", where)
    elif isinstance(aud, str):
        if expected.audiences and aud not in expected.audiences:
            c.add("claim-aud-mismatch", f"토큰 aud={aud!r} · 기대 {expected.audiences}", where)
    elif isinstance(aud, list) and all(isinstance(x, str) for x in aud):
        if len(aud) > 1 and "azp" not in payload:
            c.add("claim-aud-multi-no-azp", f"aud {len(aud)}개: {aud[:3]}", where)
        if expected.audiences and not any(x in expected.audiences for x in aud):
            c.add("claim-aud-mismatch", f"토큰 aud={aud} · 기대 {expected.audiences}", where)
    else:
        c.add("claim-aud-type", f"aud={aud!r}", where)

    if expected.client_id and "azp" in payload and payload.get("azp") != expected.client_id:
        c.add("claim-azp-mismatch", f"azp={payload.get('azp')!r} ≠ 기대 {expected.client_id!r}", where)

    if expected.nonce and kind == "id_token":
        if "nonce" not in payload:
            c.add("claim-nonce-missing", "요청한 nonce 없음", where)
        elif payload.get("nonce") != expected.nonce:
            c.add("claim-nonce-mismatch", f"nonce={payload.get('nonce')!r}", where)

    if "jti" not in payload:
        c.add("claim-jti-missing", "jti 없음", where)

    if expected.max_age_s is not None and kind == "id_token":
        auth_time = V._int_value(payload.get("auth_time"))
        if "auth_time" not in payload or auth_time is None:
            c.add("claim-auth-time-missing", "auth_time 없음", where)
        elif auth_time + expected.max_age_s < now:
            c.add("claim-auth-time-stale", f"auth_time {V.iso(auth_time)} + {expected.max_age_s}s < {V.iso(now)}", where)

    if kind == "access_token":
        if "scope" not in payload:
            c.add("claim-scope-missing", "scope 없음", where)
        elif not isinstance(payload.get("scope"), str):
            c.add("claim-scope-type", f"scope={payload.get('scope')!r}", where)
        if expected.required_scopes:
            scope = payload.get("scope")
            have = set(scope.split()) if isinstance(scope, str) else set()
            missing = [s for s in expected.required_scopes if s not in have]
            if missing:
                c.add("policy-required-scope-missing", f"없는 scope: {missing}", where)

    if "email" in payload:
        if "email_verified" in payload and not isinstance(payload.get("email_verified"), bool):
            c.add("claim-email-verified-type", f"email_verified={payload.get('email_verified')!r}", where)
        if payload.get("email_verified") is not True:
            c.add("claim-email-unverified", f"email_verified={payload.get('email_verified')!r}", where)

    groups = payload.get("groups")
    if isinstance(groups, list) and len(groups) > 200:
        c.add("claim-groups-bloated", f"groups {len(groups)}개", where)


# --------------------------------------------------------------------------- signature


def _check_signature(c: _Collector, entry, bundle: Bundle, sig: V.SigResult, where: str) -> None:
    alg = entry.header().get("alg")
    status = sig.status
    if status == "ok":
        key = sig.key
        c.add("sig-verify-ok", f"{key.label() if key else ''} kid={key.kid if key else None}", where)
    elif status == "hmac-ok":
        c.add("sig-verify-ok", "제공한 비밀키와 맞다", where)
    elif status == "failed":
        c.add("sig-verify-failed", sig.detail, where)
    elif status == "hmac-failed":
        c.add("sig-verify-failed", "제공한 비밀키와 맞지 않는다", where)
    elif status == "hmac-cracked":
        c.add("sig-hmac-cracked", f"비밀키 {sig.crack_word!r} — 단어장에서 찾음", where)
    elif status == "hmac-no-secret":
        c.add("sig-hmac-no-secret", "HS* 토큰 · 비밀키 없음", where)
        c.add("sig-hmac-not-in-wordlist", "기본 단어장 43개에서 안 나옴", where)
    elif status == "unsupported":
        c.add("sig-alg-unsupported", sig.detail, where)
    elif status == "no-key":
        c.add("sig-no-key", sig.detail, where)
    elif status == "multiple":
        c.add("sig-multiple-candidate-keys", sig.detail, where)

    if isinstance(alg, str) and alg.lower() != "none" and bundle.expected.allowed_algs is not None \
            and alg not in bundle.expected.allowed_algs:
        c.add("sig-alg-not-allowed", f"alg={alg} ∉ 허용 {bundle.expected.allowed_algs}", where)

    key = sig.key
    if key is not None:
        if key.kty == "RSA" and key.bits is not None and key.bits < 2048:
            c.add("sig-key-rsa-small", f"kid={key.kid!r} RSA {key.bits}bit", where)
        if key.exponent is not None and key.exponent < 65537:
            c.add("sig-key-rsa-exponent-weak", f"kid={key.kid!r} e={key.exponent}", where)
        if key.kty == "EC" and key.crv and key.crv not in JW.NIST_CURVES:
            c.add("sig-key-ec-curve-weak", f"kid={key.kid!r} crv={key.crv}", where)
        if key.use == "enc":
            c.add("sig-key-use-enc", f"kid={key.kid!r} use=enc", where)
        if key.key_ops is not None and "verify" not in key.key_ops:
            c.add("sig-key-ops-no-verify", f"kid={key.kid!r} key_ops={key.key_ops}", where)


# --------------------------------------------------------------------------- jwks


def _check_jwks(c: _Collector, bundle: Bundle) -> None:
    jwks = bundle.jwks
    if jwks is None:
        return
    if jwks.error:
        c.add(jwks.error, jwks.error_detail, "jwks")
        return
    now_dt = JW.utc(bundle.expected.resolved_now())
    for key in jwks.keys:
        where = f"jwks#{key.index}"
        if not isinstance(key.raw, dict):
            c.add("jwks-key-not-object", f"#{key.index} 가 {type(key.raw).__name__} 이다", where)
            continue
        if key.kty is None:
            c.add("jwks-kty-missing", f"#{key.index}", where)
            continue
        if key.kty not in JW.KNOWN_KTY:
            c.add("jwks-kty-unknown", f"#{key.index} kty={key.kty!r}", where)
        if key.kty == "oct":
            c.add("jwks-key-symmetric-public", f"#{key.index} kid={key.kid!r}", where)
        if key.private_members:
            c.add("jwks-private-material", f"#{key.index} kid={key.kid!r} 재료: {', '.join(key.private_members)}", where)
        if key.kid_kind == "missing":
            c.add("jwks-kid-missing", f"#{key.index} ({key.kty})", where)
        elif key.kid_kind == "invalid":
            c.add("jwks-kid-missing", f"#{key.index} kid 가 문자열이 아니다", where)
        elif key.kid and _kid_injection(key.kid):
            c.add("jwks-kid-path-injection", f"#{key.index} kid={key.kid!r}", where)
        if key.kty in ("RSA", "EC", "OKP") and key.params_error:
            c.add("jwks-key-params-missing", f"#{key.index} kid={key.kid!r} — {key.params_error}", where)
        if key.kty == "RSA" and key.bits is not None and key.bits < 2048:
            c.add("jwks-key-rsa-small", f"#{key.index} kid={key.kid!r} RSA {key.bits}bit", where)
        if key.kty == "EC" and key.crv and key.crv not in JW.NIST_CURVES:
            c.add("jwks-key-ec-curve-weak", f"#{key.index} kid={key.kid!r} crv={key.crv}", where)
        if key.use is not None and key.use not in JW.KNOWN_USE:
            c.add("jwks-key-use-unknown", f"#{key.index} use={key.use!r}", where)
        if key.alg is not None:
            if key.alg not in J.JWS_ALGS and key.alg not in JWE_ALGS:
                c.add("jwks-key-alg-unknown", f"#{key.index} alg={key.alg!r}", where)
            want = J.ALG_KTY.get(key.alg)
            if want and key.kty in JW.KNOWN_KTY and want != key.kty:
                c.add("jwks-key-alg-kty-mismatch", f"#{key.index} alg={key.alg} · kty={key.kty}", where)
        if key.key_ops is not None:
            unknown = [op for op in key.key_ops if op not in JW.KNOWN_KEY_OPS]
            if unknown:
                c.add("jwks-key-ops-unknown", f"#{key.index} {unknown}", where)
        if key.x5c_error:
            c.add("jwks-x5c-invalid", f"#{key.index} {key.x5c_error}", where)
        if key.x5c_cert is not None:
            expired, not_yet = JW.check_x5c_times(key, now_dt)
            if expired:
                c.add("jwks-x5c-expired", f"#{key.index} kid={key.kid!r} 만료 {key.x5c_not_after:%Y-%m-%d}", where)
            if not_yet:
                c.add("jwks-x5c-not-yet-valid", f"#{key.index} kid={key.kid!r} 시작 {key.x5c_not_before:%Y-%m-%d}", where)
            if key.x5c_key_matches is False:
                c.add("jwks-x5c-key-mismatch", f"#{key.index} kid={key.kid!r}", where)

    kids: dict[str, list[int]] = {}
    for key in jwks.keys:
        if isinstance(key.kid, str) and key.kid:
            kids.setdefault(key.kid, []).append(key.index)
    for kid, idxs in kids.items():
        if len(idxs) > 1:
            c.add("jwks-kid-duplicate", f"kid={kid!r} → #{', #'.join(map(str, idxs))}", "jwks")

    prints: dict[str, list[int]] = {}
    for key in jwks.keys:
        if key.thumbprint:
            prints.setdefault(key.thumbprint, []).append(key.index)
    for tp, idxs in prints.items():
        if len(idxs) > 1:
            c.add("jwks-key-duplicate-material", f"같은 키 재료 → #{', #'.join(map(str, idxs))}", "jwks")

    if not [k for k in jwks.keys if k.use in (None, "sig") and k.kty != "oct"]:
        c.add("jwks-no-sig-key", f"키 {len(jwks.keys)}개 모두 서명용이 아니다", "jwks")


# --------------------------------------------------------------------------- discovery


def _check_discovery(c: _Collector, bundle: Bundle) -> None:
    doc = bundle.discovery
    if doc is None:
        return
    where = "discovery"
    if not doc.is_dict():
        c.add("disc-not-object", f"JSON {type(doc.raw).__name__}", where)
        return
    d = doc.raw
    issuer = doc.issuer()
    issuer_origin = None
    if issuer is None:
        c.add("disc-issuer-missing", "issuer 없음", where)
    elif not O.is_url(issuer):
        c.add("disc-issuer-not-url", f"issuer={issuer!r}", where)
    else:
        issuer_origin = O.origin_of(issuer)
        parts = O.split_url(issuer)
        if O.scheme_of(issuer) != "https":
            if O.is_localhost(parts.hostname):
                c.add("disc-issuer-localhost", issuer, where)
            else:
                c.add("disc-issuer-not-https", issuer, where)
        page = doc.source_url
        expected_iss = O.derive_issuer_from_url(page) if page else None
        if expected_iss is not None and issuer != expected_iss:
            c.add("disc-issuer-mismatch-source", f"문서 {issuer!r} ≠ 조회 URL 기준 {expected_iss!r}", where)
        if issuer.endswith("/"):
            c.add("disc-issuer-trailing-slash", issuer, where)
        if parts.query or parts.fragment:
            c.add("disc-issuer-query-fragment", issuer, where)

    def endpoint_rule(key: str, missing_rule: str, http_rule: str | None) -> str | None:
        value = d.get(key)
        if not isinstance(value, str) or not value:
            if missing_rule:
                c.add(missing_rule, f"{key} 없음", where)
            return None
        if not O.is_url(value):
            c.add("disc-endpoint-relative", f"{key}={value!r}", where)
            return None
        if O.scheme_of(value) != "https" and not O.is_localhost(O.split_url(value).hostname):
            if http_rule:
                c.add(http_rule, f"{key}={value}", where)
        return value

    jwks_uri = endpoint_rule("jwks_uri", "disc-jwks-uri-missing", "disc-jwks-uri-not-https")
    if jwks_uri and O.is_url(jwks_uri) and issuer_origin and O.origin_of(jwks_uri) != issuer_origin:
        c.add("disc-jwks-uri-cross-origin", f"jwks_uri {O.origin_of(jwks_uri)} · issuer {issuer_origin}", where)
    authz = endpoint_rule("authorization_endpoint", "disc-authz-endpoint-missing", "disc-authz-endpoint-not-https")
    if authz and O.is_url(authz) and issuer_origin and O.origin_of(authz) != issuer_origin:
        c.add("disc-authz-endpoint-cross-origin", f"authorization_endpoint {O.origin_of(authz)}", where)
    endpoint_rule("token_endpoint", "disc-token-endpoint-missing", "disc-token-endpoint-not-https")
    endpoint_rule("userinfo_endpoint", None, "disc-userinfo-endpoint-not-https")
    endpoint_rule("introspection_endpoint", None, "disc-introspection-not-https")
    endpoint_rule("revocation_endpoint", None, "disc-revocation-not-https")
    endpoint_rule("end_session_endpoint", None, "disc-end-session-not-https")
    endpoint_rule("frontchannel_logout_uri", None, "disc-frontchannel-not-https")
    for key in ("registration_endpoint",):
        value = endpoint_rule(key, None, None)
        if value and O.is_url(value) and O.scheme_of(value) != "https" \
                and not O.is_localhost(O.split_url(value).hostname):
            c.add("disc-registration-endpoint-not-https", value, where)
    for key in ("check_session_iframe", "pushed_authorization_request_endpoint",
                "device_authorization_endpoint", "backchannel_authentication_endpoint", "par_endpoint"):
        value = d.get(key)
        if not isinstance(value, str) or not value:
            continue
        if not O.is_url(value):
            c.add("disc-endpoint-relative", f"{key}={value!r}", where)
        elif O.scheme_of(value) != "https" and not O.is_localhost(O.split_url(value).hostname):
            c.add("disc-other-endpoint-not-https", f"{key}={value}", where)
    if isinstance(d.get("registration_endpoint"), str) and d.get("registration_endpoint"):
        reg = d.get("registration_endpoint")
        if O.is_url(reg) and O.scheme_of(reg) == "https":
            c.add("disc-registration-open", reg, where)

    # PKCE ------------------------------------------------------------------
    methods = doc.pkce_methods()
    has_s256 = False
    if methods is None:
        c.add("disc-pkce-missing", "code_challenge_methods_supported 없음", where)
    else:
        has_s256 = "S256" in methods
        if not has_s256:
            c.add("disc-pkce-no-s256", f"{methods}", where)
        if "plain" in methods:
            c.add("disc-pkce-plain", f"{methods}", where)
        foreign = [m for m in methods if m not in ("S256", "plain")]
        if foreign:
            c.add("disc-pkce-foreign-values", f"{foreign}", where)

    # response / grant -----------------------------------------------------
    response_types = doc.str_list("response_types_supported")
    if response_types is None or "code" not in response_types:
        c.add("disc-response-code-missing", f"{response_types}", where)
    if response_types:
        implicit = [rt for rt in response_types
                    if any(part in ("token", "id_token") for part in rt.split())]
        if implicit:
            c.add("disc-response-implicit", f"{implicit}", where)

    grants = doc.str_list("grant_types_supported")
    if grants is None:
        c.add("disc-grant-types-missing", "기본값에 implicit 포함", where)
    else:
        if "implicit" in grants:
            c.add("disc-grant-implicit", f"{grants}", where)
        if "password" in grants:
            c.add("disc-grant-password", f"{grants}", where)

    idt = doc.str_list("id_token_signing_alg_values_supported")
    if idt is None or not idt:
        c.add("disc-idtoken-alg-missing", f"{idt}", where)
    else:
        if any(a.lower() == "none" for a in idt):
            c.add("disc-idtoken-alg-none", f"{idt}", where)
        hs = [a for a in idt if a.upper().startswith("HS")]
        if hs:
            c.add("disc-idtoken-alg-hs", f"{hs}", where)
        unknown = [a for a in idt if a not in J.JWS_ALGS]
        if unknown:
            c.add("disc-idtoken-alg-unknown", f"{unknown}", where)

    subjects = doc.str_list("subject_types_supported")
    if subjects is None or not subjects:
        c.add("disc-subject-types-missing", "subject_types_supported 없음", where)
    elif set(subjects) == {"public"}:
        c.add("disc-subject-public-only", "public 만", where)

    scopes = doc.str_list("scopes_supported")
    if scopes is None:
        c.add("disc-scopes-missing", "scopes_supported 없음", where)
    else:
        if "openid" not in scopes:
            c.add("disc-scopes-no-openid", f"scopes_supported {scopes[:6]}", where)
        if "offline_access" not in scopes:
            c.add("disc-scopes-no-offline", "offline_access 없음", where)

    if doc.str_list("claims_supported") is None:
        c.add("disc-claims-supported-missing", "claims_supported 없음", where)

    auth_methods = doc.str_list("token_endpoint_auth_methods_supported")
    if auth_methods is None:
        c.add("disc-token-auth-methods-missing", "기본값 client_secret_basic", where)
    else:
        unknown_methods = [m for m in auth_methods if m not in KNOWN_AUTH_METHODS]
        if unknown_methods:
            c.add("disc-token-auth-unknown", f"{unknown_methods}", where)
        if "none" in auth_methods:
            c.add("disc-token-auth-none", "공개 클라이언트 none", where)
            if not has_s256:
                c.add("disc-token-auth-none-no-pkce", f"methods={auth_methods} · PKCE S256 없음", where)

    if d.get("authorization_response_iss_parameter_supported") is not True:
        c.add("disc-iss-param-missing", f"{d.get('authorization_response_iss_parameter_supported')!r}", where)
    if isinstance(d.get("dpop_signing_alg_values_supported"), list) and d.get("dpop_signing_alg_values_supported"):
        c.add("disc-dpop-supported", f"{d.get('dpop_signing_alg_values_supported')}", where)
    if d.get("tls_client_certificate_bound_access_tokens") is True:
        c.add("disc-mtls-bound", "tls_client_certificate_bound_access_tokens=true", where)


# --------------------------------------------------------------------------- mcp protected resource


def _check_protected_resource(c: _Collector, bundle: Bundle) -> None:
    pr = bundle.protected_resource
    if pr is None:
        return
    where = "protected-resource"
    if not pr.is_dict():
        c.add("mcp-pr-not-object", f"JSON {type(pr.raw).__name__}", where)
        return
    resource = pr.resource()
    if resource is None:
        c.add("mcp-pr-resource-missing", "resource 없음", where)
    else:
        if not O.is_url(resource):
            c.add("mcp-pr-resource-not-https", f"resource={resource!r} (URL 아님)", where)
        elif O.scheme_of(resource) != "https" and not O.is_localhost(O.split_url(resource).hostname):
            c.add("mcp-pr-resource-not-https", resource, where)
        if bundle.expected.resource and resource.rstrip("/") != bundle.expected.resource.rstrip("/"):
            c.add("mcp-pr-resource-mismatch", f"문서 {resource!r} ≠ 기대 {bundle.expected.resource!r}", where)
    servers = pr.auth_servers()
    if not servers:
        c.add("mcp-pr-auth-servers-missing", "authorization_servers 없음/빈 배열", where)
    else:
        for server in servers:
            if not O.is_url(server) or (O.scheme_of(server) != "https"
                                        and not O.is_localhost(O.split_url(server).hostname)):
                c.add("mcp-pr-auth-server-not-https", f"{server!r}", where)
        doc_issuer = bundle.discovery.issuer() if bundle.discovery is not None and bundle.discovery.is_dict() else None
        if doc_issuer and not any(s.rstrip("/") == doc_issuer.rstrip("/") for s in servers):
            c.add("mcp-pr-auth-server-not-issuer", f"{servers} · discovery issuer {doc_issuer!r}", where)
    bearer = pr.bearer_methods()
    if bearer is not None and not any(b.lower() == "header" for b in bearer):
        c.add("mcp-pr-bearer-not-header", f"{bearer}", where)
    if pr.scopes() is None or not pr.scopes():
        c.add("mcp-pr-scopes-missing", "scopes_supported 없음", where)


# --------------------------------------------------------------------------- policy


def _check_policy(c: _Collector, bundle: Bundle) -> None:
    expected: Expected = bundle.expected
    has_tokens = bool(bundle.tokens)
    if not has_tokens and expected.is_empty():
        return
    if expected.is_empty():
        c.add("policy-expected-missing", "issuer·audience 등 기대값 없음", "expected")
        return
    if not expected.issuer:
        c.add("policy-issuer-missing", "기대 issuer 없음", "expected")
    else:
        if not O.is_https(expected.issuer):
            c.add("policy-issuer-not-https", expected.issuer, "expected")
        if expected.issuer.endswith("/"):
            c.add("policy-issuer-trailing-slash", expected.issuer, "expected")
    if not expected.audiences:
        c.add("policy-audience-missing", "기대 audience 없음", "expected")
    if expected.allowed_algs is None:
        c.add("policy-allowed-algs-missing", "허용 알고리즘 목록 없음", "expected")
    else:
        weak = [a for a in expected.allowed_algs if a.lower() == "none" or a.upper().startswith("HS")]
        if weak:
            c.add("policy-allowed-algs-weak", f"{weak}", "expected")
    if expected.leeway_s > 300:
        c.add("policy-leeway-large", f"leeway {expected.leeway_s}s", "expected")
    if expected.leeway_s < 0:
        c.add("policy-leeway-negative", f"leeway {expected.leeway_s}s", "expected")
    if expected.max_lifetime_s > 86400:
        c.add("policy-max-lifetime-long", f"max_lifetime {expected.max_lifetime_s}s", "expected")
    if expected.now is None and has_tokens:
        c.add("policy-now-missing", "기준 시각 없음 → 지금 시각", "expected")


# --------------------------------------------------------------------------- entry


def audit_bundle(bundle: Bundle) -> AuditResult:
    c = _Collector()
    _check_policy(c, bundle)
    _check_discovery(c, bundle)
    _check_jwks(c, bundle)
    _check_protected_resource(c, bundle)
    for entry in bundle.tokens:
        where = entry.label
        if not _check_parse(c, entry, where):
            continue
        sig = V.evaluate_signature(bundle, entry)
        _check_header(c, entry, bundle, sig, where)
        _check_claims(c, entry, bundle, where)
        _check_signature(c, entry, bundle, sig, where)

    counts = {BLOCK: 0, WARN: 0, NOTE: 0, HOLD: 0}
    for f in c.findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    score = max(0, 100 - counts[BLOCK] * PENALTY[BLOCK] - counts[WARN] * PENALTY[WARN])
    if counts[BLOCK] or counts[HOLD]:
        verdict = "hold"
    elif counts[WARN]:
        verdict = "warn"
    else:
        verdict = "pass"
    areas: dict[str, int] = {}
    for f in c.findings:
        area = RULES[f.rule].area
        areas[area] = areas.get(area, 0) + 1
    result = AuditResult(findings=c.findings, score=score, verdict=verdict,
                         counts=counts, area_counts=areas)
    result.findings = result.by_severity()
    return result


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    before_rules = before.rules_hit
    after_rules = after.rules_hit
    return {
        "before_score": before.score, "after_score": after.score,
        "before_verdict": before.verdict, "after_verdict": after.verdict,
        "resolved": sorted(before_rules - after_rules),
        "new": sorted(after_rules - before_rules),
        "remaining": sorted(after_rules & before_rules),
        "before_counts": dict(before.counts), "after_counts": dict(after.counts),
    }
