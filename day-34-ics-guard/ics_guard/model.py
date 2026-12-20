"""iCalendar 의 최소 자료 구조 — 컴포넌트 트리와 속성 한 줄."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Property:
    name: str
    params: list[tuple[str, list[str]]] = field(default_factory=list)
    value: str = ""
    line: int = 0

    def param(self, name: str) -> list[str] | None:
        name = name.upper()
        for key, values in self.params:
            if key == name:
                return values
        return None

    def param_one(self, name: str) -> str | None:
        values = self.param(name)
        return values[0] if values else None

    def copy(self) -> "Property":
        return Property(self.name, [(k, list(v)) for k, v in self.params], self.value, self.line)


@dataclass
class Component:
    name: str
    props: list[Property] = field(default_factory=list)
    children: list["Component"] = field(default_factory=list)
    line: int = 0
    parent: "Component | None" = field(default=None, repr=False)

    def get(self, name: str) -> Property | None:
        name = name.upper()
        for p in self.props:
            if p.name == name:
                return p
        return None

    def all(self, name: str) -> list[Property]:
        name = name.upper()
        return [p for p in self.props if p.name == name]

    def value(self, name: str) -> str | None:
        p = self.get(name)
        return p.value if p is not None else None

    def walk(self, name: str | None = None):
        if name is None or self.name == name.upper():
            yield self
        for child in self.children:
            yield from child.walk(name)

    def add(self, prop: Property) -> None:
        self.props.append(prop)


def unescape_text(value: str) -> str:
    """RFC 5545 TEXT 값 풀기: \\n \\N → 줄바꿈, \\, \\; \\\\ → 글자."""
    out: list[str] = []
    i = 0
    n = len(value)
    while i < n:
        ch = value[i]
        if ch == "\\" and i + 1 < n:
            nxt = value[i + 1]
            if nxt in ("n", "N"):
                out.append("\n")
            elif nxt in (",", ";", "\\", ":"):
                out.append(nxt)
            else:
                out.append("\\" + nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def escape_text(value: str) -> str:
    return (value.replace("\\", "\\\\").replace("\n", "\\n")
            .replace(",", "\\,").replace(";", "\\;"))
