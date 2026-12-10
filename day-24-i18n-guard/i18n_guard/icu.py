"""ICU MessageFormat 최소 파서 — 인자·복수형 범주·구문 오류.

번역 파일에서 실제로 쓰는 만큼만 읽는다: `{name}`, `{n, number}`, `{n, plural, ...}`,
`{g, select, ...}`, `{n, selectordinal, ...}` 과 그 안의 중첩 메시지. 스타일 문자열
자체(숫자 포맷 패턴)는 해석하지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TYPES = {"plural", "select", "selectordinal", "number", "date", "time", "spellout", "ordinal",
         "duration", "list"}
_PLURAL_TYPES = {"plural", "selectordinal"}
_ICU_HINT = re.compile(r"\{[^{},]+,\s*(plural|select|selectordinal|number|date|time|spellout)\b")


class IcuError(ValueError):
    pass


@dataclass
class Node:
    kind: str                      # literal | arg
    text: str = ""
    name: str = ""
    type: str = ""
    style: str = ""
    offset: int = 0
    options: dict[str, list["Node"]] = field(default_factory=dict)


@dataclass
class Structure:
    args: dict[str, str] = field(default_factory=dict)          # 이름 → 타입
    options: dict[str, list[str]] = field(default_factory=dict)  # plural/select 이름 → 키 목록
    offsets: dict[str, int] = field(default_factory=dict)
    has_pound: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


def looks_icu(text: str) -> bool:
    return bool(_ICU_HINT.search(text or ""))


def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _parse_message(s: str, i: int, *, in_plural: bool = False, stop: str = "}",
                   top: bool = False) -> tuple[list[Node], int]:
    nodes: list[Node] = []
    literal: list[str] = []

    def flush() -> None:
        if literal:
            nodes.append(Node("literal", text="".join(literal)))
            literal.clear()

    while i < len(s):
        char = s[i]
        if char == stop:
            flush()
            return nodes, i
        if char == "'":
            if i + 1 < len(s) and s[i + 1] == "'":
                literal.append("'")
                i += 2
            elif i + 2 < len(s) and s[i + 2] == "'":
                literal.append(s[i + 1])
                i += 3
            else:
                literal.append("'")
                i += 1
            continue
        if char == "{":
            flush()
            node, i = _parse_arg(s, i)
            nodes.append(node)
            continue
        literal.append(char)
        i += 1
    if not top and stop == "}":
        raise IcuError("닫히지 않은 중괄호")
    flush()
    return nodes, i


def _parse_arg(s: str, i: int) -> tuple[Node, int]:
    start = i
    i += 1
    name_start = i
    while i < len(s) and s[i] not in ",}":
        i += 1
    name = s[name_start:i].strip()
    if not name:
        raise IcuError(f"인자 이름이 비었습니다 (위치 {start})")
    if i >= len(s):
        raise IcuError(f"'{name}' 인자가 닫히지 않았습니다")
    if s[i] == "}":
        return Node("arg", name=name), i + 1
    i += 1  # comma
    type_start = i
    while i < len(s) and s[i] not in ",}":
        i += 1
    arg_type = s[type_start:i].strip()
    if not arg_type:
        raise IcuError(f"'{name}' 의 타입이 비었습니다")
    if s[i] == "}":
        return Node("arg", name=name, type=arg_type), i + 1
    i += 1  # comma
    if arg_type in _PLURAL_TYPES or arg_type == "select":
        return _parse_plural(s, i, name, arg_type)
    style_start = i
    depth = 0
    while i < len(s):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            if depth == 0:
                return Node("arg", name=name, type=arg_type, style=s[style_start:i]), i + 1
            depth -= 1
        i += 1
    raise IcuError(f"'{name}' 의 스타일이 닫히지 않았습니다")


def _parse_plural(s: str, i: int, name: str, arg_type: str) -> tuple[Node, int]:
    node = Node("arg", name=name, type=arg_type)
    i = _skip_ws(s, i)
    if s.startswith("offset:", i):
        i += len("offset:")
        i = _skip_ws(s, i)
        number_start = i
        while i < len(s) and (s[i].isdigit() or s[i] in "+-"):
            i += 1
        try:
            node.offset = int(s[number_start:i])
        except ValueError as exc:
            raise IcuError(f"'{name}' 의 offset 이 숫자가 아닙니다") from exc
        i = _skip_ws(s, i)
    while i < len(s) and s[i] != "}":
        key_start = i
        while i < len(s) and s[i] != "{":
            if s[i] == "}":
                break
            i += 1
        key = s[key_start:i].strip()
        i = _skip_ws(s, i)
        if i >= len(s) or s[i] != "{":
            raise IcuError(f"'{name}' 의 '{key}' 뒤에 메시지가 없습니다")
        children, i = _parse_message(s, i + 1, in_plural=arg_type in _PLURAL_TYPES)
        if i >= len(s) or s[i] != "}":
            raise IcuError(f"'{name}' 의 '{key}' 가 닫히지 않았습니다")
        i += 1
        if not key:
            raise IcuError(f"'{name}' 에 빈 범주 키가 있습니다")
        if key in node.options:
            raise IcuError(f"'{name}' 에 '{key}' 범주가 두 번 있습니다")
        node.options[key] = children
        i = _skip_ws(s, i)
    if i >= len(s):
        raise IcuError(f"'{name}' 가 닫히지 않았습니다")
    if not node.options:
        raise IcuError(f"'{name}' 에 범주가 하나도 없습니다")
    return node, i + 1


def parse(text: str) -> list[Node]:
    if text is None:
        raise IcuError("빈 메시지")
    nodes, index = _parse_message(text, 0, top=True)
    if index != len(text):
        raise IcuError("메시지 뒤에 읽지 못한 글자가 있습니다")
    return nodes


def collect(nodes: list[Node], structure: Structure | None = None,
            *, parent: str = "") -> Structure:
    structure = structure or Structure()

    def walk(items: list[Node], plural_parent: str) -> None:
        for node in items:
            if node.kind != "arg":
                continue
            previous = structure.args.get(node.name)
            if previous is None:
                structure.args[node.name] = node.type or "simple"
            elif previous != (node.type or "simple") and node.type:
                structure.errors.append(
                    f"'{node.name}' 가 {previous} 와 {node.type} 두 타입으로 쓰입니다")
            if node.type in _PLURAL_TYPES:
                keys = list(node.options)
                if node.name in structure.options:
                    structure.errors.append(f"'{node.name}' 복수형이 두 번 정의됩니다")
                structure.options[node.name] = keys
                structure.offsets[node.name] = node.offset
                for key, children in node.options.items():
                    walk(children, node.name)
            elif node.type == "select":
                structure.options[node.name] = list(node.options)
                for children in node.options.values():
                    walk(children, plural_parent)
            elif node.options:
                for children in node.options.values():
                    walk(children, plural_parent)

    walk(nodes, parent)
    return structure


def structure(text: str) -> Structure:
    nodes = parse(text)
    return collect(nodes)


def categories(text: str, argument: str | None = None) -> set[str]:
    found = structure(text)
    if argument:
        return set(found.options.get(argument, []))
    out: set[str] = set()
    for keys in found.options.values():
        out.update(keys)
    return out


def has_plural(text: str) -> bool:
    try:
        found = structure(text)
    except IcuError:
        return False
    return any(t in _PLURAL_TYPES for t in found.args.values())


def plural_arguments(text: str) -> list[str]:
    try:
        found = structure(text)
    except IcuError:
        return []
    return [name for name, arg_type in found.args.items() if arg_type in _PLURAL_TYPES]


def _flatten(nodes: list[Node]) -> str:
    out: list[str] = []
    for node in nodes:
        if node.kind == "literal":
            out.append(node.text)
        else:
            out.append("{" + node.name + "}")
    return "".join(out)


def branch_texts(text: str) -> dict[str, dict[str, str]]:
    """복수형/선택 인자의 범주별 '글자만' — 범주마다 구조를 따로 견주기 위해."""
    try:
        nodes = parse(text)
    except IcuError:
        return {}
    out: dict[str, dict[str, str]] = {}
    for node in nodes:
        if node.kind == "arg" and node.type in ("plural", "selectordinal", "select"):
            out[node.name] = {key: _flatten(children) for key, children in node.options.items()}
    return out
