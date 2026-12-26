"""검증 — 서명 확인과 클레임 판정. `audit.py` 와 MCP 툴이 같은 함수를 쓴다.

클레임 판정의 exp·nbf·iat·iss·aud 는 PyJWT 2.x 와 같은 규칙을 따른다
(`tools/crosscheck.py` 가 같은 입력 400여 건에서 두 판정을 맞대어 센다).
그 밖의 것(azp·nonce·max_age·scope)은 OIDC Core 3.1.3.7 / 11 을 따른다.
"""

from __future__ import annotations

import hashlib
import hmac as hmac_mod
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import jwtcodec as J
from . import jwks as JW
from .model import Bundle, Expected, TokenEntry


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    blocking: bool = True

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "blocking": self.blocking}


@dataclass
class SigResult:
    status: str
    detail: str = ""
    key: JW.JwkKey | None = None
    crack_word: str | None = None

    def ok(self) -> bool:
        return self.status in ("ok", "hmac-ok")


@dataclass
class VerifyResult:
    accepted: bool
    signature: SigResult | None
    checks: list[Check] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "signature": None if self.signature is None else {
                "status": self.signature.status, "detail": self.signature.detail,
                "kid": self.signature.key.kid if self.signature.key else None,
            },
            "checks": [c.as_dict() for c in self.checks],
        }


def _int_value(value):
    """PyJWT 의 int(payload[claim]) 와 같다 — 실패하면 None."""
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return None


def iso(ts: int) -> str:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return f"{ts} (시각 범위 밖)"


def verify_claims(payload: dict, expected: Expected, now: int, kind: str = "token") -> list[Check]:
    checks: list[Check] = []
    leeway = expected.leeway_s or 0

    # --- exp ---------------------------------------------------------------
    if "exp" not in payload:
        checks.append(Check("exp_present", False, "exp 없음"))
    else:
        checks.append(Check("exp_present", True, "exp 있음"))
        exp = _int_value(payload["exp"])
        if exp is None:
            checks.append(Check("exp", False, "exp 를 정수로 읽을 수 없다"))
        elif exp <= now - leeway:
            checks.append(Check("exp", False, f"만료됨: exp {iso(exp)} ≤ 기준 {iso(now)} - {leeway}s"))
        else:
            checks.append(Check("exp", True, f"만료 아님: exp {iso(exp)} · 남은 {exp - now}s"))

    # --- nbf ---------------------------------------------------------------
    if "nbf" in payload:
        nbf = _int_value(payload["nbf"])
        if nbf is None:
            checks.append(Check("nbf", False, "nbf 를 정수로 읽을 수 없다"))
        elif nbf > now + leeway:
            checks.append(Check("nbf", False, f"아직 유효 전: nbf {iso(nbf)} > {iso(now)} + {leeway}s"))
        else:
            checks.append(Check("nbf", True, f"nbf 지남: {iso(nbf)}"))

    # --- iat ---------------------------------------------------------------
    if "iat" in payload:
        iat = _int_value(payload["iat"])
        if iat is None:
            checks.append(Check("iat", False, "iat 를 정수로 읽을 수 없다"))
        elif iat > now + leeway:
            checks.append(Check("iat", False, f"iat 가 미래: {iso(iat)} > {iso(now)} + {leeway}s"))
        else:
            checks.append(Check("iat", True, f"iat 지남: {iso(iat)}"))

    # --- iss ---------------------------------------------------------------
    if expected.issuer:
        iss = payload.get("iss")
        if "iss" not in payload:
            checks.append(Check("iss", False, "iss 없음"))
        elif not isinstance(iss, str):
            checks.append(Check("iss", False, "iss 가 문자열이 아니다"))
        elif iss != expected.issuer:
            checks.append(Check("iss", False, f"기대 {expected.issuer!r} ≠ 토큰 {iss!r}"))
        else:
            checks.append(Check("iss", True, f"iss 일치: {iss}"))

    # --- aud ---------------------------------------------------------------
    if expected.audiences:
        aud = payload.get("aud")
        if "aud" not in payload or not aud:
            checks.append(Check("aud", False, "aud 없음"))
        elif isinstance(aud, str):
            if aud in expected.audiences:
                checks.append(Check("aud", True, f"aud 일치: {aud}"))
            else:
                checks.append(Check("aud", False, f"기대 {expected.audiences} 에 없다: {aud!r}"))
        elif isinstance(aud, list) and all(isinstance(x, str) for x in aud):
            hits = [x for x in aud if x in expected.audiences]
            if hits:
                checks.append(Check("aud", True, f"aud 일치: {hits[0]}"))
            else:
                checks.append(Check("aud", False, f"기대 {expected.audiences} 와 겹치지 않는다: {aud}"))
        else:
            checks.append(Check("aud", False, "aud 형식이 문자열·문자열 배열이 아니다"))

    # --- azp (OIDC Core 3.1.3.7) --------------------------------------------
    if expected.client_id and "azp" in payload:
        if payload.get("azp") != expected.client_id:
            checks.append(Check("azp", False, f"azp {payload.get('azp')!r} ≠ 기대 클라이언트 {expected.client_id!r}"))
        else:
            checks.append(Check("azp", True, f"azp 일치: {expected.client_id}"))

    # --- nonce (OIDC Core 3.1.3.7) ------------------------------------------
    if expected.nonce and kind == "id_token":
        nonce = payload.get("nonce")
        if "nonce" not in payload:
            checks.append(Check("nonce", False, "요청한 nonce 가 토큰에 없다"))
        elif nonce != expected.nonce:
            checks.append(Check("nonce", False, "nonce 가 요청 값과 다르다"))
        else:
            checks.append(Check("nonce", True, "nonce 일치"))

    # --- auth_time / max_age (OIDC Core 3.1.2.1) ----------------------------
    if expected.max_age_s is not None and kind == "id_token":
        auth_time = _int_value(payload.get("auth_time"))
        if "auth_time" not in payload or auth_time is None:
            checks.append(Check("auth_time", False, "auth_time 이 없다"))
        elif auth_time + expected.max_age_s < now:
            checks.append(Check("auth_time", False, f"auth_time {iso(auth_time)} + max_age {expected.max_age_s}s < {iso(now)}"))
        else:
            checks.append(Check("auth_time", True, f"auth_time {iso(auth_time)}"))

    # --- scope -------------------------------------------------------------
    if expected.required_scopes and kind == "access_token":
        scope = payload.get("scope")
        if not isinstance(scope, str):
            checks.append(Check("scope", False, "scope 없음/문자열이 아님"))
        else:
            have = set(scope.split())
            missing = [s for s in expected.required_scopes if s not in have]
            if missing:
                checks.append(Check("scope", False, f"필요한 scope 없음: {missing}"))
            else:
                checks.append(Check("scope", True, f"scope 있음: {', '.join(expected.required_scopes)}"))

    return checks


