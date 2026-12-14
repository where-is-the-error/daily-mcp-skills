"""DKIM — 서명이 가리키는 키가 살아 있는가.

이 도구는 **서명을 검증하지 않는다.** 본문 정규화(canonicalization)까지 하려면 메일 원문을
그대로 다뤄야 하고, 그건 받는 쪽 일이다. 대신 서명이 가리키는 공개키가 있는지, 폐기됐는지,
몇 비트인지, 테스트 플래그가 켜져 있는지를 본다 — 서명 검증이 실패하는 흔한 이유들이다.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field
from typing import Any

from .dns import Resolver, normalize
from .model import Report

DEFAULT_SELECTORS = ["default", "google", "selector1", "selector2", "s1", "s2", "k1", "mail",
                     "dkim", "mandrill", "smtp"]


@dataclass
class Key:
    selector: str
    raw: str
    tags: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    cname: str = ""

    @property
    def ktype(self) -> str:
        return (self.tags.get("k") or "rsa").lower()

    @property
    def revoked(self) -> bool:
        return self.tags.get("p") == ""

    @property
    def testing(self) -> bool:
        return "y" in self.tags.get("t", "").lower()

    @property
    def bits(self) -> int:
        if self.revoked:
            return 0
        if self.ktype == "ed25519":
            return 256
        if self.ktype != "rsa":
            return 0
        try:
            der = _b64(self.tags.get("p", ""))
            modulus = _rsa_modulus(der)
        except (ValueError, binascii.Error):
            return 0
        return modulus.bit_length() if modulus else 0

    @property
    def valid(self) -> bool:
        return not self.errors


def _b64(value: str) -> bytes:
    cleaned = "".join(value.split())
    padding = "=" * (-len(cleaned) % 4)
    return base64.b64decode(cleaned + padding, validate=False)


def _der_length(data: bytes, offset: int) -> tuple[int, int]:
    first = data[offset]
    if first < 0x80:
        return first, offset + 1
    count = first & 0x7F
    length = int.from_bytes(data[offset + 1:offset + 1 + count], "big")
    return length, offset + 1 + count


def _rsa_modulus(der: bytes) -> int:
    """SubjectPublicKeyInfo 에서 RSA modulus(n)을 꺼낸다 — 길이를 세려고만 읽는다."""
    offset = 0
    tag, offset = der[offset], offset + 1
    if tag != 0x30:
        raise ValueError("SPKI SEQUENCE 가 아니다")
    _length, offset = _der_length(der, offset)
    tag, offset = der[offset], offset + 1
    if tag != 0x30:
        raise ValueError("AlgorithmIdentifier 가 아니다")
    alg_len, offset = _der_length(der, offset)
    offset += alg_len
    tag, offset = der[offset], offset + 1
    if tag != 0x03:
        raise ValueError("BIT STRING 이 아니다")
    _bit_len, offset = _der_length(der, offset)
    offset += 1  # unused bits
    tag, offset = der[offset], offset + 1
    if tag != 0x30:
        raise ValueError("RSAPublicKey 가 아니다")
    _rsa_len, offset = _der_length(der, offset)
    tag, offset = der[offset], offset + 1
    if tag != 0x02:
        raise ValueError("INTEGER 가 아니다")
    int_len, offset = _der_length(der, offset)
    return int.from_bytes(der[offset:offset + int_len], "big")


def parse_key(selector: str, record: str, cname: str = "") -> Key:
    key = Key(selector=selector, raw=" ".join(record.split()), cname=cname)
    parts = [part.strip() for part in key.raw.split(";") if part.strip()]
    if parts and parts[0].lower().startswith("v="):
        version = parts[0][2:].upper()
        if version != "DKIM1":
            key.errors.append(f"`v={version}` — v=DKIM1 이어야 한다")
        parts = parts[1:]
    for part in parts:
        if "=" not in part:
            key.errors.append(f"태그에 `=` 가 없다: `{part}`")
            continue
        name, value = part.split("=", 1)
        key.tags[name.strip().lower()] = value.strip()
    if "p" not in key.tags:
        key.errors.append("`p`(공개키) 태그가 없다")
    elif key.revoked:
        pass  # 폐기는 문법 오류가 아니다 — 따로 막는다
    else:
        try:
            _b64(key.tags["p"])
        except (binascii.Error, ValueError):
            key.errors.append("`p` 가 base64 가 아니다")
        if key.ktype == "rsa" and key.bits == 0 and not key.errors:
            key.errors.append("`p` 에서 RSA 키를 읽지 못했다")
    return key


def selector_record(selector: str, domain: str, resolver: Resolver) -> Key | None:
    name = f"{selector}._domainkey.{normalize(domain)}"
    cname = resolver.cname(name)
    if cname:
        values = [value for value in resolver.txt(cname) if value]
        if not values:
            return None
        return parse_key(selector, values[0], cname=cname)
    values = [value for value in resolver.txt(name) if value.lower().startswith(("v=dkim1", "k=", "p="))]
    if not values:
        return None
    return parse_key(selector, values[0])


# ------------------------------------------------------------------ 서명 헤더


@dataclass
class Signature:
    raw: str
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def domain(self) -> str:
        return normalize(self.tags.get("d", ""))

    @property
    def selector(self) -> str:
        return self.tags.get("s", "")

    @property
    def algorithm(self) -> str:
        return self.tags.get("a", "")

    @property
    def signed_headers(self) -> list[str]:
        return [part.strip().lower() for part in self.tags.get("h", "").split(":") if part.strip()]


def parse_signature(raw: str) -> Signature:
    tags: dict[str, str] = {}
    for part in raw.replace("\n", " ").replace("\r", " ").split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        tags[name.strip().lower()] = " ".join(value.split())
    return Signature(raw=" ".join(raw.split()), tags=tags)


# --------------------------------------------------------------------- 검사


def audit(domain: str, resolver: Resolver, selectors: list[str] | None = None,
          signatures: list[Signature] | None = None, from_domain: str = "") -> Report:
    domain = normalize(domain)
    signatures = signatures or []
    report = Report(subject=domain, kind="dkim")
    probes = list(dict.fromkeys((selectors or []) + DEFAULT_SELECTORS))
    keys: list[Key] = []
    for selector in probes:
        key = selector_record(selector, domain, resolver)
        if key is not None:
            keys.append(key)
    report.facts["probed"] = probes
    report.facts["selectors"] = [key.selector for key in keys]
    report.facts["keys"] = [
        {"selector": key.selector, "k": key.ktype, "bits": key.bits,
         "revoked": key.revoked, "testing": key.testing, "cname": key.cname,
         "errors": key.errors}
        for key in keys
    ]
    if not keys and not signatures:
        report.add("dkim-selector-missing", f"{len(probes)}개 셀렉터를 찾았지만 공개키가 없다",
                   "확인: " + ", ".join(probes[:6]) + ("…" if len(probes) > 6 else ""))
    for key in keys:
        where = f"{key.selector}._domainkey.{domain}"
        if key.cname:
            report.add("dkim-selector-cname", f"`{key.selector}` 셀렉터가 {key.cname} 로 위임됐다",
                       where)
        for error in key.errors:
            report.add("dkim-record-syntax", f"[{key.selector}] {error}", key.raw[:120])
        if key.revoked:
            report.add("dkim-key-revoked", f"[{key.selector}] `p=` 가 비어 있다 — 폐기된 키", where)
            continue
        if key.ktype == "rsa":
            bits = key.bits
            if 0 < bits < 1024:
                report.add("dkim-key-weak", f"[{key.selector}] RSA {bits}비트 — 1024비트 미만",
                           where)
            elif bits == 1024:
                report.add("dkim-key-1024", f"[{key.selector}] RSA 1024비트", where)
            report.facts.setdefault("bits", []).append((key.selector, bits))
        if key.testing:
            report.add("dkim-testing", f"[{key.selector}] `t=y` — 테스트 모드", key.raw[:80])
    if keys:
        report.add("dkim-key-type",
                   "공개키: " + " · ".join(f"{key.selector}={key.ktype} {key.bits}b" for key in keys),
                   " ".join(f"{key.selector}._domainkey.{domain}" for key in keys))
    for signature in signatures:
        label = f"{signature.domain}/{signature.selector}" if signature.domain else "서명"
        report.facts.setdefault("signatures", []).append(dict(signature.tags))
        if from_domain and signature.domain and normalize(from_domain) != signature.domain:
            from .dmarc import alignment_ok

            if not alignment_ok(from_domain, signature.domain, "r"):
                report.add("dkim-sig-domain-mismatch",
                           f"[{label}] d={signature.domain} 가 From {from_domain} 과 정렬되지 않는다",
                           signature.raw[:120])
        if signature.algorithm.endswith("sha1"):
            report.add("dkim-sig-sha1", f"[{label}] a={signature.algorithm}", signature.raw[:100])
        if "from" not in signature.signed_headers:
            report.add("dkim-sig-without-from", f"[{label}] h= 에 from 이 없다", signature.raw[:120])
    return report


def summary(report: Report) -> str:
    keys = report.facts.get("keys", [])
    if not keys:
        return "공개키 없음"
    return " · ".join(f"{key['selector']} {key['k']} {key['bits']}b" for key in keys)
