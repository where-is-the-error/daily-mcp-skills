"""위치를 기억하는 JSON 파서 — IAM 정책 문서용.

`json.loads` 는 같은 키가 두 번 나오면 조용히 뒤 값으로 덮고, 어디에 있었는지도
남기지 않는다. 정책 문서는 키 하나가 빠지거나 두 번 쓰이면 뜻이 달라지므로
여기서는 직접 읽어 **줄·열·중복 키**를 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class JsonPosError(ValueError):
    """JSON 문법 오류 — 줄·열을 함께 들고 다닌다."""

    def __init__(self, message: str, line: int, col: int, kind: str = "syntax") -> None:
        self.message = message
        self.line = line
        self.col = col
        self.kind = kind  # syntax | trailing | empty | root
        super().__init__(f"{message} (line {line} column {col})")


@dataclass
class Node:
    kind: str                      # object · array · string · number · bool · null
    value: Any                     # 평범한 파이썬 값 (중복 키는 뒤 값)
    line: int
    col: int
    pairs: list[tuple[str, int, "Node"]] | None = None   # object: (key, key_line, value node)
    items: list["Node"] | None = None                    # array
    duplicates: list[tuple[str, int]] = field(default_factory=list)  # (key, dup line)

    def get(self, key: str) -> tuple[str, int, "Node"] | None:
        """마지막으로 나온 키의 (key, key_line, value node)."""
        if self.kind != "object" or not self.pairs:
            return None
        found = None
        for k, line, node in self.pairs:
            if k == key:
                found = (k, line, node)
        return found

    def has(self, key: str) -> bool:
        return self.get(key) is not None

    def keys(self) -> list[str]:
        seen: list[str] = []
        for k, _line, _node in self.pairs or []:
            if k not in seen:
                seen.append(k)
        return seen

    def to_plain(self) -> Any:
        if self.kind == "object":
            out: dict[str, Any] = {}
            for k, _line, node in self.pairs or []:
                out[k] = node.to_plain()
            return out
        if self.kind == "array":
            return [item.to_plain() for item in self.items or []]
        return self.value


class _Parser:
    def __init__(self, text: str) -> None:
        self.s = text
        self.n = len(text)
        self.i = 0
        self.line = 1
        self.col = 1

    # -------------------------------------------------------------- 위치
    def _advance(self, count: int = 1) -> None:
        for _ in range(count):
            if self.i >= self.n:
                return
            ch = self.s[self.i]
            self.i += 1
            if ch == "\n":
                self.line += 1
                self.col = 1
            else:
                self.col += 1

    def _peek(self) -> str:
        return self.s[self.i] if self.i < self.n else ""

    def _ws(self) -> None:
        while self.i < self.n and self.s[self.i] in " \t\r\n":
            self._advance()

    def _err(self, message: str, kind: str = "syntax") -> JsonPosError:
        return JsonPosError(message, self.line, self.col, kind)

    # -------------------------------------------------------------- 값
    def parse(self) -> Node:
        self._ws()
        if self.i >= self.n:
            raise JsonPosError("문서가 비었다", 1, 1, "empty")
        node = self._value()
        self._ws()
        if self.i < self.n:
            raise self._err("JSON 값 뒤에 다른 내용이 붙었다", "trailing")
        return node

    def _value(self) -> Node:
        self._ws()
        ch = self._peek()
        if ch == "":
            raise self._err("값이 오다가 문서가 끝났다")
        if ch == "{":
            return self._object()
        if ch == "[":
            return self._array()
        if ch == '"':
            line, col = self.line, self.col
            text = self._string()
            return Node("string", text, line, col)
        if ch in "-0123456789":
            return self._number()
        if self.s.startswith("true", self.i):
            line, col = self.line, self.col
            self._advance(4)
            return Node("bool", True, line, col)
        if self.s.startswith("false", self.i):
            line, col = self.line, self.col
            self._advance(5)
            return Node("bool", False, line, col)
        if self.s.startswith("null", self.i):
            line, col = self.line, self.col
            self._advance(4)
            return Node("null", None, line, col)
        raise self._err(f"값이 올 수 없는 문자 {ch!r}")

    def _object(self) -> Node:
        line, col = self.line, self.col
        self._advance()  # {
        pairs: list[tuple[str, int, Node]] = []
        duplicates: list[tuple[str, int]] = []
        seen: set[str] = set()
        self._ws()
        if self._peek() == "}":
            self._advance()
            return Node("object", {}, line, col, pairs=pairs, duplicates=duplicates)
        while True:
            self._ws()
            if self._peek() != '"':
                raise self._err("객체 키는 따옴표로 감싼 문자열이어야 한다")
            key_line = self.line
            key = self._string()
            self._ws()
            if self._peek() != ":":
                raise self._err(f"키 {key!r} 뒤에 : 가 없다")
            self._advance()
            node = self._value()
            if key in seen:
                duplicates.append((key, key_line))
            seen.add(key)
            pairs.append((key, key_line, node))
            self._ws()
            ch = self._peek()
            if ch == ",":
                self._advance()
                continue
            if ch == "}":
                self._advance()
                break
            raise self._err("객체 안에서 , 또는 } 가 와야 한다")
        plain: dict[str, Any] = {}
        for k, _kl, node in pairs:
            plain[k] = node.to_plain()
        return Node("object", plain, line, col, pairs=pairs, duplicates=duplicates)

    def _array(self) -> Node:
        line, col = self.line, self.col
        self._advance()  # [
        items: list[Node] = []
        self._ws()
        if self._peek() == "]":
            self._advance()
            return Node("array", [], line, col, items=items)
        while True:
            items.append(self._value())
            self._ws()
            ch = self._peek()
            if ch == ",":
                self._advance()
                continue
            if ch == "]":
                self._advance()
                break
            raise self._err("배열 안에서 , 또는 ] 가 와야 한다")
        return Node("array", [item.to_plain() for item in items], line, col, items=items)

    def _string(self) -> str:
        # 여는 따옴표에서 시작
        self._advance()
        out: list[str] = []
        while True:
            if self.i >= self.n:
                raise self._err("문자열이 닫히기 전에 문서가 끝났다")
            ch = self.s[self.i]
            if ch == '"':
                self._advance()
                break
            if ch == "\\":
                self._advance()
                if self.i >= self.n:
                    raise self._err("이스케이프가 닫히지 않았다")
                esc = self.s[self.i]
                if esc == "u":
                    hexs = self.s[self.i + 1:self.i + 5]
                    if len(hexs) < 4 or any(c not in "0123456789abcdefABCDEF" for c in hexs):
                        raise self._err("\\u 이스케이프는 16진수 4자리여야 한다")
                    out.append(chr(int(hexs, 16)))
                    self._advance(5)
                    continue
                mapping = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f",
                           "n": "\n", "r": "\r", "t": "\t"}
                if esc not in mapping:
                    raise self._err(f"모르는 이스케이프 \\{esc}")
                out.append(mapping[esc])
                self._advance()
                continue
            if ord(ch) < 0x20:
                raise self._err("문자열 안에 제어 문자(줄바꿈 등)가 그대로 있다")
            out.append(ch)
            self._advance()
        return "".join(out)

    def _number(self) -> Node:
        line, col = self.line, self.col
        start = self.i
        if self._peek() == "-":
            self._advance()
        if self._peek() == "0":
            self._advance()
        else:
            while self._peek().isdigit():
                self._advance()
        is_float = False
        if self._peek() == ".":
            is_float = True
            self._advance()
            while self._peek().isdigit():
                self._advance()
        peek = self._peek()
        if peek != "" and peek in "eE":
            is_float = True
            self._advance()
            if self._peek() != "" and self._peek() in "+-":
                self._advance()
            while self._peek().isdigit():
                self._advance()
        token = self.s[start:self.i]
        try:
            value = float(token) if is_float else int(token)
        except ValueError:
            raise self._err(f"숫자 표기가 잘못됐다: {token!r}") from None
        return Node("number", value, line, col)


def loads_pos(text: str) -> Node:
    """JSON 텍스트를 위치와 함께 읽는다. 문법 오류는 JsonPosError."""
    return _Parser(text).parse()


def to_plain(node: Node) -> Any:
    return node.to_plain()