def crack_hmac(alg: str, signing_input: bytes, signature: bytes, wordlist: list[str]) -> str | None:
    hashfn = J.HMAC_ALGS.get(alg)
    if hashfn is None or not signature:
        return None
    digest_fn = getattr(hashlib, hashfn)
    for word in wordlist:
        digest = hmac_mod.new(word.encode("utf-8"), signing_input, digest_fn).digest()
        if hmac_mod.compare_digest(digest, signature):
            return word
    return None


def evaluate_signature(bundle: Bundle, entry: TokenEntry) -> SigResult:
    parsed = entry.parsed
    header = entry.header()
    if parsed.kind != "jws":
        return SigResult("not-checked", "JWS 가 아니다")
    alg = header.get("alg")
    if not isinstance(alg, str) or not alg:
        return SigResult("not-checked", "alg 없음")
    if alg.lower() == "none":
        return SigResult("none", "alg none — 서명이 없다")
    if alg not in J.SUPPORTED_ALGS:
        return SigResult("unsupported", f"지원하지 않는 alg: {alg}")
    if bundle.jwks is None:
        return SigResult("no-key", "JWKS 가 없다")
    if alg in J.HMAC_ALGS:
        if bundle.expected.hmac_secret:
            ok = JW.verify_hmac(alg, parsed.signing_input or b"", parsed.signature or b"",
                                bundle.expected.hmac_secret.encode("utf-8"))
            return SigResult("hmac-ok" if ok else "hmac-failed", "제공한 비밀키로 확인")
        word = crack_hmac(alg, parsed.signing_input or b"", parsed.signature or b"",
                          bundle.normalized_wordlist())
        if word is not None:
            return SigResult("hmac-cracked", f"단어장에서 비밀키를 찾았다: {word!r}", crack_word=word)
        return SigResult("hmac-no-secret", "비밀키가 없어 확인하지 못했다 (단어장에서도 안 나옴)")

    candidates, why = JW.select_keys(bundle.jwks, header)
    if why == "kid-not-found":
        return SigResult("kid-not-found", f"kid {header.get('kid')!r} 에 맞는 키가 JWKS 에 없다")
    if not candidates:
        return SigResult("no-key", "alg 에 맞는 후보 키가 JWKS 에 없다")
    if len(candidates) > 1:
        return SigResult("multiple", f"kid 없이 후보 키 {len(candidates)}개 — 어느 키인지 고를 수 없다")
    key = candidates[0]
    if key.public_key is None:
        return SigResult("no-key", key.params_error or "공개키를 만들지 못했다", key=key)
    ok, reason = JW.verify_signature_jwk(key, alg, parsed.signing_input or b"", parsed.signature or b"")
    return SigResult("ok" if ok else "failed", reason, key=key)


def verify_token(bundle: Bundle, entry: TokenEntry) -> VerifyResult:
    sig = evaluate_signature(bundle, entry)
    checks = verify_claims(entry.payload(), bundle.expected, bundle.expected.resolved_now(), entry.kind)
    sig_ok = sig.ok()
    if sig.status == "none":
        sig_ok = False
    not_checked = sig.status in ("no-key", "kid-not-found", "multiple", "hmac-no-secret", "unsupported")
    accepted = bool(sig_ok and not not_checked and all(c.ok for c in checks if c.blocking))
    return VerifyResult(accepted=accepted, signature=sig, checks=checks)
