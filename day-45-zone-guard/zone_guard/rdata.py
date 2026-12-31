"""RDATA — 타입별 필드 해석과 정본 텍스트 (RFC 1035 + 흔히 쓰는 확장 타입).

각 파서는 (data dict, canonical_text, issues) 를 돌려준다.
issues 는 (rule_id, detail) 목록 — 문법 수준 문제만 여기서 낸다(의미 규칙은 lint.py).
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import re
from dataclasses import dataclass, field

from . import names

from .types_data import TYPE_CODES  # IANA RDATA Type 번호표 (types_data.py)

TYPE_NAMES: dict[int, str] = {v: k for k, v in TYPE_CODES.items() if k != "SPF" or True}

TYPE_TOKEN = re.compile(r"^TYPE(\d+)$")


def canonical_type(token: str) -> str | None:
    """타입 토큰 → 정본 대문자 타입 이름. 모르면 None."""
    up = token.upper()
    if up in TYPE_CODES:
        return up
    m = TYPE_TOKEN.match(up)
    if m:
        num = int(m.group(1))
        if 0 <= num <= 65535:
            return f"TYPE{num}"
    return None


def type_number(rtype: str) -> int:
    if rtype in TYPE_CODES:
        return TYPE_CODES[rtype]
    m = TYPE_TOKEN.match(rtype)
    if m:
        return int(m.group(1))
    return 0


# 판정 규칙이 있는 타입 (나머지는 '구조만 읽음')
CHECKED_TYPES = {
    "SOA", "NS", "A", "AAAA", "CNAME", "MX", "TXT", "PTR", "SRV", "CAA", "DNAME",
    "DS", "CDS", "DNSKEY", "CDNSKEY", "RRSIG", "NSEC", "NSEC3", "NSEC3PARAM",
    "ZONEMD", "TLSA", "SSHFP", "SPF",
}

NAME_TYPES = {"NS", "CNAME", "PTR", "DNAME"}
INT32_MAX = 2**32 - 1


@dataclass
class RdataResult:
    data: dict = field(default_factory=dict)
    text: str = ""
    issues: list[tuple[str, str]] = field(default_factory=list)
    checked: bool = True
    ok: bool = True
    name_tokens: list[str] = field(default_factory=list)


# RDATA 안에서 도메인 이름이 들어가는 자리 (토큰 인덱스)
NAME_TOKEN_INDEX = {
    "NS": [0], "CNAME": [0], "PTR": [0], "DNAME": [0], "MX": [1], "SRV": [3],
    "SOA": [0, 1], "RRSIG": [7], "NSEC": [0],
}


def _num(text: str, lo: int, hi: int) -> tuple[int | None, str | None]:
    if not re.fullmatch(r"[+-]?\d+", text):
        return None, f"'{text}' 는 정수가 아니다"
    value = int(text)
    if value < lo or value > hi:
        return None, f"{value} 가 범위 {lo}~{hi} 밖이다"
    return value, None


ALG_NUMBERS = {
    "RSAMD5": 1, "DH": 2, "DSA": 3, "RSASHA1": 5, "DSA-NSEC3-SHA1": 6,
    "RSASHA1-NSEC3-SHA1": 7, "RSASHA256": 8, "RSASHA512": 10, "ECC-GOST": 12,
    "ECDSAP256SHA256": 13, "ECDSAP384SHA384": 14, "ED25519": 15, "ED448": 16,
    "SM2SM3": 17, "ECC-GOST12": 23, "INDIRECT": 252, "PRIVATEDNS": 253, "PRIVATEOID": 254,
}
DIGEST_TYPE_NUMBERS = {"SHA-1": 1, "SHA-256": 2, "GOST": 3, "SHA-384": 4}


def _alg_value(text: str) -> tuple[int | None, str | None]:
    """알고리즘 번호 또는 니모닉(RSASHA256 등)."""
    if re.fullmatch(r"\d+", text):
        return _num(text, 0, 255)
    num = ALG_NUMBERS.get(text.upper())
    if num is None:
        return None, f"'{text}' 는 알고리즘 번호도 니모닉도 아니다"
    return num, None


def _digest_type_value(text: str) -> tuple[int | None, str | None]:
    if re.fullmatch(r"\d+", text):
        return _num(text, 0, 255)
    num = DIGEST_TYPE_NUMBERS.get(text.upper())
    if num is None:
        return None, f"'{text}' 는 digest type 번호도 니모닉도 아니다"
    return num, None


def parse_ttl_value(text: str) -> int | None:
    """TTL 표기(3600 · 1h · 1w2d · 4H) → 초. 아니면 None."""
    if re.fullmatch(r"\d+", text):
        return int(text)
    if not re.fullmatch(r"(?:\d+[wdhmsWDHMS])+", text):
        return None
    total = 0
    for amount, unit in re.findall(r"(\d+)([wdhmsWDHMS])", text):
        total += int(amount) * {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}[unit.lower()]
    return total


def quote_bytes(raw: bytes) -> str:
    """바이트를 마스터 파일 문자열 표기로 — 출력 가능 문자만 그대로, 나머지는 \\DDD."""
    out = []
    for b in raw:
        ch = chr(b)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif 32 <= b <= 126:
            out.append(ch)
        else:
            out.append(f"\\{b:03d}")
    return '"' + "".join(out) + '"'


def quote_string(text: str) -> str:
    return quote_bytes(text.encode("utf-8"))


def _b64_ok(text: str) -> bool:
    compact = "".join(text.split())
    if not compact or len(compact) % 4 != 0:
        return False
    try:
        base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def _hex_ok(text: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-fA-F]+", text)) and len(text) % 2 == 0


def _arity(tokens, counts, rtype: str) -> tuple[str, str] | None:
    allowed = counts if isinstance(counts, (set, tuple, list)) else {counts}
    if len(tokens) not in allowed:
        return ("syntax-rdata-arity", f"{rtype}: 필드 {len(tokens)}개 (기대 {sorted(allowed)})")
    return None


def _names_in(tokens, origin: str, out: list) -> None:
    out.append((tokens, origin))


def _resolve(tok_text: str, origin: str | None) -> tuple[str | None, str | None]:
    try:
        return names.to_absolute(tok_text, origin), None
    except names.NameError_ as exc:
        return None, str(exc)


# --------------------------------------------------------------------------- 타입별


def _parse_soa(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 7, "SOA")):
        res.issues.append(err); res.ok = False; return
    mname, e1 = _resolve(t[0], origin)
    rname, e2 = _resolve(t[1], origin)
    if e1 or e2:
        res.issues.append(("syntax-owner-name-invalid", f"SOA 이름: {e1 or e2}")); res.ok = False; return
    nums = []
    for i, label in enumerate(("serial", "refresh", "retry", "expire", "minimum")):
        raw = t[2 + i]
        value = parse_ttl_value(raw) if i >= 1 else (int(raw) if re.fullmatch(r"\d+", raw) else None)
        if value is None:
            res.issues.append(("syntax-number-invalid", f"SOA {label}: '{raw}'"))
            res.ok = False
            value = 0
        elif value > INT32_MAX:
            res.issues.append(("syntax-number-invalid", f"SOA {label}: {value} > 2^32-1"))
            res.ok = False
        nums.append(value)
    res.data.update({"mname": mname, "rname": rname, "serial": nums[0], "refresh": nums[1],
                     "retry": nums[2], "expire": nums[3], "minimum": nums[4]})
    res.text = f"{mname} {rname} {nums[0]} {nums[1]} {nums[2]} {nums[3]} {nums[4]}"


def _parse_single_name(t, origin, res: RdataResult, rtype: str, key: str) -> None:
    if (err := _arity(t, 1, rtype)):
        res.issues.append(err); res.ok = False; return
    target, e = _resolve(t[0], origin)
    if e:
        res.issues.append(("syntax-owner-name-invalid", f"{rtype}: {e}")); res.ok = False; return
    res.data[key] = target
    res.text = target


def _parse_a(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 1, "A")):
        res.issues.append(err); res.ok = False; return
    res.data["ip"] = t[0]
    res.text = t[0]


def _parse_aaaa(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 1, "AAAA")):
        res.issues.append(err); res.ok = False; return
    res.data["ip"] = t[0]
    res.text = t[0]


def _parse_mx(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 2, "MX")):
        res.issues.append(err); res.ok = False; return
    pref, ne = _num(t[0], 0, 65535)
    if ne:
        res.issues.append(("syntax-number-invalid", f"MX preference: {ne}")); res.ok = False; pref = 0
    exchange, e = _resolve(t[1], origin)
    if e:
        res.issues.append(("syntax-owner-name-invalid", f"MX: {e}")); res.ok = False; return
    res.data.update({"pref": pref, "exchange": exchange})
    res.text = f"{pref} {exchange}"


def _parse_txt(t, origin, res: RdataResult, rtype: str = "TXT") -> None:
    if not t:
        res.issues.append(("syntax-rdata-arity", f"{rtype}: 문자열 0개")); res.ok = False; return
    raw = [names.decode_label(x) for x in t]
    strings = []
    for b in raw:
        try:
            strings.append(b.decode("utf-8"))
        except UnicodeDecodeError:
            strings.append(b.decode("latin-1"))
    res.data["strings"] = strings
    res.data["lengths"] = [len(b) for b in raw]
    res.text = " ".join(quote_bytes(b) for b in raw)


def _parse_srv(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 4, "SRV")):
        res.issues.append(err); res.ok = False; return
    nums = []
    for label, raw in zip(("priority", "weight", "port"), t[:3]):
        value, ne = _num(raw, 0, 65535)
        if ne:
            res.issues.append(("syntax-number-invalid", f"SRV {label}: {ne}")); res.ok = False; value = 0
        nums.append(value)
    target, e = _resolve(t[3], origin)
    if e:
        res.issues.append(("syntax-owner-name-invalid", f"SRV: {e}")); res.ok = False; return
    res.data.update({"priority": nums[0], "weight": nums[1], "port": nums[2], "target": target})
    res.text = f"{nums[0]} {nums[1]} {nums[2]} {target}"


def _parse_caa(t, origin, res: RdataResult, quoted: list[bool]) -> None:
    if (err := _arity(t, 3, "CAA")):
        res.issues.append(err); res.ok = False; return
    flags, ne = _num(t[0], 0, 255)
    if ne:
        res.issues.append(("syntax-number-invalid", f"CAA flags: {ne}")); res.ok = False; flags = 0
    tag = t[1]
    value_bytes = names.decode_label(t[2])
    try:
        value = value_bytes.decode("utf-8")
    except UnicodeDecodeError:
        value = value_bytes.decode("latin-1")
    res.data.update({"flags": flags, "tag": tag, "value": value, "value_bytes": value_bytes,
                     "value_quoted": quoted[2] if len(quoted) > 2 else False})
    res.text = f"{flags} {tag} {quote_bytes(value_bytes)}"


def _parse_ds(t, origin, res: RdataResult, rtype: str = "DS") -> None:
    if len(t) < 4:
        res.issues.append(("syntax-rdata-arity", f"{rtype}: 필드 {len(t)}개 (>=4)")); res.ok = False; return
    key_tag, ne1 = _num(t[0], 0, 65535)
    alg, ne2 = _alg_value(t[1])
    dtype, ne3 = _digest_type_value(t[2])
    for ne in (ne1, ne2, ne3):
        if ne:
            res.issues.append(("syntax-number-invalid", f"{rtype}: {ne}")); res.ok = False
    digest = "".join("".join(t[3:]).split())
    res.data.update({"key_tag": key_tag or 0, "alg": alg or 0, "digest_type": dtype or 0,
                     "digest": digest})
    res.text = f"{key_tag or 0} {alg or 0} {dtype or 0} {digest}"


def _parse_dnskey(t, origin, res: RdataResult, rtype: str = "DNSKEY") -> None:
    if len(t) < 4:
        res.issues.append(("syntax-rdata-arity", f"{rtype}: 필드 {len(t)}개 (>=4)")); res.ok = False; return
    flags, ne1 = _num(t[0], 0, 65535)
    proto, ne2 = _num(t[1], 0, 255)
    alg, ne3 = _alg_value(t[2])
    for ne in (ne1, ne2, ne3):
        if ne:
            res.issues.append(("syntax-number-invalid", f"{rtype}: {ne}")); res.ok = False
    key = "".join(t[3:])
    res.data.update({"flags": flags or 0, "protocol": proto or 0, "alg": alg or 0, "key": key})
    res.text = f"{flags or 0} {proto or 0} {alg or 0} {key}"


def _parse_rrsig(t, origin, res: RdataResult) -> None:
    if len(t) < 9:
        res.issues.append(("syntax-rdata-arity", f"RRSIG: 필드 {len(t)}개 (>=9)")); res.ok = False; return
    covered = canonical_type(t[0])
    if covered is None:
        res.issues.append(("syntax-type-unknown", f"RRSIG type covered: '{t[0]}'")); res.ok = False; covered = t[0].upper()
    alg, ne1 = _alg_value(t[1])
    labels, ne2 = _num(t[2], 0, 255)
    for ne in (ne1, ne2):
        if ne:
            res.issues.append(("syntax-number-invalid", f"RRSIG: {ne}")); res.ok = False
    orig_ttl = parse_ttl_value(t[3])
    if orig_ttl is None:
        res.issues.append(("syntax-number-invalid", f"RRSIG original TTL: '{t[3]}'")); res.ok = False; orig_ttl = 0
    elif orig_ttl > INT32_MAX:
        res.issues.append(("syntax-number-invalid", f"RRSIG original TTL {orig_ttl} > 2^32-1")); res.ok = False
    expiration, inception = t[4], t[5]
    key_tag, ne3 = _num(t[6], 0, 65535)
    if ne3:
        res.issues.append(("syntax-number-invalid", f"RRSIG key tag: {ne3}")); res.ok = False
    signer, e = _resolve(t[7], origin)
    if e:
        res.issues.append(("syntax-owner-name-invalid", f"RRSIG signer: {e}")); res.ok = False; return
    signature = "".join(t[8:])
    res.data.update({"type_covered": covered, "alg": alg or 0, "labels": labels or 0,
                     "orig_ttl": orig_ttl, "expiration": expiration, "inception": inception,
                     "key_tag": key_tag or 0, "signer": signer, "signature": signature})
    res.text = (f"{covered} {alg or 0} {labels or 0} {orig_ttl} {expiration} {inception} "
                f"{key_tag or 0} {signer} {signature}")


def _parse_type_bitmap(tokens: list[str]) -> tuple[list[str], list[str]]:
    out, bad = [], []
    for tok in tokens:
        ct = canonical_type(tok)
        if ct is None:
            bad.append(tok)
        else:
            out.append(ct)
    return out, bad


def _parse_nsec(t, origin, res: RdataResult) -> None:
    if len(t) < 2:
        res.issues.append(("syntax-rdata-arity", f"NSEC: 필드 {len(t)}개 (>=2)")); res.ok = False; return
    nxt, e = _resolve(t[0], origin)
    if e:
        res.issues.append(("syntax-owner-name-invalid", f"NSEC: {e}")); res.ok = False; return
    types, bad = _parse_type_bitmap(t[1:])
    for b in bad:
        res.issues.append(("syntax-type-unknown", f"NSEC type bitmap: '{b}'"))
    res.data.update({"next": nxt, "types": types})
    res.text = " ".join([nxt] + types)


def _parse_nsec3param(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 4, "NSEC3PARAM")):
        res.issues.append(err); res.ok = False; return
    halg, ne1 = _num(t[0], 0, 255)
    flags, ne2 = _num(t[1], 0, 255)
    iters, ne3 = _num(t[2], 0, 65535)
    for ne in (ne1, ne2, ne3):
        if ne:
            res.issues.append(("syntax-number-invalid", f"NSEC3PARAM: {ne}")); res.ok = False
    salt = t[3]
    res.data.update({"hash_alg": halg or 0, "flags": flags or 0, "iterations": iters or 0, "salt": salt})
    res.text = f"{halg or 0} {flags or 0} {iters or 0} {salt}"


def _parse_nsec3(t, origin, res: RdataResult) -> None:
    if len(t) < 5:
        res.issues.append(("syntax-rdata-arity", f"NSEC3: 필드 {len(t)}개 (>=5)")); res.ok = False; return
    halg, ne1 = _num(t[0], 0, 255)
    flags, ne2 = _num(t[1], 0, 255)
    iters, ne3 = _num(t[2], 0, 65535)
    for ne in (ne1, ne2, ne3):
        if ne:
            res.issues.append(("syntax-number-invalid", f"NSEC3: {ne}")); res.ok = False
    salt, nxt = t[3], t[4]
    types, bad = _parse_type_bitmap(t[5:])
    for b in bad:
        res.issues.append(("syntax-type-unknown", f"NSEC3 type bitmap: '{b}'"))
    res.data.update({"hash_alg": halg or 0, "flags": flags or 0, "iterations": iters or 0,
                     "salt": salt, "next_hashed": nxt, "types": types})
    res.text = " ".join([str(halg or 0), str(flags or 0), str(iters or 0), salt, nxt] + types)


def _parse_zonemd(t, origin, res: RdataResult) -> None:
    if len(t) < 4:
        res.issues.append(("syntax-rdata-arity", f"ZONEMD: 필드 {len(t)}개 (>=4)")); res.ok = False; return
    serial, ne1 = _num(t[0], 0, INT32_MAX)
    scheme, ne2 = _num(t[1], 0, 255)
    halg, ne3 = _num(t[2], 0, 255)
    for ne in (ne1, ne2, ne3):
        if ne:
            res.issues.append(("syntax-number-invalid", f"ZONEMD: {ne}")); res.ok = False
    digest = "".join("".join(t[3:]).split())
    res.data.update({"serial": serial or 0, "scheme": scheme or 0, "hash_alg": halg or 0, "digest": digest})
    res.text = f"{serial or 0} {scheme or 0} {halg or 0} {digest}"


def _parse_tlsa(t, origin, res: RdataResult, rtype: str = "TLSA") -> None:
    if len(t) < 4:
        res.issues.append(("syntax-rdata-arity", f"{rtype}: 필드 {len(t)}개 (>=4)")); res.ok = False; return
    nums = []
    for label, raw in zip(("usage", "selector", "matching"), t[:3]):
        value, ne = _num(raw, 0, 255)
        if ne:
            res.issues.append(("syntax-number-invalid", f"{rtype} {label}: {ne}")); res.ok = False; value = 0
        nums.append(value)
    data_hex = "".join(t[3:])
    res.data.update({"usage": nums[0], "selector": nums[1], "matching": nums[2], "cert": data_hex})
    res.text = f"{nums[0]} {nums[1]} {nums[2]} {data_hex}"


def _parse_sshfp(t, origin, res: RdataResult) -> None:
    if (err := _arity(t, 3, "SSHFP")):
        res.issues.append(err); res.ok = False; return
    alg, ne1 = _num(t[0], 0, 255)
    fpt, ne2 = _num(t[1], 0, 255)
    for ne in (ne1, ne2):
        if ne:
            res.issues.append(("syntax-number-invalid", f"SSHFP: {ne}")); res.ok = False
    fp = "".join(t[2].split())
    res.data.update({"alg": alg or 0, "fp_type": fpt or 0, "fingerprint": fp})
    res.text = f"{alg or 0} {fpt or 0} {fp}"


def _parse_unchecked(t, origin, res: RdataResult, rtype: str, text: str) -> None:
    res.checked = False
    res.text = text
    res.data["raw"] = text


def parse_rdata(rtype: str, tokens: list[str], origin: str | None,
                quoted: list[bool] | None = None) -> RdataResult:
    """타입에 맞게 RDATA 를 읽는다. tokens 는 이스케이프가 살아 있는 원문 토큰."""
    res = RdataResult()
    quoted = quoted or [False] * len(tokens)
    rtype = rtype.upper()
    res.name_tokens = [tokens[i] for i in NAME_TOKEN_INDEX.get(rtype, []) if i < len(tokens)]
    if rtype in ("SOA",):
        _parse_soa(tokens, origin, res)
    elif rtype in NAME_TYPES:
        _parse_single_name(tokens, origin, res, rtype, "target")
    elif rtype == "A":
        _parse_a(tokens, origin, res)
    elif rtype == "AAAA":
        _parse_aaaa(tokens, origin, res)
    elif rtype == "MX":
        _parse_mx(tokens, origin, res)
    elif rtype == "TXT":
        _parse_txt(tokens, origin, res, "TXT")
    elif rtype == "SPF":
        _parse_txt(tokens, origin, res, "SPF")
    elif rtype == "SRV":
        _parse_srv(tokens, origin, res)
    elif rtype == "CAA":
        _parse_caa(tokens, origin, res, quoted)
    elif rtype == "DS":
        _parse_ds(tokens, origin, res, "DS")
    elif rtype == "CDS":
        _parse_ds(tokens, origin, res, "CDS")
    elif rtype == "DNSKEY":
        _parse_dnskey(tokens, origin, res, "DNSKEY")
    elif rtype == "CDNSKEY":
        _parse_dnskey(tokens, origin, res, "CDNSKEY")
    elif rtype == "RRSIG":
        _parse_rrsig(tokens, origin, res)
    elif rtype == "NSEC":
        _parse_nsec(tokens, origin, res)
    elif rtype == "NSEC3":
        _parse_nsec3(tokens, origin, res)
    elif rtype == "NSEC3PARAM":
        _parse_nsec3param(tokens, origin, res)
    elif rtype == "ZONEMD":
        _parse_zonemd(tokens, origin, res)
    elif rtype in ("TLSA", "SMIMEA"):
        _parse_tlsa(tokens, origin, res, rtype)
    elif rtype == "SSHFP":
        _parse_sshfp(tokens, origin, res)
    else:
        res.checked = False
        res.data["raw"] = " ".join(tokens)
        res.text = " ".join(quote_string(x) if q else x for x, q in zip(tokens, quoted))
        if not tokens and rtype != "APL":
            res.issues.append(("syntax-rdata-arity", f"{rtype}: RDATA 0개"))
            res.ok = False
        if rtype not in CHECKED_TYPES and not (rtype in TYPE_CODES or TYPE_TOKEN.match(rtype)):
            res.issues.append(("syntax-type-unknown", f"'{rtype}'"))
            res.ok = False
    return res
