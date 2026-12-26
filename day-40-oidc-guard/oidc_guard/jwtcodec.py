"""JWT 를 **검증하지 않고** 읽는다 — 칸 나누기·base64url·JSON(중복 키까지)·서명 칸.

`decoded ≠ verified`. 여기서 나오는 값은 아직 아무것도 증명하지 않는다.
서명 확인은 `jwks.py`, 클레임 판정은 `verify.py` 가 따로 한다.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass, field

B64URL_RE = re.compile(r"^[A-Za-z0-9_-]*$")
BEARER_RE = re.compile(r"^bearer\s+", re.IGNORECASE)
SEGMENT_MAX = 8192

# RFC 7518(JWA) + RFC 8037(EdDSA) + RFC 8812(ES256K) + "none"
JWS_ALGS = frozenset({
    "HS256", "HS384", "HS512", "RS256", "RS384", "RS512", "ES256", "ES384", "ES512",
    "PS256", "PS384", "PS512", "EdDSA", "ES256K", "none",
})
SUPPORTED_ALGS = frozenset({
    "HS256", "HS384", "HS512", "RS256", "RS384", "RS512", "ES256", "ES384", "ES512",
    "PS256", "PS384", "PS512", "EdDSA",
})
HMAC_ALGS = {"HS256": "sha256", "HS384": "sha384", "HS512": "sha512"}
RSA_ALGS = {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512"}
EC_ALGS = {"ES256", "ES384", "ES512"}
ALG_KTY = {
    "HS256": "oct", "HS384": "oct", "HS512": "oct",
    "RS256": "RSA", "RS384": "RSA", "RS512": "RSA", "PS256": "RSA", "PS384": "RSA", "PS512": "RSA",
    "ES256": "EC", "ES384": "EC", "ES512": "EC", "ES256K": "EC", "EdDSA": "OKP", "none": None,
}
ACCESS_TOKEN_TYPS = {"at+jwt", "application/at+jwt"}


@dataclass
class Notice:
    code: str
    detail: str = ""

    def as_dict(self) -> dict:
        return {"code": self.code, "detail": self.detail}


@dataclass
class ParsedToken:
    raw: str
    kind: str = "malformed"            # jws | jwe | malformed
    header: dict | None = None
    payload: dict | None = None
    signature: bytes | None = None
    signing_input: bytes | None = None
    header_segment: str = ""
    payload_segment: str = ""
    header_dups: list[str] = field(default_factory=list)
    payload_dups: list[str] = field(default_factory=list)
    notices: list[Notice] = field(default_factory=list)
    error: str | None = None            # 규칙 id (parse-…)
    error_detail: str = ""

    def notice_codes(self) -> set[str]:
        return {n.code for n in self.notices}

    def alg(self) -> str:
        return str(self.header.get("alg", "")) if isinstance(self.header, dict) else ""

    def typ(self) -> str:
        return str(self.header.get("typ", "")) if isinstance(self.header, dict) else ""

    def kid(self):
        return self.header.get("kid") if isinstance(self.header, dict) else None


def b64url_decode(segment: str) -> bytes:
    """패딩을 허용하지 않고 엄격하게 base64url 을 푼다."""
    if B64URL_RE.match(segment) is None:
        raise ValueError("base64url 이 아닌 문자")
    if len(segment) % 4 == 1:
        raise ValueError("길이가 base64url 이 될 수 없다 (4로 나눈 나머지 1)")
    padded = segment + "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise ValueError(str(exc)) from exc


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _DupJSONError(ValueError):
    pass


def _pairs_hook(dups: list[str]):
    def hook(pairs):
        seen = set()
        out = {}
        for key, value in pairs:
            if key in seen:
                dups.append(str(key))
            seen.add(key)
            out[key] = value  # 마지막 값이 이긴다 (Python json 과 같다)
        return out
    return hook


def _reject_constant(value: str):
    raise ValueError(f"JSON 에 없는 상수: {value}")


def _parse_json_object(data: bytes):
    """→ (obj, duplicates, had_trailing_whitespace)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"UTF-8 이 아니다: {exc}") from exc
    dups: list[str] = []
    obj = json.loads(text, object_pairs_hook=_pairs_hook(dups), parse_constant=_reject_constant)
    trailing = bool(text) and (text != text.rstrip())
    return obj, dups, trailing


