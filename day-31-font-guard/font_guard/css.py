"""CSS — @font-face 가 브라우저에게 하는 약속을 읽는다.

`@font-face` 는 여섯 가지를 말한다: **어느 파일**(src) · **어느 무게**(font-weight) ·
**어느 기울기**(font-style) · **어느 글자 범위**(unicode-range) · **언제 보여줄지**
(font-display) · **무슨 이름**(font-family). 이 여섯이 서로 어긋나면 폰트는 파일이 멀쩡해도
화면에서 다르게 동작한다 — 그래서 CSS 를 폰트와 **같은 자리에서** 본다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

WEIGHT_KEYWORDS = {"normal": 400, "bold": 700}
STYLE_KEYWORDS = {"normal", "italic", "oblique"}

COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
FONT_FACE_RE = re.compile(r"@font-face\s*\{", re.IGNORECASE)
FAMILY_DECL_RE = re.compile(r"font-family\s*:\s*([^;{}]+)", re.IGNORECASE)
UNICODE_TOKEN_RE = re.compile(r"^u\+([0-9a-f?]{1,6})(?:-([0-9a-f]{1,6}))?$", re.IGNORECASE)
HEX_RE = re.compile(r"^[0-9a-fA-F]{1,6}$")


@dataclass
class Src:
    kind: str                  # "url" | "local"
    value: str
    format: str = ""
    ok: bool = True
    note: str = ""

    @property
    def extension_format(self) -> str:
        """확장자만 보고 짐작한 형식(선언된 format() 은 무시)."""
        lower = self.value.lower().split("?")[0].split("#")[0]
        for suffix, name in ((".woff2", "woff2"), (".woff", "woff"), (".ttf", "truetype"),
                             (".otf", "opentype"), (".eot", "embedded-opentype"),
                             (".svg", "svg")):
            if lower.endswith(suffix):
                return name
        return ""

    @property
    def format_guess(self) -> str:
        if self.format:
            return self.format.lower()
        lower = self.value.lower().split("?")[0].split("#")[0]
        for suffix, name in ((".woff2", "woff2"), (".woff", "woff"), (".ttf", "truetype"),
                             (".otf", "opentype"), (".eot", "embedded-opentype"),
                             (".svg", "svg")):
            if lower.endswith(suffix):
                return name
        return ""


@dataclass
class FaceRule:
    family: str
    sources: list[Src] = field(default_factory=list)
    weight: tuple[int, int] | None = None
    weight_raw: str = ""
    style: str = "normal"
    display: str | None = None
    unicode_ranges: list[tuple[int, int]] = field(default_factory=list)
    unicode_raw: str = ""
    unicode_invalid: list[str] = field(default_factory=list)
    declarations: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    line: int = 1
    index: int = 0

    def covers_codepoint(self, code: int) -> bool:
        if not self.unicode_ranges:
            return True
        return any(start <= code <= end for start, end in self.unicode_ranges)

    @property
    def formats(self) -> list[str]:
        return [source.format_guess for source in self.sources if source.kind == "url"]

    @property
    def urls(self) -> list[str]:
        return [source.value for source in self.sources if source.kind == "url"]

    @property
    def web_only_safe(self) -> bool:
        """브라우저가 실제로 쓰는 형식(woff2/woff/ttf/otf)이 하나라도 있는가."""
        return any(name in ("woff2", "woff", "truetype", "opentype")
                   for name in self.formats)

    def label(self) -> str:
        weights = ""
        if self.weight:
            weights = (f"{self.weight[0]}" if self.weight[0] == self.weight[1]
                       else f"{self.weight[0]}~{self.weight[1]}")
        style = "" if self.style == "normal" else f" {self.style}"
        return f"{self.family} {weights}{style}".strip()


@dataclass
class Stylesheet:
    path: str
    text: str
    faces: list[FaceRule] = field(default_factory=list)
    stacks: list[list[str]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def families(self) -> list[str]:
        seen: list[str] = []
        lowered: set[str] = set()
        for face in self.faces:
            key = face.family.strip().lower()
            if key and key not in lowered:
                lowered.add(key)
                seen.append(face.family)
        return seen

    def faces_of(self, family: str) -> list[FaceRule]:
        key = family.strip().lower()
        return [face for face in self.faces if face.family.strip().lower() == key]

    def preloaded(self) -> bool:
        return "@font-face" in self.text and "rel=\"preload\"" in self.text


def strip_comments(text: str) -> str:
    return COMMENT_RE.sub(" ", text)


def _split_top(value: str, separator: str) -> list[str]:
    parts, buffer, depth, quote = [], [], 0, ""
    for char in value:
        if quote:
            buffer.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "\"'":
            quote = char
            buffer.append(char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == separator and depth == 0:
            parts.append("".join(buffer))
            buffer = []
            continue
        buffer.append(char)
    parts.append("".join(buffer))
    return [part.strip() for part in parts if part.strip()]


def _blocks(text: str) -> list[tuple[int, str]]:
    """`{` 위치와 그 안쪽 문자열을 균형 있게 꺼낸다(중첩·문자열 고려)."""
    out = []
    for start, end in fontface_spans(text):
        body_start = text.index("{", start) + 1
        out.append((start, text[body_start:end - 1]))
    return out


def fontface_spans(text: str) -> list[tuple[int, int]]:
    """`@font-face` 블록의 (시작, 끝) — 끝은 닫는 `}` 다음 위치."""
    spans = []
    for match in FONT_FACE_RE.finditer(text):
        start = match.start()
        depth, cursor, quote = 1, match.end(), ""
        while cursor < len(text) and depth:
            char = text[cursor]
            if quote:
                if char == quote:
                    quote = ""
            elif char in "\"'":
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    cursor += 1
                    break
            cursor += 1
        spans.append((start, cursor))
    return spans


def _declarations(body: str) -> dict[str, str]:
    out = {}
    for chunk in _split_top(body, ";"):
        if ":" not in chunk:
            continue
        prop, value = chunk.split(":", 1)
        out[prop.strip().lower()] = value.strip()
    return out


def parse_unicode_range(value: str) -> tuple[list[tuple[int, int]], list[str]]:
    ranges, invalid = [], []
    for token in _split_top(value, ","):
        match = UNICODE_TOKEN_RE.match(token.replace(" ", ""))
        if not match:
            invalid.append(token)
            continue
        first, second = match.group(1), match.group(2)
        if first.endswith("?") or (second and second.endswith("?")):
            if second:
                invalid.append(token)
                continue
            start = int(first.replace("?", "0"), 16)
            end = int(first.replace("?", "F"), 16)
        else:
            start = int(first, 16)
            end = int(second, 16) if second else start
        if end < start:
            invalid.append(token)
            continue
        ranges.append((start, end))
    return sorted(ranges), invalid


def parse_src(value: str) -> list[Src]:
    sources = []
    for chunk in _split_top(value, ","):
        lowered = chunk.lower()
        if lowered.startswith("url("):
            inner = chunk[4:].rstrip(")").strip()
            url_part = inner.split(")")[0].strip().strip("\"'")
            format_match = re.search(r"format\(\s*['\"]?([^'\")]+)", chunk, re.IGNORECASE)
            source = Src("url", url_part, format_match.group(1).strip() if format_match else "")
            if not url_part:
                source.ok = False
                source.note = "빈 url()"
            sources.append(source)
        elif lowered.startswith("local("):
            name = chunk[6:].rstrip(")").strip().strip("\"'")
            sources.append(Src("local", name))
        elif chunk.strip():
            sources.append(Src("other", chunk.strip(), ok=False, note="해석하지 못한 src 항목"))
    return sources


def _weight(value: str) -> tuple[tuple[int, int] | None, list[str]]:
    problems = []
    if "," in value:
        problems.append("font-weight 에 쉼표가 있습니다(공백으로 구분합니다)")
    tokens = value.replace(",", " ").split()
    numbers = []
    for token in tokens:
        lowered = token.lower()
        if lowered in WEIGHT_KEYWORDS:
            numbers.append(WEIGHT_KEYWORDS[lowered])
            continue
        try:
            number = int(lowered)
        except ValueError:
            problems.append(f"font-weight '{token}' 를 읽지 못했습니다")
            continue
        if not 1 <= number <= 1000:
            problems.append(f"font-weight {number} 은 1~1000 밖입니다")
        numbers.append(number)
    if not numbers:
        return None, problems
    if len(numbers) == 1:
        return (numbers[0], numbers[0]), problems
    if len(numbers) == 2 and numbers[0] <= numbers[1]:
        return (numbers[0], numbers[1]), problems
    if len(numbers) == 2:
        problems.append(f"font-weight 범위가 뒤집혔습니다 ({numbers[0]} {numbers[1]})")
        return (numbers[1], numbers[0]), problems
    problems.append(f"font-weight 값이 {len(numbers)}개입니다(최대 2개)")
    return (min(numbers), max(numbers)), problems


def parse_face(body: str, index: int, line: int = 1) -> FaceRule:
    declarations = _declarations(body)
    family_raw = declarations.get("font-family", "")
    families = _split_top(family_raw, ",")
    problems = []
    if not families:
        problems.append("font-family 가 없습니다")
        family = ""
    else:
        family = families[0].strip().strip("\"'")
        if len(families) > 1:
            problems.append("font-family 에 이름이 여러 개입니다(하나만 씁니다)")
    rule = FaceRule(family=family, declarations=declarations, problems=problems,
                    line=line, index=index)
    if "src" in declarations:
        rule.sources = parse_src(declarations["src"])
        if not rule.sources:
            problems.append("src 가 비어 있습니다")
        if not any(source.kind == "url" for source in rule.sources):
            problems.append("src 에 url() 이 없습니다")
    else:
        problems.append("src 가 없습니다")
    if "font-weight" in declarations:
        rule.weight_raw = declarations["font-weight"]
        rule.weight, weight_problems = _weight(declarations["font-weight"])
        problems.extend(weight_problems)
    else:
        rule.weight = (400, 400)
    style = declarations.get("font-style", "normal").strip().lower()
    rule.style = style if style in STYLE_KEYWORDS else style
    if "font-style" in declarations and style not in STYLE_KEYWORDS:
        problems.append(f"font-style '{style}' 은 normal/italic/oblique 가 아닙니다")
    rule.display = declarations.get("font-display", "").strip().lower() or None
    if "unicode-range" in declarations:
        rule.unicode_raw = declarations["unicode-range"]
        rule.unicode_ranges, rule.unicode_invalid = parse_unicode_range(declarations["unicode-range"])
        if rule.unicode_invalid:
            problems.append(f"unicode-range 를 읽지 못한 값 {len(rule.unicode_invalid)}개")
    return rule


def parse_css(text: str, path: str = "<css>") -> Stylesheet:
    cleaned = strip_comments(text)
    sheet = Stylesheet(path=path, text=text)
    for index, (position, body) in enumerate(_blocks(cleaned)):
        line = cleaned[:position].count("\n") + 1
        face = parse_face(body, index, line)
        sheet.faces.append(face)
        for problem in face.problems:
            sheet.problems.append(f"{face.label() or f'#{index}'}: {problem}")
    for match in FAMILY_DECL_RE.finditer(cleaned):
        value = match.group(1)
        before = cleaned[max(0, match.start() - 400):match.start()]
        if "@font-face" in before[-400:] and before.rfind("@font-face") > before.rfind("}"):
            continue
        stack = [part.strip().strip("\"'") for part in _split_top(value, ",") if part.strip()]
        if stack and not any(re.fullmatch(r"\d+", part) for part in stack):
            sheet.stacks.append(stack)
    return sheet


def load_css(path: str | Path) -> Stylesheet:
    file_path = Path(path)
    return parse_css(file_path.read_text(encoding="utf-8", errors="replace"), str(file_path))


def css_weight_label(weight: tuple[int, int] | None) -> str:
    if not weight:
        return "?"
    return f"{weight[0]}" if weight[0] == weight[1] else f"{weight[0]}~{weight[1]}"
