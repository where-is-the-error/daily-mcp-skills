"""문자 집합(CharSet) — 정규식이 실제로 받아 주는 코드 포인트 구간.

정규식 엔진은 문자 하나를 '집합'으로 본다. `\\d`, `[a-z]`, `.` 는 모두 집합이고,
백트래킹 폭발 여부는 **두 집합이 겹치는가**로 갈린다. 그래서 구간 집합 하나로
전부 표현하고, 겹침·포함·여집합을 구간 연산으로 계산한다.

유니코드 범주(`\\d` = Nd, `\\w` = alnum + `_`, `\\s` = isspace)는 BMP(0~0xFFFF)를
한 번 훑어 구간으로 만든다. BMP 밖(보충면) 문자는 세지 않는다 — README '한계'.
"""

from __future__ import annotations

import sys
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Iterator

MAX_CP = 0x10FFFF
BMP_END = 0xFFFF
SURROGATE = (0xD800, 0xDFFF)


def _normalize(ranges: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    items = sorted((int(lo), int(hi)) for lo, hi in ranges if int(lo) <= int(hi))
    merged: list[list[int]] = []
    for lo, hi in items:
        if merged and lo <= merged[-1][1] + 1:
            if hi > merged[-1][1]:
                merged[-1][1] = hi
        else:
            merged.append([lo, hi])
    return tuple((lo, hi) for lo, hi in merged)


@dataclass(frozen=True)
class CharSet:
    """오름차순으로 정규화된 닫힌 구간들의 합집합."""

    ranges: tuple[tuple[int, int], ...] = ()

    # ── 생성 ────────────────────────────────────────────────────────────────
    @classmethod
    def of(cls, *pairs: tuple[int, int]) -> "CharSet":
        return cls(_normalize(pairs))

    @classmethod
    def char(cls, codepoint: int) -> "CharSet":
        return cls(((codepoint, codepoint),))

    @classmethod
    def text(cls, s: str) -> "CharSet":
        return cls(_normalize((ord(c), ord(c)) for c in s))

    @classmethod
    def everything(cls) -> "CharSet":
        return cls(((0, MAX_CP),))

    @classmethod
    def empty(cls) -> "CharSet":
        return cls(())

    # ── 성질 ────────────────────────────────────────────────────────────────
    def is_empty(self) -> bool:
        return not self.ranges

    def is_everything(self) -> bool:
        return self.ranges == ((0, MAX_CP),)

    def size(self) -> int:
        return sum(hi - lo + 1 for lo, hi in self.ranges)

    def contains(self, codepoint: int) -> bool:
        for lo, hi in self.ranges:
            if lo <= codepoint <= hi:
                return True
            if codepoint < lo:
                return False
        return False

    def sample(self) -> str | None:
        """집합에 들어가는 문자 하나 — 사람이 읽을 수 있는 것을 먼저 고른다."""
        for candidate in "a0 _-./:@#":
            if self.contains(ord(candidate)):
                return candidate
        if self.ranges:
            lo = self.ranges[0][0]
            # 제어 문자·서로게이트는 피한다
            if lo < 0x20:
                for lo2, hi2 in self.ranges:
                    if hi2 >= 0x20:
                        lo = max(lo2, 0x20)
                        break
            if SURROGATE[0] <= lo <= SURROGATE[1]:
                lo = SURROGATE[1] + 1
            try:
                return chr(lo)
            except ValueError:  # pragma: no cover - 방어
                return None
        return None

    def samples(self, limit: int = 6) -> list[str]:
        out: list[str] = []
        for cp in range(0x20, min(MAX_CP, 0x250)):
            if self.contains(cp):
                out.append(chr(cp))
                if len(out) >= limit:
                    return out
        for cp in (0x30A2, 0xAC00, 0x4E00):
            if self.contains(cp):
                out.append(chr(cp))
                if len(out) >= limit:
                    break
        return out

    def ascii_only(self) -> bool:
        return all(hi < 0x80 for _, hi in self.ranges)

    # ── 연산 ────────────────────────────────────────────────────────────────
    def union(self, other: "CharSet") -> "CharSet":
        return CharSet(_normalize(self.ranges + other.ranges))

    def __or__(self, other: "CharSet") -> "CharSet":
        return self.union(other)

    def intersect(self, other: "CharSet") -> "CharSet":
        out: list[tuple[int, int]] = []
        i = j = 0
        while i < len(self.ranges) and j < len(other.ranges):
            a_lo, a_hi = self.ranges[i]
            b_lo, b_hi = other.ranges[j]
            lo, hi = max(a_lo, b_lo), min(a_hi, b_hi)
            if lo <= hi:
                out.append((lo, hi))
            if a_hi < b_hi:
                i += 1
            else:
                j += 1
        return CharSet(tuple(out))

    def __and__(self, other: "CharSet") -> "CharSet":
        return self.intersect(other)

    def subtract(self, other: "CharSet") -> "CharSet":
        return self.intersect(other.complement())

    def __sub__(self, other: "CharSet") -> "CharSet":
        return self.subtract(other)

    def complement(self) -> "CharSet":
        out: list[tuple[int, int]] = []
        cursor = 0
        for lo, hi in self.ranges:
            if cursor < lo:
                out.append((cursor, lo - 1))
            cursor = hi + 1
        if cursor <= MAX_CP:
            out.append((cursor, MAX_CP))
        return CharSet(tuple(out))

    def __invert__(self) -> "CharSet":
        return self.complement()

    def overlaps(self, other: "CharSet") -> bool:
        return not self.intersect(other).is_empty()

    def issubset(self, other: "CharSet") -> bool:
        return self.subtract(other).is_empty()

    def __repr__(self) -> str:  # pragma: no cover - 디버깅용
        parts = [f"{lo:x}-{hi:x}" if lo != hi else f"{lo:x}" for lo, hi in self.ranges[:6]]
        if len(self.ranges) > 6:
            parts.append("…")
        return f"CharSet({','.join(parts)})"


# ── 유니코드 범주 표 (BMP) ─────────────────────────────────────────────────
def _scan(predicate) -> tuple[tuple[int, int], ...]:
    ranges: list[tuple[int, int]] = []
    start = None
    for cp in range(BMP_END + 1):
        try:
            hit = predicate(chr(cp))
        except ValueError:  # pragma: no cover - 서로게이트
            hit = False
        if hit:
            if start is None:
                start = cp
        elif start is not None:
            ranges.append((start, cp - 1))
            start = None
    if start is not None:
        ranges.append((start, BMP_END))
    return tuple(ranges)


@lru_cache(maxsize=8)
def category(name: str, ascii_only: bool = False) -> CharSet:
    """`digit` · `word` · `space` · `linebreak` 네 범주만 쓴다."""
    if name == "digit":
        ranges = ((0x30, 0x39),) if ascii_only else _scan(lambda c: unicodedata.category(c) == "Nd")
    elif name == "word":
        ranges = ((0x30, 0x39), (0x41, 0x5A), (0x5F, 0x5F), (0x61, 0x7A)) if ascii_only \
            else _scan(lambda c: c.isalnum() or c == "_")
    elif name == "space":
        ranges = ((0x09, 0x0D), (0x20, 0x20)) if ascii_only else _scan(str.isspace)
    elif name == "linebreak":
        ranges = ((0x0A, 0x0A),)
    else:  # pragma: no cover - 방어
        raise KeyError(name)
    return CharSet(_normalize(ranges))


def dot(dotall: bool = False) -> CharSet:
    return CharSet.everything() if dotall else CharSet.everything().subtract(CharSet.text("\n"))


def word_boundary_chars() -> CharSet:
    """`\\b` 가 보는 '단어 문자' — 유니코드 모드에서는 `\\w` 와 같다."""
    return category("word", ascii_only=False)


def python_version() -> tuple[int, int]:
    return sys.version_info[:2]


def supports_atomic() -> bool:
    return python_version() >= (3, 11)
