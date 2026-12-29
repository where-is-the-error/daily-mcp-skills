"""구문 트리 — 파서가 만든 노드. 해석(resolve)은 model.py 가 한다."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Aggregate:
    """옵션의 aggregate 값 `{ ... }` — 원문을 그대로 들고 있는다."""
    text: str


@dataclass
class EIdent:
    """식별자 값 (true/false 외 enum 이름 등)."""
    name: str


@dataclass
class Option:
    name: str
    value: object
    line: int
    col: int = 1

    def is_name(self, *names: str) -> bool:
        return self.name in names


@dataclass
class ImportNode:
    path: str
    modifier: str | None
    line: int
    end_line: int


@dataclass
class ReservedNode:
    ranges: list[tuple[int, int | None]] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    line: int = 1
    end_line: int = 1


@dataclass
class FieldNode:
    name: str
    number: int
    type_str: str
    label: str | None = None          # "repeated" | "optional" | "required" | None
    options: list[Option] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    col: int = 1
    comment: str = ""
    is_map: bool = False
    map_key: str | None = None
    map_value: str | None = None
    in_oneof: str | None = None
    group: bool = False


@dataclass
class OneofNode:
    name: str
    fields: list[FieldNode] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class EnumValueNode:
    name: str
    number: int
    options: list[Option] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class EnumNode:
    name: str
    values: list[EnumValueNode] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)
    reserved: list[ReservedNode] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class MessageNode:
    name: str
    fields: list[FieldNode] = field(default_factory=list)
    oneofs: list[OneofNode] = field(default_factory=list)
    messages: list["MessageNode"] = field(default_factory=list)
    enums: list[EnumNode] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)
    reserved: list[ReservedNode] = field(default_factory=list)
    extensions: list[ReservedNode] = field(default_factory=list)
    extends: list["ExtendNode"] = field(default_factory=list)
    groups: list[FieldNode] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class MethodNode:
    name: str
    input_type: str
    output_type: str
    client_streaming: bool = False
    server_streaming: bool = False
    options: list[Option] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class ServiceNode:
    name: str
    methods: list[MethodNode] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class ExtendNode:
    target: str
    fields: list[FieldNode] = field(default_factory=list)
    line: int = 1
    end_line: int = 1
    comment: str = ""


@dataclass
class FileNode:
    path: str
    source: str
    syntax: str | None = None          # "proto2" | "proto3" | None
    syntax_line: int = 0
    edition: str | None = None
    package: str = ""
    package_line: int = 0
    imports: list[ImportNode] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)
    messages: list[MessageNode] = field(default_factory=list)
    enums: list[EnumNode] = field(default_factory=list)
    services: list[ServiceNode] = field(default_factory=list)
    extends: list[ExtendNode] = field(default_factory=list)

    @property
    def is_proto3(self) -> bool:
        return self.syntax == "proto3"

    @property
    def is_proto2(self) -> bool:
        return self.syntax == "proto2" or (self.syntax is None and self.edition is None)

    @property
    def is_editions(self) -> bool:
        return self.edition is not None
