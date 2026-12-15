"""개인정보 — 본문·메모·파일 이름에서 형태만 찾는다.

값은 남기지 않는다. 보고서에는 **가린 값**(앞 2~3자 + `***`)과 개수만 쓴다.
찾는 것은 형태이지 사람이 아니다 — 이름·주소의 의미는 판정하지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

RRN = re.compile(r"(?<!\d)\d{6}[-\s]?[1-8]\d{6}(?!\d)")
PHONE = re.compile(r"(?<!\d)01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)")
LANDLINE = re.compile(r"(?<!\d)0(?:2|[3-6][1-5]|70)[-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]{2,}")
ACCOUNT = re.compile(r"(?<!\d)\d{3}[-\s]\d{2,6}[-\s]\d{4,8}(?!\d)")
ROAD_ADDRESS = re.compile(
    r"[\uac00-\ud7a3]{2,}(?:로|길)\s*\d{1,4}(?:-\d{1,4})?(?:\s*\([\uac00-\ud7a3]+\))?"
    r"|\uc11c\uc6b8\uc2dc[\uac00-\ud7a3\s]{2,}"
)

KIND_TITLE = {
    "rrn": "주민등록번호",
    "phone": "휴대폰 번호",
    "landline": "유선 번호",
    "email": "이메일",
    "account": "계좌번호 형태",
    "address": "도로명 주소",
}


@dataclass(frozen=True)
class Hit:
    kind: str
    value: str

    @property
    def masked(self) -> str:
        return mask(self.value, self.kind)


def mask(value: str, kind: str = "") -> str:
    """앞자리만 남기고 가린다 — 형태는 보이되 값은 남기지 않는다."""
    text = value.strip()
    if kind == "email":
        local, _, domain = text.partition("@")
        head = local[:2] if len(local) > 2 else local[:1]
        return f"{head}***@{domain}"
    if kind == "address":
        return text[:6] + "***" if len(text) > 6 else text + "***"
    digits = [index for index, ch in enumerate(text) if ch.isdigit()]
    if not digits:
        return text[:2] + "***"
    cut = digits[min(2, len(digits) - 1)]
    return text[: cut + 1] + "***"


def hits(text: str) -> list[Hit]:
    """한 덩어리 글자에서 개인정보 형태를 찾는다. 겹치는 것은 우선순위로 한 번만."""
    found: list[Hit] = []
    taken: list[tuple[int, int]] = []

    def free(span: tuple[int, int]) -> bool:
        return all(span[1] <= a or span[0] >= b for a, b in taken)

    for kind, pattern in (("rrn", RRN), ("phone", PHONE), ("landline", LANDLINE),
                          ("email", EMAIL), ("account", ACCOUNT), ("address", ROAD_ADDRESS)):
        for match in pattern.finditer(text):
            span = match.span()
            if not free(span):
                continue
            taken.append(span)
            found.append(Hit(kind, match.group(0)))
    return found


def counts(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for hit in hits(text):
        out[hit.kind] = out.get(hit.kind, 0) + 1
    return out


def filename_hits(name: str) -> list[Hit]:
    """파일 이름에서 — 이름 자체에 숫자·메일이 들어간 경우."""
    stem = name.rsplit(".", 1)[0]
    return [hit for hit in hits(stem) if hit.kind in ("phone", "rrn", "email", "landline")]


def report(package, text: str | None = None):
    """본문 전체에서 개인정보를 센다 — 값은 가려서만 남긴다."""
    from . import rules
    from .ooxml import visible_text

    found = []
    body = visible_text(package) if text is None else text
    body_hits = hits(body)
    by_kind: dict[str, list[Hit]] = {}
    for hit in body_hits:
        by_kind.setdefault(hit.kind, []).append(hit)
    subject = package.path.name
    rule_for = {
        "rrn": "pii-rrn",
        "phone": "pii-phone",
        "landline": "pii-phone",
        "email": "pii-email",
        "account": "pii-account",
        "address": "pii-address",
    }
    merged: dict[str, int] = {}
    samples: dict[str, list[str]] = {}
    titles: dict[str, str] = {}
    for kind, items in by_kind.items():
        rule = rule_for[kind]
        merged[rule] = merged.get(rule, 0) + len(items)
        samples.setdefault(rule, []).extend(hit.masked for hit in items[:2])
        titles.setdefault(rule, KIND_TITLE[kind])
    for rule, count in merged.items():
        found.append(rules.finding(rule, subject, f"{titles.get(rule, '')} {count}개",
                                   " / ".join(samples.get(rule, [])[:2])))
    name_hits = filename_hits(package.path.name)
    if name_hits:
        found.append(rules.finding(
            "pii-filename", subject, f"파일 이름에 {len(name_hits)}개",
            " / ".join(hit.masked for hit in name_hits[:2]),
        ))
    return found, {kind: len(items) for kind, items in by_kind.items()}
