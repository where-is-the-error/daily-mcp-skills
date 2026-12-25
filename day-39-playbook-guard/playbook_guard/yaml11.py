"""YAML 1.1 노드 트리 — Ansible 이 읽는 방식 그대로.

Ansible 은 YAML 1.1 파서(PyYAML 계열)로 플레이북을 읽습니다. 그래서 `off` 는 문자열이 아니라
`false` 이고, 따옴표 없는 `0755` 는 8진 정수 **493** 이며, `mode: 644` 는 10진 정수 **644** 가 됩니다.
이 모듈은 `yaml.compose` 로 문서를 노드 트리(줄 번호·따옴표 여부·해석된 태그 포함)로 만들고,
값을 파이썬 객체로 바꾸면서 YAML 이 조용히 바꿔 버린 것(중복 키·병합 키·끝나지 않은 Jinja·탭 들여쓰기)을
`Issue` 로 모읍니다. 규칙 판정은 audit 이 이 트리를 보고 합니다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml

TAG = "tag:yaml.org,2002:"
BOOL_WORDS = frozenset({"y", "Y", "yes", "Yes", "YES", "n", "N", "no", "No", "NO",
                        "true", "True", "TRUE", "false", "False", "FALSE",
                        "on", "On", "ON", "off", "Off", "OFF"})

_TRUE = frozenset({"y", "yes", "true", "on"})
_FALSE = frozenset({"n", "no", "false", "off"})


@dataclass
class Issue:
    rule: str
    detail: str
    line: int | None = None

    def as_dict(self) -> dict:
        return {"rule": self.rule, "detail": self.detail, "line": self.line}


@dataclass
class Node:
    kind: str                      # map | seq | scalar
    line: int                      # 1-based
    col: int
    end_line: int
    tag: str = ""
    style: str | None = None       # None = 따옴표 없음(plain) · "'" · '"' · '|' · '>'
    raw: str = ""
    value: Any = None
    pairs: list[tuple[str, "Node", "Node"]] = field(default_factory=list)
    items: list["Node"] = field(default_factory=list)
    flow: bool = False

    # ---- 편의 ----
    @property
    def is_plain(self) -> bool:
        return self.kind == "scalar" and self.style is None

    @property
    def is_quoted(self) -> bool:
        return self.kind == "scalar" and self.style in ("'", '"', "|", ">")

    @property
    def is_bool(self) -> bool:
        return self.tag == TAG + "bool"

    @property
    def is_int(self) -> bool:
        return self.tag == TAG + "int"

    @property
    def is_float(self) -> bool:
        return self.tag == TAG + "float"

    @property
    def is_null(self) -> bool:
        return self.tag == TAG + "null"

    @property
    def is_str(self) -> bool:
        return self.tag == TAG + "str"

    def key_node(self, key: str) -> "Node | None":
        """같은 키가 두 번이면 YAML 처럼 마지막 값."""
        for name, key_node, value_node in reversed(self.pairs):
            if name == key:
                return value_node
        return None

    def has(self, key: str) -> bool:
        return any(name == key for name, _, _ in self.pairs)

    def keys(self) -> list[str]:
        return [name for name, _, _ in self.pairs]

    def to_py(self) -> Any:
        if self.kind == "map":
            return {name: value.to_py() for name, _, value in self.pairs}
        if self.kind == "seq":
            return [item.to_py() for item in self.items]
        return self.value

    def scalars(self):
        """이 노드 아래 모든 스칼라 노드를 문서 순서로."""
        if self.kind == "scalar":
            yield self
            return
        if self.kind == "seq":
            for item in self.items:
                yield from item.scalars()
            return
        for name, key_node, value_node in self.pairs:
            yield from key_node.scalars()
            yield from value_node.scalars()


@dataclass
class Document:
    text: str
    root: Node | None
    issues: list[Issue] = field(default_factory=list)
    has_merge: bool = False

    def ok(self) -> bool:
        return self.root is not None and not any(
            i.rule in ("parse-yaml-invalid", "parse-multi-document") for i in self.issues)


# --------------------------------------------------------------------- 정수·실수 (YAML 1.1)
_INT_OCTAL = re.compile(r"^[-+]?0[0-7_]+$")
_INT_HEX = re.compile(r"^[-+]?0x[0-9a-fA-F_]+$")
_INT_BIN = re.compile(r"^[-+]?0b[01_]+$")
_INT_SEXA = re.compile(r"^[-+]?[1-9][0-9_]*(:[0-5]?[0-9])+$")
_INT_DEC = re.compile(r"^[-+]?(0|[1-9][0-9_]*)$")


def parse_int(raw: str) -> int | None:
    """YAML 1.1 정수 — 0 접두 8진 · 0x 16진 · 0b 2진 · `1:30` 60진 · 10진."""
    s = raw.strip()
    try:
        if _INT_SEXA.match(s):
            sign = -1 if s.startswith("-") else 1
            parts = s.lstrip("+-").split(":")
            total = 0
            for part in parts:
                total = total * 60 + int(part.replace("_", ""))
            return sign * total
        if _INT_HEX.match(s):
            return int(s.replace("_", ""), 16)
        if _INT_BIN.match(s):
            return int(s.replace("_", ""), 2)
        if _INT_OCTAL.match(s):
            sign = -1 if s.startswith("-") else 1
            return sign * int(s.lstrip("+-").replace("_", ""), 8)
        if _INT_DEC.match(s):
            return int(s.replace("_", ""))
    except ValueError:
        return None
    return None


def parse_float(raw: str) -> float | None:
    s = raw.strip().replace("_", "")
    try:
        if ":" in s and re.match(r"^[-+]?[0-9][0-9_]*(:[0-9]+)+(\.[0-9_]*)?$", s):
            sign = -1 if s.startswith("-") else 1
            parts = s.lstrip("+-").split(":")
            total = 0.0
            for part in parts:
                total = total * 60 + float(part.replace("_", ""))
            return sign * total
        if s.lower() in (".inf", "+.inf"):
            return float("inf")
        if s.lower() == "-.inf":
            return float("-inf")
        if s.lower() == ".nan":
            return float("nan")
        return float(s)
    except ValueError:
        return None


# --------------------------------------------------------------------- compose → Node
def _convert(node: yaml.Node, issues: list[Issue], memo: dict[int, Node]) -> Node:
    key = id(node)
    if key in memo:
        return memo[key]
    start = node.start_mark
    end = node.end_mark
    if isinstance(node, yaml.ScalarNode):
        tag = node.tag or ""
        value: Any
        if tag == TAG + "str":
            value = node.value
        elif tag == TAG + "null":
            value = None
        elif tag == TAG + "bool":
            value = node.value.strip().lower() in _TRUE
        elif tag == TAG + "int":
            parsed = parse_int(node.value)
            value = parsed if parsed is not None else node.value
            if parsed is None:
                tag = TAG + "int?"      # 해석 실패 — 원문 보존
        elif tag == TAG + "float":
            parsed_f = parse_float(node.value)
            value = parsed_f if parsed_f is not None else node.value
            if parsed_f is None:
                tag = TAG + "float?"
        else:
            # timestamp · binary · 미지 태그 — 원문 보존
            value = node.value
        out = Node(kind="scalar", line=start.line + 1, col=start.column + 1, end_line=end.line + 1,
                   tag=tag, style=node.style, raw=node.value, value=value)
        memo[key] = out
        return out
    if isinstance(node, yaml.SequenceNode):
        out = Node(kind="seq", line=start.line + 1, col=start.column + 1, end_line=end.line + 1,
                   tag=node.tag or "", flow=bool(node.flow_style))
        memo[key] = out
        out.items = [_convert(child, issues, memo) for child in node.value]
        return out
    if isinstance(node, yaml.MappingNode):
        out = Node(kind="map", line=start.line + 1, col=start.column + 1, end_line=end.line + 1,
                   tag=node.tag or "", flow=bool(node.flow_style))
        memo[key] = out
        seen: dict[str, Node] = {}
        for key_node_raw, value_node_raw in node.value:
            key_node = _convert(key_node_raw, issues, memo)
            value_node = _convert(value_node_raw, issues, memo)
            name = str(key_node.raw if key_node.kind == "scalar" else key_node.to_py())
            if name == "<<":
                issues.append(Issue("parse-merge-key",
                                    "YAML 병합 키(`<<`) — 병합된 값은 펼쳐 보지 않습니다", key_node.line))
            if name in seen:
                issues.append(Issue("parse-duplicate-key",
                                    f"같은 매핑에 `{name}` 가 두 번 — Ansible 은 마지막 값({_short(value_node)})을 씁니다",
                                    key_node.line))
            seen[name] = value_node
            out.pairs.append((name, key_node, value_node))
        return out
    raise TypeError(f"알 수 없는 YAML 노드: {type(node)!r}")


def _short(node: Node, limit: int = 28) -> str:
    if node.kind != "scalar":
        return node.kind
    text = str(node.value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


_BOM = "\ufeff"
_JINJA_OPEN = "{{"
_JINJA_CLOSE = "}}"


def compose(text: str) -> Document:
    """문서 하나를 읽어 노드 트리로. YAML 이 조용히 바꿔 버린 것은 issues 에."""
    issues: list[Issue] = []
    original = text
    if text.startswith(_BOM):
        issues.append(Issue("parse-bom", "파일 앞에 UTF-8 BOM 이 있다", 1))
        text = text[1:]
    if "\r\n" in text:
        issues.append(Issue("parse-crlf", "줄바꿈이 CRLF 다 — LF 로 저장하세요", None))
    for number, line in enumerate(text.splitlines(), start=1):
        if re.match(r"^[ ]*\t", line):
            issues.append(Issue("parse-tab", "들여쓰기에 탭이 있다 — YAML 은 탭 들여쓰기를 금지한다", number))
            break
    if not text.strip():
        issues.append(Issue("parse-empty", "YAML 내용이 비어 있다", 1))
        return Document(original, None, issues)
    try:
        raw_root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        line = mark.line + 1 if mark is not None else None
        problem = exc.problem or exc.context or str(exc)
        if "expected a single document" in str(exc):
            issues.append(Issue("parse-multi-document",
                                "문서가 여러 개(`---`) — Ansible 은 문서 하나만 읽습니다", line))
        else:
            issues.append(Issue("parse-yaml-invalid", f"YAML 을 읽지 못했다: {problem}", line))
        return Document(original, None, issues)
    except yaml.YAMLError as exc:
        text_exc = str(exc)
        if "expected a single document" in text_exc:
            issues.append(Issue("parse-multi-document",
                                "문서가 여러 개(`---`) — Ansible 은 문서 하나만 읽습니다", None))
        else:
            issues.append(Issue("parse-yaml-invalid", f"YAML 을 읽지 못했다: {text_exc.splitlines()[0]}", None))
        return Document(original, None, issues)
    if raw_root is None:
        issues.append(Issue("parse-empty", "YAML 내용이 비어 있다", 1))
        return Document(original, None, issues)
    root = _convert(raw_root, issues, {})
    # 끝나지 않은 Jinja — 스칼라 문자열마다 {{ 와 }} 개수
    seen_scalar: set[int] = set()
    for scalar in root.scalars():
        if id(scalar) in seen_scalar or scalar.kind != "scalar":
            continue
        seen_scalar.add(id(scalar))
        if isinstance(scalar.value, str) and scalar.style not in ("|", ">"):
            if scalar.raw.count(_JINJA_OPEN) != scalar.raw.count(_JINJA_CLOSE):
                issues.append(Issue("parse-jinja-unclosed",
                                    f"`{{{{` 와 `}}}}` 개수가 다르다: {_short(scalar)}", scalar.line))
    doc = Document(original, root, issues)
    doc.has_merge = any(i.rule == "parse-merge-key" for i in issues)
    return doc


# --------------------------------------------------------------------- 노드 접근 도우미
def text_of(node: Node | None) -> str | None:
    if node is None or node.kind != "scalar":
        return None
    if node.value is None:
        return None
    if isinstance(node.value, bool):
        return "true" if node.value else "false"
    return str(node.value)


def bool_of(node: Node | None) -> bool | None:
    """Ansible 의 불리언 해석 — 원문이 bool 태그로 읽혔거나 문자열 yes/true/on 이면 True."""
    if node is None or node.kind != "scalar":
        return None
    if node.is_bool:
        return bool(node.value)
    if isinstance(node.value, str):
        low = node.value.strip().lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
    return None


def sequence_items(node: Node | None) -> list[Node]:
    """`when`·`tags` 처럼 목록 또는 낱개로 쓰는 값을 목록으로."""
    if node is None:
        return []
    if node.kind == "seq":
        return node.items
    return [node]


def plain_map(node: Node | None) -> dict[str, Node]:
    if node is None or node.kind != "map":
        return {}
    return {name: value for name, _, value in node.pairs}
