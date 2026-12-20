"""RFC 5545 content line 파서 — 직접 구현 (줄 접기·CRLF·인용 파라미터·컴포넌트 트리).

바이트를 그대로 받아 물리 줄(옥텟 수·줄바꿈 종류)을 재고, 이어지는 줄을 펴서
`NAME;PARAM=값:VALUE` 를 읽는다. 파싱이 안 되는 곳은 예외 대신 이슈로 모아
나머지 줄을 계속 읽는다 — 한 줄이 깨졌다고 파일 전체를 못 읽는 것은 아니다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Component, Property

NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
BOM = b"\xef\xbb\xbf"


@dataclass
class Issue:
    code: str
    line: int
    detail: str = ""


@dataclass
class LineStats:
    total_physical: int = 0
    logical_lines: int = 0
    crlf: int = 0
    lf_only: list[int] = field(default_factory=list)
    cr_only: list[int] = field(default_factory=list)
    no_terminator: bool = False
    bom: bool = False
    blank_lines: list[int] = field(default_factory=list)
    over75: list[tuple[int, int]] = field(default_factory=list)
    max_octets: int = 0
    folded: int = 0
    tab_continuations: int = 0
    orphan_continuations: list[int] = field(default_factory=list)
    control_chars: list[int] = field(default_factory=list)
    invalid_utf8: list[int] = field(default_factory=list)
    lowercase_names: list[int] = field(default_factory=list)
    trailing_space_lines: list[int] = field(default_factory=list)


@dataclass
class ParseResult:
    raw: bytes
    text: str
    roots: list[Component]
    issues: list[Issue]
    stats: LineStats
    all_lines: list[str] = field(default_factory=list)

    @property
    def vcalendars(self) -> list[Component]:
        return [c for c in self.roots if c.name == "VCALENDAR"]

    @property
    def main(self) -> Component | None:
        cals = self.vcalendars
        return cals[0] if cals else (self.roots[0] if self.roots else None)

    def has_issue(self, code: str) -> bool:
        return any(i.code == code for i in self.issues)

    def by_code(self, code: str) -> list[Issue]:
        return [i for i in self.issues if i.code == code]

    def all_components(self) -> list[Component]:
        out: list[Component] = []
        for root in self.roots:
            out.extend(root.walk())
        return out


def _split_physical(raw: bytes) -> list[tuple[bytes, bytes]]:
    lines: list[tuple[bytes, bytes]] = []
    i, n, start = 0, len(raw), 0
    while i < n:
        b = raw[i]
        if b == 0x0D:
            if i + 1 < n and raw[i + 1] == 0x0A:
                lines.append((raw[start:i], b"\r\n"))
                i += 2
            else:
                lines.append((raw[start:i], b"\r"))
                i += 1
            start = i
        elif b == 0x0A:
            lines.append((raw[start:i], b"\n"))
            i += 1
            start = i
        else:
            i += 1
    if start < n:
        lines.append((raw[start:], b""))
    return lines


def _split_outside_quotes(text: str, sep: str) -> tuple[list[str], bool]:
    parts: list[str] = []
    buf: list[str] = []
    quoted = False
    for ch in text:
        if ch == '"':
            quoted = not quoted
            buf.append(ch)
        elif ch == sep and not quoted:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts, not quoted


def _parse_params(left: str, line_no: int, issues: list[Issue]) -> tuple[str, list[tuple[str, list[str]]]]:
    parts, balanced = _split_outside_quotes(left, ";")
    if not balanced:
        issues.append(Issue("param-quote-unclosed", line_no, "따옴표 안 닫힘"))
    raw_name = parts[0].strip()
    params: list[tuple[str, list[str]]] = []
    for chunk in parts[1:]:
        if not chunk.strip():
            continue
        if "=" not in chunk:
            issues.append(Issue("param-malformed", line_no, chunk[:40]))
            continue
        key, raw_values = chunk.split("=", 1)
        key = key.strip().upper()
        values, ok = _split_outside_quotes(raw_values, ",")
        if not ok:
            issues.append(Issue("param-quote-unclosed", line_no, chunk[:40]))
        cleaned: list[str] = []
        for v in values:
            v = v.strip()
            if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
                v = v[1:-1]
            cleaned.append(v)
        if not key:
            issues.append(Issue("param-malformed", line_no, chunk[:40]))
            continue
        params.append((key, cleaned))
    return raw_name, params


def parse_content_line(text: str, line_no: int, issues: list[Issue]) -> Property | None:
    """`NAME;PARAM=값:VALUE` 한 줄 → Property. 콜론이 없으면 None."""
    quoted = False
    colon = -1
    for i, ch in enumerate(text):
        if ch == '"':
            quoted = not quoted
        elif ch == ":" and not quoted:
            colon = i
            break
    if colon < 0:
        issues.append(Issue("content-line-malformed", line_no, text[:60]))
        return None
    left, value = text[:colon], text[colon + 1:]
    raw_name, params = _parse_params(left, line_no, issues)
    if not NAME_RE.match(raw_name):
        issues.append(Issue("content-line-malformed", line_no, f"이름 {raw_name[:30]!r}"))
        return None
    name = raw_name.upper()
    if raw_name != name:
        issues.append(Issue("name-lowercase", line_no, raw_name[:30]))
    return Property(name=name, params=params, value=value, line=line_no)


def parse_bytes(raw: bytes) -> ParseResult:
    stats = LineStats()
    issues: list[Issue] = []

    if raw.startswith(BOM):
        stats.bom = True
        raw_body = raw[len(BOM):]
    else:
        raw_body = raw

    physical = _split_physical(raw_body)
    stats.total_physical = len(physical)

    logical: list[tuple[int, str]] = []
    for index, (content, term) in enumerate(physical, start=1):
        if term == b"\r\n":
            stats.crlf += 1
        elif term == b"\n":
            stats.lf_only.append(index)
        elif term == b"\r":
            stats.cr_only.append(index)
        else:
            stats.no_terminator = True
        octets = len(content)
        stats.max_octets = max(stats.max_octets, octets)
        if octets > 75:
            stats.over75.append((index, octets))
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            stats.invalid_utf8.append(index)
            text = content.decode("utf-8", errors="replace")
        if text.endswith(" ") or text.endswith("\t"):
            stats.trailing_space_lines.append(index)
        if text[:1] in (" ", "\t"):
            if not logical:
                stats.orphan_continuations.append(index)
                issues.append(Issue("fold-continuation-orphan", index, "앞줄 없이 공백으로 시작"))
                continue
            if text[0] == "\t":
                stats.tab_continuations += 1
            stats.folded += 1
            first, prev = logical[-1]
            logical[-1] = (first, prev + text[1:])
        else:
            logical.append((index, text))

    stats.logical_lines = len(logical)

    roots: list[Component] = []
    stack: list[Component] = []
    all_lines: list[str] = []

    for line_no, text in logical:
        if any(ord(ch) < 0x20 and ch != "\t" for ch in text):
            stats.control_chars.append(line_no)
            issues.append(Issue("control-char", line_no, "제어 문자"))
        if text.strip() == "":
            stats.blank_lines.append(line_no)
            issues.append(Issue("blank-line", line_no, ""))
            continue
        all_lines.append(text)
        prop = parse_content_line(text, line_no, issues)
        if prop is None:
            continue
        if prop.name == "BEGIN":
            comp_name = prop.value.strip().upper()
            if not NAME_RE.match(comp_name):
                issues.append(Issue("content-line-malformed", line_no, f"BEGIN:{prop.value[:30]}"))
                continue
            comp = Component(name=comp_name, line=line_no)
            if comp_name == "VCALENDAR" and any(c.name == "VCALENDAR" for c in stack):
                issues.append(Issue("nested-vcalendar", line_no, "VCALENDAR 안의 VCALENDAR"))
            if stack:
                comp.parent = stack[-1]
                stack[-1].children.append(comp)
            else:
                roots.append(comp)
            stack.append(comp)
            continue
        if prop.name == "END":
            comp_name = prop.value.strip().upper()
            if not stack:
                issues.append(Issue("stray-end", line_no, f"END:{comp_name}"))
                continue
            if stack[-1].name == comp_name:
                stack.pop()
                continue
            names = [c.name for c in stack]
            if comp_name in names:
                # 안쪽 컴포넌트가 안 닫힌 채 바깥이 닫혔다 — 그 안쪽을 닫힘 처리
                while stack and stack[-1].name != comp_name:
                    lost = stack.pop()
                    issues.append(Issue("component-unclosed", lost.line, lost.name))
                stack.pop()
                issues.append(Issue("component-mismatch", line_no, f"END:{comp_name}"))
            else:
                issues.append(Issue("stray-end", line_no, f"END:{comp_name}"))
            continue
        if not stack:
            issues.append(Issue("property-outside-component", line_no, prop.name))
            continue
        stack[-1].add(prop)

    for comp in stack:
        issues.append(Issue("component-unclosed", comp.line, comp.name))

    text_full = raw_body.decode("utf-8", errors="replace")
    return ParseResult(raw=raw, text=text_full, roots=roots, issues=issues, stats=stats,
                       all_lines=all_lines)
