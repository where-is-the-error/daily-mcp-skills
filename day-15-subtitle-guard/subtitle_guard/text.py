"""자막 글자를 재는 함수들 — 세는 단위가 언어마다 다르다는 것을 코드에 적어 둔다.

Netflix 한국어 Timed Text Style Guide 는 **한글 음절 1자 = 1**, **라틴 문자·공백·문장부호 = 0.5**
로 세고, 한 줄 16자 · 최대 2줄 · 성인 12자/초(아동 9자/초)를 상한으로 둔다.
이 모듈의 `units()` 가 그 셈이다. 음절 수(`syllables`)와 단어 수(`words`)는
다른 기준(BBC 의 분당 단어, 한국어 음절/초)으로 같은 큐를 다시 재기 위해 따로 둔다.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Sequence

from .models import SENTENCE_ENDERS

_WORD_RE = re.compile(r"[0-9A-Za-z\uac00-\ud7a3]+(?:['’\-][0-9A-Za-z\uac00-\ud7a3]+)*")
_SENTENCE_RE = re.compile(r"(?<=[.!?…。？！])\s+")
_OPEN_QUOTES = "\"'“‘«「『([{"
_CLOSE_QUOTES = "\"'”’»」』)]}"


def is_hangul(ch: str) -> bool:
    return "\uac00" <= ch <= "\ud7a3" or "\u1100" <= ch <= "\u11ff" or "\u3130" <= ch <= "\u318f"


def is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF
            or 0x3040 <= code <= 0x30FF or 0xF900 <= code <= 0xFAFF)


def is_wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def units(text: str) -> float:
    """Netflix 한국어 셈 — 한글·CJK 1, 라틴·공백·문장부호 0.5, 전각 1.

    줄바꿈은 읽는 사람이 세지 않으므로 0으로 센다.
    """
    total = 0.0
    for ch in text:
        if ch == "\n":
            continue
        if ch.isspace():
            total += 0.5
        elif is_hangul(ch) or is_cjk(ch):
            total += 1.0
        elif is_wide(ch):
            total += 1.0
        else:
            total += 0.5
    return total


def syllables(text: str) -> int:
    """한글 음절 수 — 한국어를 '음절/초'로 다시 잴 때 쓴다."""
    return sum(1 for ch in text if "\uac00" <= ch <= "\ud7a3")


def words(text: str) -> list[str]:
    return _WORD_RE.findall(text)


def sentences(text: str) -> list[str]:
    """문장부호 뒤 공백에서 자른다. 문장부호가 없으면 한 문장으로 본다."""
    stripped = text.strip()
    if not stripped:
        return []
    parts = [part.strip() for part in _SENTENCE_RE.split(stripped) if part.strip()]
    return parts or [stripped]


def is_latin_heavy(value: str) -> bool:
    """한글이 없는 큐 — 라틴 문자 기준(자당 1)으로 재야 하는 큐."""
    return syllables(value) == 0 and bool(words(value))


def latin_units(value: str) -> float:
    """라틴 문자 기준 글자 수 — 공백·문장부호까지 1자로 센다 (Netflix 영어 가이드 방식)."""
    return float(sum(1 for ch in value if ch != "\n"))


def measure_units(value: str) -> float:
    """화면에 놓는 단위 — 한글 큐는 Netflix 한국어 셈, 라틴 큐는 자당 1."""
    return latin_units(value) if is_latin_heavy(value) else units(value)


def cps(unit_count: float, duration_ms: int) -> float:
    if duration_ms <= 0:
        return float("inf")
    return unit_count / (duration_ms / 1000.0)


def wpm(word_count: int, duration_ms: int) -> float:
    if duration_ms <= 0:
        return float("inf")
    return word_count / (duration_ms / 60000.0)


def needed_ms(unit_count: float, limit_cps: float) -> int:
    """이 글자를 이 속도로 읽으려면 최소 몇 ms 가 필요한가."""
    if limit_cps <= 0:
        return 0
    return int(round(unit_count / limit_cps * 1000))


def has_final_punctuation(text: str) -> bool:
    tail = text.rstrip().rstrip(_CLOSE_QUOTES).rstrip()
    return bool(tail) and tail[-1] in SENTENCE_ENDERS


def strip_markup(text: str) -> str:
    """`<i>` · `{\\an8}` · `{\\pos(..)}` 같은 표시를 걷어낸다 (읽는 사람은 안 읽는다)."""
    text = re.sub(r"<[^>]{1,40}>", "", text)
    text = re.sub(r"\{\\[^}]{0,80}\}", "", text)
    text = re.sub(r"<c\.[^>]{0,40}>|</c>", "", text)
    return text


def find_markup(text: str) -> list[str]:
    return re.findall(r"<[^>]{1,40}>|\{\\[^}]{0,80}\}|<c\.[^>]{0,40}>", text)


def reflow(text: str, limit: float, max_lines: int) -> tuple[str, ...]:
    """한도를 넘지 않게 어절 단위로 다시 나눈다. 낱말은 쪼개지 않는다.

    한도를 넘는 낱말 하나는 그대로 한 줄에 둔다(자르면 읽을 수 없다) — 대신 호출한 쪽이
    `line-over` 로 알게 된다.
    """
    text = " ".join(text.split())
    if not text:
        return ()
    tokens = text.split(" ")
    lines: list[str] = []
    current: list[str] = []
    for token in tokens:
        candidate = " ".join(current + [token]) if current else token
        if current and units(candidate) > limit:
            lines.append(" ".join(current))
            current = [token]
        else:
            current.append(token)
    if current:
        lines.append(" ".join(current))
    if len(lines) == 2 and units(lines[0]) > units(lines[1]) * 1.6:
        tokens = lines[0].split(" ")
        while len(tokens) > 1:
            moved = tokens[-1]
            if units(" ".join(tokens[1:] + [moved])) > 0 and units(f"{lines[1]} {moved}") <= limit:
                lines = [" ".join(tokens[:-1]), f"{moved} {lines[1]}"]
                break
            tokens = tokens[:-1]
    if len(lines) > max_lines:
        # 줄 수를 넘으면 줄당 한도를 조금 늘려 다시 시도한다 (최대 1.6배)
        grown = limit
        while len(lines) > max_lines and grown < limit * 1.6:
            grown += 1
            lines = list(reflow(text, grown, max_lines))
            if len(lines) <= max_lines:
                return tuple(lines)
        return tuple(lines[: max_lines - 1] + [" ".join(lines[max_lines - 1:])])
    return tuple(lines)


def split_units(text: str, target: float) -> tuple[str, str]:
    """`target` 단위 근처의 어절 경계에서 둘로 가른다. 가를 곳이 없으면 ("", text)."""
    tokens = text.split(" ")
    if len(tokens) < 2:
        return "", text
    best_index, best_delta = 0, None
    running = 0.0
    for index, token in enumerate(tokens[:-1], start=1):
        running += units(token) + 0.5
        delta = abs(running - target)
        if best_delta is None or delta < best_delta:
            best_index, best_delta = index, delta
    if best_index == 0:
        return "", text
    head = " ".join(tokens[:best_index]).strip()
    tail = " ".join(tokens[best_index:]).strip()
    if not head or not tail:
        return "", text
    return head, tail


def split_into(text: str, parts: int) -> list[str]:
    """`parts` 조각으로 나눈다. 문장 경계를 먼저 쓰고, 모자라면 어절에서 가른다."""
    if parts <= 1:
        return [text]
    chunks = sentences(text)
    while len(chunks) < parts:
        # 가장 긴 조각을 반으로
        index = max(range(len(chunks)), key=lambda i: units(chunks[i]))
        head, tail = split_units(chunks[index], units(chunks[index]) / 2)
        if not head:
            break
        chunks[index:index + 1] = [head, tail]
    while len(chunks) > parts:
        # 가장 짧은 두 조각을 붙인다
        sizes = [units(chunk) for chunk in chunks]
        index = min(range(len(chunks) - 1), key=lambda i: sizes[i] + sizes[i + 1])
        chunks[index:index + 2] = [f"{chunks[index]} {chunks[index + 1]}"]
    return chunks


def longest_line(lines: Sequence[str]) -> float:
    return max((units(line) for line in lines), default=0.0)


def total_units(lines: Iterable[str]) -> float:
    return sum(units(line) for line in lines)


def josa_or_ending_fragment(line: str) -> bool:
    """줄 전체가 한두 글자뿐인지 — 어절 중간에서 끊겼을 가능성이 큰 신호.

    사전이 없으므로 '한 글자(또는 두 글자)만 남은 줄'까지만 본다. 긴 줄의 끝에 짧은 낱말이
    온 것은 정상이므로 보지 않는다.
    """
    token = line.strip()
    if not token or " " in token:
        return False
    return 1 <= len(token) <= 2 and all(is_hangul(ch) for ch in token)
