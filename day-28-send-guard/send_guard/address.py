"""주소 — 받는 사람·보내는 사람 주소가 쓸 만한가.

형식이 맞아도 반송되는 주소가 있다: 일회용 도메인, 오타 도메인, 역할 주소.
여기서는 **보내기 전에 알 수 있는 것**만 본다. 메일함이 있는지는 SMTP 로 물어봐야 안다.
"""

from __future__ import annotations

import email.utils
import re
from typing import Any

from .dns import Resolver, normalize
from .model import Report

LOCAL = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
DOMAIN = re.compile(r"^(?=.{1,253}$)(?!-)(?:[a-z0-9-]{1,63}(?<!-)\.)+[a-z]{2,63}$")

ROLE = {"info", "admin", "administrator", "support", "sales", "billing", "accounts", "noreply",
        "no-reply", "donotreply", "postmaster", "webmaster", "hostmaster", "abuse", "help",
        "contact", "cs", "marketing", "newsletter", "news", "hello", "team", "office"}

DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.net", "sharklasers.com", "10minutemail.com",
    "tempmail.com", "temp-mail.org", "throwawaymail.com", "yopmail.com", "trashmail.com",
    "getnada.com", "maildrop.cc", "dispostable.com", "mailnesia.com", "spamgourmet.com",
    "fakeinbox.com", "mintemail.com", "mohmal.com", "emailondeck.com", "burnermail.io",
    "mailcatch.com", "tempmailaddress.com", "discard.email", "inboxkitten.com", "relay.firefox.com",
}

TYPO = {
    "gmial.com": "gmail.com", "gamil.com": "gmail.com", "gmal.com": "gmail.com",
    "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gmai.com": "gmail.com",
    "hotmial.com": "hotmail.com", "hotmal.com": "hotmail.com", "outlok.com": "outlook.com",
    "outllook.com": "outlook.com", "yahooo.com": "yahoo.com", "yaho.com": "yahoo.com",
    "navr.com": "naver.com", "naver.co": "naver.com", "nvaer.com": "naver.com",
    "hanmal.net": "hanmail.net", "hanmail.co": "hanmail.net", "daum.ne": "daum.net",
    "daum.co": "daum.net", "kakao.co": "kakao.com", "nate.co": "nate.com",
}

POPULAR = {"gmail.com", "naver.com", "daum.net", "hanmail.net", "nate.com", "kakao.com",
           "outlook.com", "hotmail.com", "yahoo.com", "icloud.com"}


def distance_one(candidate: str, known: str) -> bool:
    """한 글자 지우기·바꾸기·더하기만 다른가(편집 거리 1)."""
    if candidate == known or abs(len(candidate) - len(known)) > 1:
        return False
    if len(candidate) == len(known):
        return sum(1 for a, b in zip(candidate, known) if a != b) == 1
    short, long = (candidate, known) if len(candidate) < len(known) else (known, candidate)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def split(value: str) -> list[tuple[str, str]]:
    return [(name, address) for name, address in email.utils.getaddresses([value]) if address]


def check(address: str) -> list[tuple[str, str]]:
    """(규칙, 설명) 목록 — 주소 하나."""
    problems: list[tuple[str, str]] = []
    address = address.strip()
    if address.count("@") != 1:
        problems.append(("addr-syntax", f"`@` 가 하나가 아니다: {address}"))
        return problems
    local, domain = address.rsplit("@", 1)
    if not local:
        problems.append(("addr-syntax", "로컬 파트가 비어 있다"))
    if not domain:
        problems.append(("addr-syntax", "도메인이 비어 있다"))
        return problems
    if not LOCAL.match(local) or local.startswith(".") or local.endswith("."):
        problems.append(("addr-syntax", f"로컬 파트에 쓸 수 없는 문자가 있다: {local}"))
    domain = domain.lower()
    ascii_domain = domain
    if domain.startswith("xn--") or ".xn--" in domain:
        problems.append(("addr-idn", f"punycode 도메인이다: {domain}"))
    try:
        domain.encode("ascii")
    except UnicodeEncodeError:
        problems.append(("addr-idn", f"ASCII 가 아닌 도메인이다: {domain}"))
        ascii_domain = ""
    if ascii_domain and not DOMAIN.match(ascii_domain):
        problems.append(("addr-syntax", f"도메인 형식이 틀렸다: {domain}"))
    if len(local) > 64 or len(address) > 254:
        problems.append(("addr-length", f"로컬 {len(local)}자 · 전체 {len(address)}자"))
    if local.lower() in ROLE:
        problems.append(("addr-role", f"역할 주소다: {local}@"))
    if ascii_domain in DISPOSABLE:
        problems.append(("addr-disposable", f"일회용 메일 도메인이다: {ascii_domain}"))
    if ascii_domain in TYPO:
        problems.append(("addr-typo", f"{ascii_domain} → {TYPO[ascii_domain]} 인 것 같다"))
    elif ascii_domain and ascii_domain not in POPULAR:
        for known in POPULAR:
            if distance_one(ascii_domain, known) and known.rsplit(".", 1)[-1] == ascii_domain.rsplit(".", 1)[-1]:
                problems.append(("addr-typo", f"{ascii_domain} 는 {known} 의 오타일 수 있다"))
                break
    return problems


def audit(value: str, resolver: Resolver | None = None, role: str = "recipient") -> Report:
    report = Report(subject=value, kind="address")
    pairs = split(value)
    if not pairs:
        report.add("addr-syntax", f"주소를 읽을 수 없다: {value}", value)
        return report
    report.facts["addresses"] = [address for _name, address in pairs]
    for _name, address in pairs:
        for rule, message in check(address):
            report.add(rule, message, address)
    return report


def summary(report: Report) -> str:
    return ", ".join(report.facts.get("addresses", [])) or "주소 없음"
