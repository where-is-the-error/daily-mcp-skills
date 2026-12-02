"""텍스트에서 새어 나오기 쉬운 값을 찾는다 — 값은 보고서에 그대로 옮기지 않는다.

정규식은 '모양'만 본다. 진짜 주민등록번호인지, 검증번호가 맞는지는 판정하지 않는다.
그래서 결과에는 '주민등록번호 모양'이라고 적고, 걸린 자리(쪽·좌표)만 준다.
"""

from __future__ import annotations

import re

from .model import Char, PageFacts, Rect, SecretHit, mask, union

RRN = re.compile(r"\d{6}(?:\s?[-‐‑–]\s?|\s)\d{7}")
CARD = re.compile(r"(?:\d{4}[-\s]?){3}\d{4}")
PASSPORT = re.compile(r"\b[MSROD]\d{8}\b")
PHONE = re.compile(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}|0[2-6]\d?[-\s]\d{3,4}[-\s]\d{4}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]{2,}")
ACCOUNT = re.compile(r"\d{2,4}[-]\d{2,6}[-]\d{2,7}")

# 종류 → (이름, 무게). 무게는 규칙 두 개로 나뉜다.
KINDS: dict[str, tuple[str, str]] = {
    "rrn": ("주민등록번호 모양", "secret"),
    "card": ("카드번호 모양", "secret"),
    "passport": ("여권번호 모양", "secret"),
    "phone": ("전화번호", "contact"),
    "email": ("이메일 주소", "contact"),
    "account": ("계좌번호로 보이는 숫자", "contact"),
}

ORDER = ("rrn", "card", "passport", "phone", "email", "account")
PATTERNS = {"rrn": RRN, "card": CARD, "passport": PASSPORT,
            "phone": PHONE, "email": EMAIL, "account": ACCOUNT}


# 2026-01-01 같은 날짜는 계좌번호 모양과 똑같이 생겼다 — 숫자 사이 구분자까지 본다.
DATE_LIKE = re.compile(r"(?:\d{2,4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4})")


def _line_text(chars: list[Char]) -> str:
    return "".join(char.ch for char in chars)


def find_secrets(page: PageFacts) -> list[SecretHit]:
    per_kind: dict[str, list[tuple[str, tuple[Rect, ...]]]] = {}
    for line in page.lines:
        text = _line_text(line)
        if not text.strip():
            continue
        taken: list[tuple[int, int]] = []
        for kind in ORDER:
            for match in PATTERNS[kind].finditer(text):
                start, end = match.span()
                if any(start < t_end and end > t_start for t_start, t_end in taken):
                    continue
                value = match.group(0)
                if kind == "account" and DATE_LIKE.fullmatch(value.strip()):
                    continue  # 2026-01-01 같은 날짜를 계좌번호로 세지 않는다
                taken.append((start, end))
                rects = tuple(char.bbox for char in line[start:end])
                if not rects:
                    continue
                per_kind.setdefault(kind, []).append((match.group(0), rects))
    hits: list[SecretHit] = []
    for kind, found in per_kind.items():
        rects: list[Rect] = []
        for _value, boxes in found:
            rects.append(union(list(boxes)))
        hits.append(SecretHit(kind, page.number, len(found), mask(found[0][0]), tuple(rects)))
    return hits
