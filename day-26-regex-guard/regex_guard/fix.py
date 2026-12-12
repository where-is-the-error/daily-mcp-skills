"""고치기 — 패턴을 바꾸지 않고 '앞에 한 겹'만 더하는 수정을 제안하고 샘플로 검증한다.

정규식을 다시 쓰라고 하면 아무도 안 고친다. 실제로 대부분은 두 가지로 끝난다.

  · `$` → `\\Z`  (끝의 개행을 막는다)
  · `(a+)+` → `(a+)++` 또는 `((?>a+))+`  (같은 글자를 두 번 세지 않게 한다)

바꾼 패턴이 **원래와 같은 입력을 받는지** 샘플로 확인하고, 하나라도 달라지면
'적용하지 말 것'으로 표시한다. 모든 입력에서 같다는 보장은 하지 않는다(README '한계').
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ast, measure, risk, textscan
from .charset import supports_atomic
from .model import PatternUnit

SAMPLE_EXTRA = ("", "a", "abc", "abc\n", "123", "1.2", "가", "a-b", "Z", "!", "a" * 8 + "!",
                "a" * 16 + "!", "0" * 12 + "!", "test@example.com", "<b>x</b>", "\u00a0",
                "-", "_x_", "aaab", "aaa!")


@dataclass
class GroupSpan:
    start: int      # '(' 위치
    body_start: int
    end: int        # ')' 위치
    quant_start: int | None = None
    quant_end: int | None = None

    def body(self, pattern: str) -> str:
        return pattern[self.body_start:self.end]

    def quant(self, pattern: str) -> str:
        if self.quant_start is None:
            return ""
        return pattern[self.quant_start:self.quant_end]  # type: ignore[index]


@dataclass
class Fix:
    kind: str
    pattern: str
    flags: int
    where: str
    note: str
    equivalent: bool | None = None
    checked: int = 0
    differences: list[str] = field(default_factory=list)
    needs_python: str = ""

    def as_dict(self) -> dict:
        return {"kind": self.kind, "pattern": self.pattern, "flags": self.flags,
                "where": self.where, "note": self.note, "equivalent": self.equivalent,
                "checked": self.checked, "differences": self.differences,
                "needs_python": self.needs_python}


def _group_prefix_end(pattern: str, start: int) -> int:
    """`(` 다음에 오는 그룹 종류 표기(`?:`, `?P<x>`, `?>`, `?=`, `?<!` …)의 끝."""
    if not pattern.startswith("(?", start):
        return start + 1
    i = start + 2
    if i < len(pattern) and pattern[i] in "P":
        if pattern.startswith("(?P<", start):
            close = pattern.find(">", i)
            return close + 1 if close > 0 else i
        if pattern.startswith("(?P=", start):
            close = pattern.find(")", i)
            return close if close > 0 else i
        return i + 1
    if i < len(pattern) and pattern[i] in ":=!>":
        return i + 1
    if pattern.startswith("(?<=", start) or pattern.startswith("(?<!", start):
        return start + 4
    if pattern.startswith("(?<", start) or pattern.startswith("(?P", start):
        close = pattern.find(">", i)
        return close + 1 if close > 0 else i
    while i < len(pattern) and pattern[i] in "aiLmsux-":
        i += 1
    if i < len(pattern) and pattern[i] == ")":
        return i + 1
    return start + 1


def group_spans(pattern: str, ignore_space: bool = False) -> list[GroupSpan]:
    spans: list[GroupSpan] = []
    stack: list[tuple[int, int]] = []
    for token in textscan.tokens(pattern, ignore_space):
        if token.kind != "group":
            continue
        if token.text == "(":
            stack.append((token.start, _group_prefix_end(pattern, token.start)))
        elif stack:
            start, body_start = stack.pop()
            spans.append(GroupSpan(start=start, body_start=body_start, end=token.start))
    spans.sort(key=lambda s: s.start)
    for span in spans:
        pos = span.end + 1
        while pos < len(pattern) and pattern[pos] == " " and ignore_space:
            pos += 1
        if pos < len(pattern) and pattern[pos] in "*+?":
            end = pos + 1
            if end < len(pattern) and pattern[end] in "+?":
                end += 1
            span.quant_start, span.quant_end = pos, end
        elif pos < len(pattern) and pattern[pos] == "{":
            close = pattern.find("}", pos)
            if close > 0 and pattern[pos + 1:close].replace(",", "").isdigit():
                span.quant_start, span.quant_end = pos, close + 1
    return spans


def _samples(unit: PatternUnit, parsed: ast.Parsed, extra: int = 18) -> list[str]:
    from .witness import attack_strings

    values: list[str] = list(SAMPLE_EXTRA[:extra])
    values.extend(attack_strings(parsed, None, lengths=(8, 16)))
    values.append(ast.example(parsed.root))
    values.append(ast.example(parsed.root) + "\n")
    out: list[str] = []
    for value in values:
        if value not in out:
            out.append(value)
    return out[:40]


def _verify(original: PatternUnit, candidate: PatternUnit, samples: list[str]) -> tuple[int, list[str]]:
    differences: list[str] = []
    checked = 0
    for text in samples:
        before = measure.matches(original.pattern, original.flags, text,
                                 method=risk.method_for(original.where))
        after = measure.matches(candidate.pattern, candidate.flags, text,
                                method=risk.method_for(candidate.where))
        if before is None or after is None:
            continue
        checked += 1
        if before != after:
            differences.append(text)
    return checked, differences[:6]


def _finish(unit: PatternUnit, parsed: ast.Parsed, kind: str, pattern: str, flags: int,
            note: str, where: str | None = None, check: bool = True,
            needs_python: str = "") -> Fix:
    target = PatternUnit(name=unit.name, pattern=pattern, flags=flags,
                         where=where or unit.where, source=unit.source, note=unit.note)
    fix = Fix(kind=kind, pattern=pattern, flags=flags, where=target.where, note=note,
              needs_python=needs_python)
    if check:
        samples = _samples(unit, parsed)
        checked, differences = _verify(unit, target, samples)
        fix.checked = checked
        fix.differences = differences
        fix.equivalent = (not differences) if checked else None
    return fix


def suggest(unit: PatternUnit, parsed: ast.Parsed,
            candidates: list[risk.Candidate] | None = None) -> list[Fix]:
    """적용 가능한 수정 후보 — 원본은 건드리지 않는다."""
    fixes: list[Fix] = []
    if parsed.error:
        return fixes
    pattern = unit.pattern
    verbose = bool(unit.flags & re.VERBOSE)

    # ① 끝의 `$` → `\Z`
    if textscan.ends_with_dollar(pattern, verbose):
        index = pattern.rstrip().rfind("$")
        if index >= 0:
            fixes.append(_finish(unit, parsed, "dollar-to-Z",
                                 pattern[:index] + r"\Z" + pattern[index + 1:], unit.flags,
                                 "`$` 를 `\\Z` 로 — 끝의 개행이 통과하지 않는다", check=False))

    # ② match → fullmatch (패턴은 그대로)
    if unit.where == "match":
        fixes.append(_finish(unit, parsed, "fullmatch", pattern, unit.flags,
                             "re.match → re.fullmatch — 접두사 통과를 막는다",
                             where="fullmatch", check=False))

    # ③ 반복 두 겹 → 소유 양화 / 원자 그룹
    risky = [c for c in (candidates or [])
             if c.kind in ("nested-repeat", "ambiguous-alternation")]
    if risky:
        for span in group_spans(pattern, verbose):
            quant = span.quant(pattern)
            body = span.body(pattern)
            if not quant or quant.endswith("+") and quant not in ("+",):
                continue
            if not re.search(r"(\*|\+|\{\d+,\}|\{1,\d+\})\s*$", body):
                continue
            pos = span.quant_end or span.end + 1
            fixes.append(_finish(unit, parsed, "possessive",
                                 pattern[:pos] + "+" + pattern[pos:], unit.flags,
                                 f"`{pattern[span.start:pos]}` → 소유 양화(뒤에 `+`)",
                                 needs_python="3.11"))
            if supports_atomic():
                fixes.append(_finish(unit, parsed, "atomic",
                                     pattern[:span.body_start] + "(?>" + body + ")" +
                                     pattern[span.end:], unit.flags,
                                     f"그룹 몸통을 원자 그룹으로: `(?>{body})`",
                                     needs_python="3.11"))

    # ④ `\d`/`\w`/`\s` → ASCII 명시
    if re.search(r"\\[dws]", pattern) and not (unit.flags & re.ASCII):
        swapped = pattern
        swapped = re.sub(r"\\d", "[0-9]", swapped)
        swapped = re.sub(r"\\w", "[A-Za-z0-9_]", swapped)
        swapped = re.sub(r"\\s", "[ \\t\\n\\r\\f\\v]", swapped)
        fixes.append(_finish(unit, parsed, "ascii-classes", swapped, unit.flags | re.ASCII,
                             "유니코드 클래스를 ASCII 로 좁힌다(동작이 좁아짐)", check=False))

    # ⑤ 부정 클래스에 개행 제외
    for token in textscan.tokens(pattern, verbose):
        if token.kind != "class" or not token.text.startswith("[^"):
            continue
        if "\n" in token.text:
            continue
        if "\\n" in token.text:
            continue
        new = token.text.replace("[^", "[^\\n", 1)
        fixes.append(_finish(unit, parsed, "negated-newline",
                             pattern[:token.start] + new + pattern[token.end:], unit.flags,
                             f"`{token.text}` → `{new}` — 개행을 뺀다", check=False))

    # ⑥ 끝 앵커가 없으면 `\A…\Z` 로 감싸기 (검증 의도)
    if unit.where in ("match", "search", "fullmatch"):
        start_anchored, end_anchored = ast.top_level_anchored(parsed.root)
        if not (start_anchored and end_anchored):
            fixes.append(_finish(unit, parsed, "wrap-anchors",
                                 r"\A(?:" + pattern + r")\Z", unit.flags,
                                 "`\\A(?:…)\\Z` 로 감싼다 — 전체 일치로 바뀐다",
                                 where="fullmatch", check=False))

    seen: set[tuple[str, str]] = set()
    unique: list[Fix] = []
    for fix in fixes:
        key = (fix.kind, fix.pattern)
        if key in seen:
            continue
        seen.add(key)
        unique.append(fix)
    return unique


def best(fixes: list[Fix]) -> Fix | None:
    """동등성이 확인된 수정 중 '가장 덜 놀라운' 것."""
    order = {"possessive": 0, "atomic": 1, "dollar-to-Z": 2, "negated-newline": 3,
             "fullmatch": 4, "ascii-classes": 5, "wrap-anchors": 6}
    good = [f for f in fixes if f.equivalent]
    if not good:
        good = [f for f in fixes if f.equivalent is None and f.kind in ("fullmatch",)]
    if not good:
        return None
    return sorted(good, key=lambda f: order.get(f.kind, 9))[0]
