"""변형 도메인 — 이 도메인을 사칭할 수 있는가.

한 글자 빼기·바꾸기·다른 TLD 는 사칭의 기본 수법이다(dnstwist 의 아이디어).
여기서는 **등록되어 있고 메일을 받는** 변형 중 DMARC 로 막지 못하는 것을 찾는다 —
그 도메인에서 내 이름으로 메일을 보낼 수 있다는 뜻이기 때문이다.
"""

from __future__ import annotations

import string
from dataclasses import dataclass, field
from typing import Iterable

from .dns import Resolver, normalize
from .model import Report

TLDS = ("com", "net", "org", "co", "io", "kr", "co.kr", "shop", "store", "site", "online", "app",
        "dev", "info", "biz", "xyz")
HOMOGLYPHS = {
    "a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у", "i": "і",
    "s": "ѕ", "j": "ј", "h": "һ", "r": "г", "t": "т", "n": "ո", "l": "ӏ", "d": "ԁ",
    "b": "Ь", "k": "к", "m": "м", "u": "ս",
}
FUZZERS = ("omission", "transposition", "addition", "homoglyph", "bitsquatting", "hyphenation",
           "tld", "vowel")


@dataclass
class Permutation:
    name: str
    kinds: set[str] = field(default_factory=set)


def _split(domain: str) -> tuple[str, str]:
    domain = normalize(domain)
    sld, _, tld = domain.rpartition(".")
    return sld, tld


def permutations(domain: str, fuzzers: Iterable[str] | None = None,
                 limit: int = 60) -> dict[str, Permutation]:
    """만들 수 있는 변형 이름들 — 결정적 순서로 자른다."""
    active = set(fuzzers or FUZZERS)
    sld, tld = _split(domain)
    out: dict[str, Permutation] = {}

    def add(name: str, kind: str) -> None:
        name = normalize(name)
        if not name or name == normalize(domain) or len(name) > 253:
            return
        out.setdefault(name, Permutation(name)).kinds.add(kind)

    letters = string.ascii_lowercase + string.digits
    if "omission" in active:
        for index in range(len(sld)):
            add(f"{sld[:index]}{sld[index + 1:]}.{tld}", "omission")
    if "transposition" in active:
        for index in range(len(sld) - 1):
            add(f"{sld[:index]}{sld[index + 1]}{sld[index]}{sld[index + 2:]}.{tld}",
                "transposition")
    if "addition" in active:
        for index in range(len(sld) + 1):
            for char in "abcdefghijklmnopqrstuvwxyz0123456789":
                add(f"{sld[:index]}{char}{sld[index:]}.{tld}", "addition")
    if "homoglyph" in active:
        for index, char in enumerate(sld):
            twin = HOMOGLYPHS.get(char)
            if twin:
                add(f"{sld[:index]}{twin}{sld[index + 1:]}.{tld}", "homoglyph")
    if "bitsquatting" in active:
        for index, char in enumerate(sld):
            code = ord(char)
            for bit in range(4):
                flipped = chr(code ^ (1 << bit))
                if flipped.isalnum() and flipped != char:
                    add(f"{sld[:index]}{flipped}{sld[index + 1:]}.{tld}", "bitsquatting")
    if "hyphenation" in active:
        for index in range(1, len(sld)):
            add(f"{sld[:index]}-{sld[index:]}.{tld}", "hyphenation")
    if "tld" in active:
        for other in TLDS:
            add(f"{sld}.{other}", "tld")
    if "vowel" in active:
        for index, char in enumerate(sld):
            if char in "aeiou":
                for other in "aeiou":
                    if other != char:
                        add(f"{sld[:index]}{other}{sld[index + 1:]}.{tld}", "vowel")

    ordered = sorted(out.values(), key=lambda item: (sorted(item.kinds)[0], item.name))
    return {item.name: item for item in ordered[:limit]}


def _policy(name: str, resolver: Resolver) -> str:
    records = resolver.txt(f"_dmarc.{name}")
    if not records:
        return ""
    for part in records[0].split(";"):
        part = part.strip().lower()
        if part.startswith("p="):
            return part[2:].strip()
    return ""


def audit(domain: str, resolver: Resolver, fuzzers: Iterable[str] | None = None,
          max_probe: int = 40, findings_limit: int = 4) -> Report:
    domain = normalize(domain)
    report = Report(subject=domain, kind="lookalike")
    made = permutations(domain, fuzzers=fuzzers, limit=max_probe)
    registered: list[tuple[str, set[str]]] = []
    unprotected: list[tuple[str, str]] = []
    for name, item in made.items():
        if not (resolver.addresses(name) or resolver.mx(name)):
            continue
        registered.append((name, item.kinds))
        if resolver.mx(name):
            policy = _policy(name, resolver)
            if policy not in ("quarantine", "reject"):
                unprotected.append((name, policy))
    report.facts.update({
        "permutations": len(made),
        "registered": [name for name, _kinds in registered],
        "unprotected": [{"name": name, "policy": policy} for name, policy in unprotected],
    })
    if not registered:
        report.add("look-none", f"만든 변형 {len(made)}개 중 등록된 것이 없다",
                   "fuzzers: " + ", ".join(sorted({kind for item in made.values()
                                                   for kind in item.kinds})))
        return report
    for name, kinds in registered[:findings_limit]:
        report.add("look-registered", f"{name} 가 등록되어 있다 ({', '.join(sorted(kinds))})", name)
    for name, policy in unprotected[:findings_limit]:
        state = f"`p={policy}`" if policy else "DMARC 레코드가 없다"
        report.add("look-unprotected", f"{name} 는 메일을 받는데 {state} — 사칭할 수 있다",
                   f"_dmarc.{name}: {policy or '없음'}")
    for name, kinds in registered:
        if "homoglyph" in kinds:
            report.add("look-homoglyph", f"동형 문자 변형 {name} 가 등록되어 있다", name)
    return report


def summary(report: Report) -> str:
    facts = report.facts
    return (f"변형 {facts.get('permutations', 0)}개 · 등록 {len(facts.get('registered', []))} · "
            f"인증 없음 {len(facts.get('unprotected', []))}")
