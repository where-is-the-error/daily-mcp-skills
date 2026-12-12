"""패턴 문자열 자체를 훑는다 — AST 가 잃는 것(위치·이스케이프·클래스 안의 `^`)을 본다.

정규식 AST 는 '무엇을 받는가'는 알지만 '어떻게 쓰였는가'는 모른다. `[^.]` 안의 점과
`\\.` 와 `.` 는 AST 에서 다르게 보이지만, `\\d` 와 `\\\\d` 는 AST 에서 둘 다 '문자 d' 로
보인다. 그런 실수는 원문에서만 보인다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Token:
    kind: str      # literal | dot | escape | class | anchor | group | quant | alt | comment | space
    text: str
    start: int
    end: int
    in_class: bool = False


def tokens(pattern: str, ignore_space: bool = False) -> list[Token]:
    out: list[Token] = []
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\" and i + 1 < n:
            nxt = pattern[i + 1]
            kind = "escape"
            if nxt == "b" or nxt in "AZz":
                kind = "anchor" if nxt in "AZzb" else "escape"
            out.append(Token(kind, pattern[i:i + 2], i, i + 2))
            i += 2
            continue
        if ch == "[":
            j = i + 1
            if j < n and pattern[j] == "^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                if pattern[j] == "\\":
                    j += 2
                    continue
                j += 1
            end = min(j + 1, n)
            out.append(Token("class", pattern[i:end], i, end, in_class=False))
            i = end
            continue
        if ch == "(":
            if pattern.startswith("(?#", i):
                end = pattern.find(")", i)
                end = n if end < 0 else end + 1
                out.append(Token("comment", pattern[i:end], i, end))
                i = end
                continue
            out.append(Token("group", ch, i, i + 1))
            i += 1
            continue
        if ch == ")":
            out.append(Token("group", ch, i, i + 1))
            i += 1
            continue
        if ch in "*+?":
            end = i + 1
            if end < n and pattern[end] in "?+":
                end += 1
            if end < n and pattern[end] == "{":
                close = pattern.find("}", end)
                if close > 0:
                    end = close + 1
            out.append(Token("quant", pattern[i:end], i, end))
            i = end
            continue
        if ch == "{":
            close = pattern.find("}", i)
            if close > 0 and pattern[i + 1:close].replace(",", "").isdigit():
                out.append(Token("quant", pattern[i:close + 1], i, close + 1))
                i = close + 1
                continue
        if ch == "|":
            out.append(Token("alt", ch, i, i + 1))
            i += 1
            continue
        if ch in "^$":
            out.append(Token("anchor", ch, i, i + 1))
            i += 1
            continue
        if ch == ".":
            out.append(Token("dot", ch, i, i + 1))
            i += 1
            continue
        if ch == "#" and ignore_space:
            end = pattern.find("\n", i)
            end = n if end < 0 else end
            out.append(Token("comment", pattern[i:end], i, end))
            i = end
            continue
        if ch.isspace() and ignore_space:
            out.append(Token("space", ch, i, i + 1))
            i += 1
            continue
        out.append(Token("literal", ch, i, i + 1))
        i += 1
    return out


def class_spans(pattern: str) -> list[tuple[int, int]]:
    return [(t.start, t.end) for t in tokens(pattern) if t.kind == "class"]


def inside_class(pattern: str, position: int) -> bool:
    for start, end in class_spans(pattern):
        if start < position < end:
            return True
    return False


def escapes(pattern: str) -> list[str]:
    return [t.text for t in tokens(pattern) if t.kind == "escape"]


def has_unescaped(pattern: str, chars: str, ignore_space: bool = False) -> list[int]:
    return [t.start for t in tokens(pattern, ignore_space)
            if t.kind in ("literal", "anchor", "dot") and t.text in chars]


def unescaped_dots(pattern: str, ignore_space: bool = False) -> int:
    return sum(1 for t in tokens(pattern, ignore_space) if t.kind == "dot")


def group_open_positions(pattern: str) -> list[int]:
    return [t.start for t in tokens(pattern) if t.kind == "group" and t.text == "("]


def anchors_outside_class(pattern: str, ignore_space: bool = False) -> list[Token]:
    return [t for t in tokens(pattern, ignore_space)
            if t.kind in ("anchor", "literal") and t.text in ("^", "$", "\\A", "\\Z", "\\z", "\\b", "\\B")]


def ends_with_dollar(pattern: str, ignore_space: bool = False) -> bool:
    items = [t for t in tokens(pattern, ignore_space) if t.kind != "comment"]
    while items and items[-1].kind == "space":
        items.pop()
    return bool(items) and items[-1].kind == "anchor" and items[-1].text == "$"


def inline_global_flags(pattern: str) -> list[tuple[int, str]]:
    """`(?i)` 처럼 패턴 중간에 들어간 전역 플래그."""
    out: list[tuple[int, str]] = []
    i = 0
    while True:
        i = pattern.find("(?", i)
        if i < 0:
            break
        j = i + 2
        letters = ""
        while j < len(pattern) and pattern[j] in "aiLmsux-":
            letters += pattern[j]
            j += 1
        if letters and j < len(pattern) and pattern[j] == ")":
            out.append((i, letters))
        i += 2
    return out