def parse_token(text: str) -> ParsedToken:
    """JWT 문자열 하나를 읽는다. 실패해도 예외를 던지지 않고 error 규칙 id 로 남긴다."""
    tok = ParsedToken(raw=text or "")
    if text is None or not str(text).strip():
        tok.error = "parse-empty"
        tok.error_detail = "빈 문자열"
        return tok

    body = str(text)
    if body != body.strip():
        tok.notices.append(Notice("whitespace", "앞뒤 공백"))
    body = body.strip()
    match = BEARER_RE.match(body)
    if match:
        tok.notices.append(Notice("bearer_prefix", body[: match.end()].strip()))
        body = body[match.end():].strip()
    if any(ord(ch) > 127 for ch in body):
        tok.notices.append(Notice("non_ascii", "ASCII 밖의 문자"))
    if any(ch.isspace() for ch in body):
        tok.notices.append(Notice("whitespace", "토큰 안에 공백·줄바꿈"))
        body = "".join(body.split())
    if any(ord(ch) > 127 for ch in body):
        if "non_ascii" not in tok.notice_codes():
            tok.notices.append(Notice("non_ascii", "ASCII 밖의 문자"))

    parts = body.split(".")
    if len(parts) == 5:
        tok.kind = "jwe"
        return tok
    if len(parts) != 3:
        tok.error = "parse-token-format"
        tok.error_detail = f"점으로 나눈 칸이 {len(parts)}개 (3개여야 한다)"
        return tok

    h_seg, p_seg, s_seg = parts
    tok.header_segment, tok.payload_segment = h_seg, p_seg
    if len(h_seg) > SEGMENT_MAX or len(p_seg) > SEGMENT_MAX:
        tok.notices.append(Notice("segment_too_large", f"header {len(h_seg)}B · payload {len(p_seg)}B"))

    def decode_segment(name: str, seg: str):
        if seg == "":
            return None
        if "=" in seg:
            tok.notices.append(Notice("padding", f"{name} 칸에 '='"))
            seg = seg.rstrip("=")
        try:
            return b64url_decode(seg)
        except ValueError as exc:
            tok.error = "parse-b64url-invalid"
            tok.error_detail = f"{name}: {exc}"
            return None

    for name, seg in (("header", h_seg), ("payload", p_seg)):
        if seg == "":
            tok.error = "parse-token-format"
            tok.error_detail = f"{name} 칸이 비었다"
            return tok
        raw = decode_segment(name, seg)
        if tok.error:
            return tok
        try:
            obj, dups, trailing = _parse_json_object(raw)
        except ValueError as exc:
            tok.error = "parse-json-invalid"
            tok.error_detail = f"{name}: {exc}"
            return tok
        if not isinstance(obj, dict):
            tok.error = "parse-json-not-object"
            tok.error_detail = f"{name} 가 {type(obj).__name__}"
            return tok
        if trailing:
            tok.notices.append(Notice("whitespace", f"{name} JSON 뒤 공백"))
        if dups:
            (tok.header_dups if name == "header" else tok.payload_dups).extend(dups)
        if name == "header":
            tok.header = obj
        else:
            tok.payload = obj

    if s_seg == "":
        tok.notices.append(Notice("signature_empty", "signature 칸이 비었다"))
        tok.signature = b""
    else:
        if "=" in s_seg:
            tok.notices.append(Notice("padding", "signature 칸에 '='"))
            s_seg = s_seg.rstrip("=")
        try:
            tok.signature = b64url_decode(s_seg)
        except ValueError as exc:
            tok.error = "parse-b64url-invalid"
            tok.error_detail = f"signature: {exc}"
            return tok

    tok.kind = "jws"
    tok.signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    return tok


def guess_kind(parsed: ParsedToken) -> str:
    """토큰 종류 추정 — at+jwt → access_token, nonce 있으면 id_token, 아니면 token."""
    if parsed.kind != "jws" or not isinstance(parsed.header, dict):
        return "token"
    typ = str(parsed.header.get("typ", "")).lower()
    if typ in ACCESS_TOKEN_TYPS:
        return "access_token"
    payload = parsed.payload if isinstance(parsed.payload, dict) else {}
    if "nonce" in payload or "auth_time" in payload or "email" in payload:
        return "id_token"
    return "token"


def encode_token(header: dict, payload: dict, signer) -> str:
    """테스트·예제용 — `signer(signing_input: bytes) -> bytes` 로 JWS 를 만든다."""
    h = b64url_encode(json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    p = b64url_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signing_input = f"{h}.{p}".encode("ascii")
    return f"{h}.{p}.{b64url_encode(signer(signing_input))}"


def encode_unsigned(header: dict, payload: dict) -> str:
    h = b64url_encode(json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    p = b64url_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return f"{h}.{p}."


def raw_json(token: str, which: str = "header") -> str:
    """디코딩된 원문 JSON 문자열(중복 키·순서를 그대로 보여 주려고)."""
    parsed = parse_token(token)
    seg = parsed.header_segment if which == "header" else parsed.payload_segment
    if not seg:
        return ""
    try:
        return b64url_decode(seg.rstrip("=")).decode("utf-8", "replace")
    except ValueError:
        return ""
