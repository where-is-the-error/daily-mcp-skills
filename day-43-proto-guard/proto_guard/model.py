"""디스크립터 모델 — 파싱한 파일에서 심볼 표·타입 해석·JSON 이름·와이어 분류를 만든다.

외부 protoc 을 부르지 않고 protobuf 의 이름 해석 규칙(가장 안쪽 스코프부터 바깥으로)과
import 가시성(직접 import + 그 파일의 public import 사슬)을 직접 구현한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import ast

SCALARS = (
    "double", "float", "int32", "int64", "uint32", "uint64", "sint32", "sint64",
    "fixed32", "fixed64", "sfixed32", "sfixed64", "bool", "string", "bytes",
)
SCALAR_SET = set(SCALARS)
INT_TYPES = {"int32", "int64", "uint32", "uint64", "sint32", "sint64",
             "fixed32", "fixed64", "sfixed32", "sfixed64"}
SIGNED_INT_TYPES = {"int32", "int64", "sint32", "sint64", "sfixed32", "sfixed64"}
UNSIGNED_INT_TYPES = {"uint32", "uint64", "fixed32", "fixed64"}
FLOAT_TYPES = {"double", "float"}
MAP_KEY_SCALARS = {"int32", "int64", "uint32", "uint64", "sint32", "sint64",
                   "fixed32", "fixed64", "sfixed32", "sfixed64", "bool", "string"}
INT32_TYPES = {"int32", "uint32", "sint32", "fixed32", "sfixed32"}
INT64_TYPES = {"int64", "uint64", "sint64", "fixed64", "sfixed64"}
TIMESTAMP = "google.protobuf.Timestamp"
DURATION = "google.protobuf.Duration"
FIELD_MASK = "google.protobuf.FieldMask"
EMPTY = "google.protobuf.Empty"
OPERATION = "google.longrunning.Operation"

# 직접 파일이 없어도 아는 well-known 타입 (import 는 허용 목록으로 통과시킨다)
WKT_SYMBOLS: dict[str, str] = {
    "google.protobuf.Timestamp": "message",
    "google.protobuf.Duration": "message",
    "google.protobuf.Empty": "message",
    "google.protobuf.Any": "message",
    "google.protobuf.FieldMask": "message",
    "google.protobuf.Struct": "message",
    "google.protobuf.Value": "message",
    "google.protobuf.ListValue": "message",
    "google.protobuf.DoubleValue": "message",
    "google.protobuf.FloatValue": "message",
    "google.protobuf.Int64Value": "message",
    "google.protobuf.UInt64Value": "message",
    "google.protobuf.Int32Value": "message",
    "google.protobuf.UInt32Value": "message",
    "google.protobuf.BoolValue": "message",
    "google.protobuf.StringValue": "message",
    "google.protobuf.BytesValue": "message",
    "google.protobuf.FileOptions": "message",
    "google.protobuf.MessageOptions": "message",
    "google.protobuf.FieldOptions": "message",
    "google.protobuf.OneofOptions": "message",
    "google.protobuf.EnumOptions": "message",
    "google.protobuf.EnumValueOptions": "message",
    "google.protobuf.ServiceOptions": "message",
    "google.protobuf.MethodOptions": "message",
    "google.protobuf.ExtensionRangeOptions": "message",
    "google.protobuf.NullValue": "enum",
    "google.rpc.Status": "message",
    "google.rpc.Code": "enum",
    "google.rpc.ErrorInfo": "message",
    "google.rpc.BadRequest": "message",
    "google.rpc.DebugInfo": "message",
    "google.rpc.RetryInfo": "message",
    "google.rpc.QuotaFailure": "message",
    "google.rpc.PreconditionFailure": "message",
    "google.longrunning.Operation": "message",
    "google.type.Date": "message",
    "google.type.DateTime": "message",
    "google.type.TimeOfDay": "message",
    "google.type.Money": "message",
    "google.type.LatLng": "message",
    "google.type.Color": "message",
    "google.type.DayOfWeek": "enum",
    "google.type.Month": "enum",
}

EXTERNAL_IMPORT_PREFIXES = (
    "google/protobuf/", "google/api/", "google/rpc/", "google/type/",
    "google/longrunning/", "google/iam/", "google/logging/",
)

WIRE_ENCODING = {
    "int32": "varint", "int64": "varint", "uint32": "varint", "uint64": "varint",
    "sint32": "zigzag", "sint64": "zigzag", "bool": "varint",
    "fixed64": "i64", "sfixed64": "i64", "double": "i64",
    "fixed32": "i32", "sfixed32": "i32", "float": "i32",
    "string": "bytes", "bytes": "bytes", "enum": "varint",
    "message": "bytes", "map": "bytes", "group": "group",
}

# 와이어 계열이 같아 파싱은 되지만 값 범위·의미가 바뀌는 쌍 (compat-reference 표)
ROLLOUT_PAIRS = [
    {"int32", "int64", "uint32", "uint64", "bool"},
    {"sint32", "sint64"},
    {"fixed32", "sfixed32"},
    {"fixed64", "sfixed64"},
    {"string", "bytes"},
]


def to_json_name(name: str) -> str:
    out: list[str] = []
    cap = False
    for ch in name:
        if ch == "_":
            cap = True
        elif cap:
            out.append(ch.upper())
            cap = False
        else:
            out.append(ch)
    return "".join(out)


@dataclass
class Field:
    name: str
    number: int
    type_str: str
    label: str                      # "singular" | "optional" | "required" | "repeated" | "map"
    explicit_optional: bool
    oneof: str | None
    is_map: bool
    map_key: str | None
    map_value: str | None
    options: list[ast.Option]
    line: int
    col: int
    comment: str
    file_path: str
    message: "Message | None" = None
    resolved_kind: str | None = None      # "scalar" | "message" | "enum" | "map" | "group"
    resolved_type: str | None = None      # 스칼라 이름 또는 전체 이름
    visible: bool = True
    json_name: str = ""
    explicit_json_name: str | None = None
    map_key_kind: str | None = None
    map_key_valid: bool = True
    map_value_kind: str | None = None
    map_value_type: str | None = None
    map_value_visible: bool = True
    node: ast.FieldNode | None = None

    # ------------------------------------------------------------- 옵션
    def option(self, name: str):
        for opt in self.options:
            if opt.name == name:
                return opt.value
        return None

    def has_option(self, name: str) -> bool:
        return any(opt.name == name for opt in self.options)

    def is_proto3_explicit_optional(self) -> bool:
        return self.explicit_optional

    def is_repeated(self) -> bool:
        return self.label == "repeated"

    def is_message(self) -> bool:
        return self.resolved_kind == "message"

    def is_enum(self) -> bool:
        return self.resolved_kind == "enum"

    def is_scalar(self) -> bool:
        return self.resolved_kind == "scalar"

    def scalar_type(self) -> str | None:
        if self.is_map:
            return "map"
        return self.resolved_type if self.resolved_kind == "scalar" else None

    def type_label(self) -> str:
        """와이어 분류용 — 스칼라 이름 / enum / message / map / group / unknown."""
        if self.is_map:
            return "map"
        if self.resolved_kind in ("message", "enum", "scalar"):
            return self.resolved_type if self.resolved_kind == "scalar" else self.resolved_kind
        return "unknown"

    def wire(self) -> str:
        if self.is_map:
            return "bytes"
        if self.resolved_kind == "enum":
            return "varint"
        if self.resolved_kind == "message":
            return "bytes"
        if self.resolved_kind == "scalar":
            return WIRE_ENCODING.get(self.resolved_type, "unknown")
        if self.resolved_kind == "group":
            return "group"
        return "unknown"

    def field_behaviors(self) -> list[str]:
        values: list[str] = []
        for opt in self.options:
            if opt.name != "(google.api.field_behavior)":
                continue
            value = opt.value
            items = value if isinstance(value, list) else [value]
            for item in items:
                if isinstance(item, ast.EIdent):
                    values.append(item.name)
                elif isinstance(item, str):
                    values.append(item)
        return values

    def json_option(self):
        for opt in self.options:
            if opt.name == "json_name":
                return opt.value
        return None

    def default_option(self):
        for opt in self.options:
            if opt.name == "default":
                return opt.value
        return None

    def deprecated(self) -> bool:
        return self.option("deprecated") is True

    def extend_behavior(self) -> str:
        return ""


@dataclass
class Oneof:
    name: str
    fields: list[Field]
    options: list[ast.Option]
    line: int
    end_line: int
    comment: str


@dataclass
class Message:
    fq_name: str
    name: str
    file_path: str
    parent: "Message | None"
    line: int
    end_line: int
    comment: str
    fields: list[Field] = field(default_factory=list)
    oneofs: list[Oneof] = field(default_factory=list)
    nested_messages: list["Message"] = field(default_factory=list)
    nested_enums: list["Enum"] = field(default_factory=list)
    options: list[ast.Option] = field(default_factory=list)
    reserved_ranges: list[tuple[int, int | None]] = field(default_factory=list)
    reserved_names: set[str] = field(default_factory=set)
    extensions: list[tuple[int, int | None]] = field(default_factory=list)
    node: ast.MessageNode | None = None

    def option(self, name: str):
        for opt in self.options:
            if opt.name == name:
                return opt.value
        return None

    def has_option(self, name: str) -> bool:
        return any(opt.name == name for opt in self.options)

    def field_by_name(self, name: str) -> Field | None:
        for fld in self.fields:
            if fld.name == name:
                return fld
        return None

    def field_by_number(self, number: int) -> Field | None:
        for fld in self.fields:
            if fld.number == number:
                return fld
        return None

    def reserved_contains(self, number: int) -> bool:
        for start, end in self.reserved_ranges:
            if number >= start and (end is None or number <= end):
                return True
        return False

    def oneof_names(self) -> list[str]:
        return [o.name for o in self.oneofs]


@dataclass
class EnumValue:
    name: str
    number: int
    options: list[ast.Option]
    line: int
    comment: str

    def option(self, name: str):
        for opt in self.options:
            if opt.name == name:
                return opt.value
        return None

    def deprecated(self) -> bool:
        return self.option("deprecated") is True


@dataclass
class Enum:
    fq_name: str
    name: str
    file_path: str
    parent: Message | None
    values: list[EnumValue]
    options: list[ast.Option]
    reserved_ranges: list[tuple[int, int | None]]
    reserved_names: set[str]
    line: int
    end_line: int
    comment: str
    node: ast.EnumNode | None = None

    def option(self, name: str):
        for opt in self.options:
            if opt.name == name:
                return opt.value
        return None

    @property
    def allow_alias(self) -> bool:
        return self.option("allow_alias") is True

    def value_by_name(self, name: str) -> EnumValue | None:
        for value in self.values:
            if value.name == name:
                return value
        return None

    def value_by_number(self, number: int) -> EnumValue | None:
        for value in self.values:
            if value.number == number:
                return value
        return None

    def reserved_contains(self, number: int) -> bool:
        for start, end in self.reserved_ranges:
            if number >= start and (end is None or number <= end):
                return True
        return False


@dataclass
class Method:
    name: str
    input_type_str: str
    output_type_str: str
    input_fq: str | None
    output_fq: str | None
    input_kind: str | None
    output_kind: str | None
    input_visible: bool
    output_visible: bool
    client_streaming: bool
    server_streaming: bool
    options: list[ast.Option]
    line: int
    end_line: int
    comment: str
    service: "Service | None" = None

    def option(self, name: str):
        for opt in self.options:
            if opt.name == name:
                return opt.value
        return None

    def deprecated(self) -> bool:
        return self.option("deprecated") is True

    def http_rule(self) -> tuple[str, str, str] | None:
        """(verb, path, body) — `(google.api.http)` aggregate 에서 뽑는다."""
        value = self.option("(google.api.http)")
        if not isinstance(value, ast.Aggregate):
            return None
        import re
        text = value.text
        body = ""
        bm = re.search(r'\bbody\s*:\s*"([^"]*)"', text)
        if bm:
            body = bm.group(1)
        for verb in ("get", "post", "put", "patch", "delete"):
            m = re.search(r'\b' + verb + r'\s*:\s*"([^"]*)"', text)
            if m:
                return verb, m.group(1), body
        return None


@dataclass
class Service:
    fq_name: str
    name: str
    file_path: str
    methods: list[Method]
    options: list[ast.Option]
    line: int
    end_line: int
    comment: str
    node: ast.ServiceNode | None = None

    def option(self, name: str):
        for opt in self.options:
            if opt.name == name:
                return opt.value
        return None


@dataclass
class FileInfo:
    path: str
    node: ast.FileNode
    syntax: str                 # "proto2" | "proto3" | "editions" | "invalid"
    edition: str | None
    package: str
    imports: list[ast.ImportNode]
    messages: list[Message]
    enums: list[Enum]
    services: list[Service]
    depends: list[str] = field(default_factory=list)          # 번들 안에서 찾은 import 경로
    parse_error: str | None = None
    parse_error_line: int = 0
    parse_error_col: int = 0
    error_line: int = 0


@dataclass
class Model:
    files: dict[str, FileInfo] = field(default_factory=dict)
    messages: dict[str, Message] = field(default_factory=dict)
    enums: dict[str, Enum] = field(default_factory=dict)
    services: dict[str, Service] = field(default_factory=dict)
    duplicates: list[dict] = field(default_factory=list)
    parse_errors: dict[str, tuple[str, int, int]] = field(default_factory=dict)
    _visible: dict[str, set[str]] = field(default_factory=dict)

    # ------------------------------------------------------------- 조회
    def message(self, fq_or_name: str) -> Message | None:
        if fq_or_name in self.messages:
            return self.messages[fq_or_name]
        for msg in self.messages.values():
            if msg.name == fq_or_name:
                return msg
        return None

    def enum(self, fq_or_name: str) -> Enum | None:
        if fq_or_name in self.enums:
            return self.enums[fq_or_name]
        for en in self.enums.values():
            if en.name == fq_or_name:
                return en
        return None

    def service(self, fq_or_name: str) -> Service | None:
        if fq_or_name in self.services:
            return self.services[fq_or_name]
        for svc in self.services.values():
            if svc.name == fq_or_name:
                return svc
        return None

    def visible_files(self, path: str) -> set[str]:
        """이 파일이 쓸 수 있는 번들 파일: 자신 + 직접 import + 그 public import 사슬."""
        if path in self._visible:
            return self._visible[path]
        out = {path}
        info = self.files.get(path)
        if info is None:
            self._visible[path] = out
            return out
        for dep in info.depends:
            out.add(dep)
            self._add_public_closure(dep, out)
        self._visible[path] = out
        return out

    def _add_public_closure(self, path: str, out: set[str]) -> None:
        info = self.files.get(path)
        if info is None:
            return
        for imp in info.imports:
            if imp.modifier != "public":
                continue
            target = self._resolve_import_path(info.path, imp.path)
            if target and target not in out:
                out.add(target)
                self._add_public_closure(target, out)

    def _resolve_import_path(self, from_path: str, import_path: str) -> str | None:
        if import_path in self.files:
            return import_path
        # 같은 접두사 아래 상대 경로가 있을 수도
        parts = from_path.split("/")
        for i in range(len(parts) - 1, 0, -1):
            cand = "/".join(parts[:i]) + "/" + import_path
            if cand in self.files:
                return cand
        return None

    def resolve(self, ref: str, scope: str, file_path: str,
                extra: dict[str, str] | None = None) -> tuple[str | None, str | None, bool]:
        """타입 참조 → (kind, fq_or_scalar, visible). 못 찾으면 (None, None, True)."""
        if ref in SCALAR_SET:
            return "scalar", ref, True
        candidates: list[str] = []
        if ref.startswith("."):
            candidates.append(ref[1:])
        else:
            parts = scope.split(".") if scope else []
            for i in range(len(parts), -1, -1):
                prefix = ".".join(parts[:i])
                candidates.append(prefix + "." + ref if prefix else ref)
        visible = self.visible_files(file_path)
        for cand in candidates:
            if cand in self.messages:
                msg = self.messages[cand]
                return "message", cand, msg.file_path in visible
            if cand in self.enums:
                en = self.enums[cand]
                return "enum", cand, en.file_path in visible
            if cand in WKT_SYMBOLS:
                return WKT_SYMBOLS[cand], cand, True
            if extra and cand in extra:
                return extra[cand], cand, True
        return None, None, True


# ---------------------------------------------------------------------- 빌드


def _norm_label(file_syntax: str, node: ast.FieldNode, in_oneof: bool) -> tuple[str, bool]:
    """(label, explicit_optional) — proto3 일반 필드는 singular."""
    raw = node.label
    if node.is_map:
        return "map", False
    if in_oneof:
        return ("repeated" if raw == "repeated" else ("optional" if raw == "optional" else "singular")), False
    if raw == "repeated":
        return "repeated", False
    if raw == "required":
        return "required", False
    if raw == "optional":
        if file_syntax == "proto3":
            return "optional", True
        return "optional", False
    return "singular", False


def _make_fields(file_syntax: str, node_fields: list[ast.FieldNode], file_path: str,
                 message: Message | None, scope: str, model: Model,
                 oneof: str | None = None) -> list[Field]:
    out: list[Field] = []
    for nf in node_fields:
        label, explicit_optional = _norm_label(file_syntax, nf, oneof is not None)
        fld = Field(
            name=nf.name, number=nf.number, type_str=nf.type_str, label=label,
            explicit_optional=explicit_optional, oneof=oneof or nf.in_oneof, is_map=nf.is_map,
            map_key=nf.map_key, map_value=nf.map_value, options=list(nf.options),
            line=nf.line, col=nf.col, comment=nf.comment, file_path=file_path,
            message=message, node=nf,
        )
        if nf.group:
            fld.resolved_kind = "group"
            fld.resolved_type = "group"
        elif nf.is_map:
            fld.resolved_kind = "map"
            fld.resolved_type = "map"
            key = nf.map_key or ""
            fld.map_key_kind = key if key in SCALAR_SET else "other"
            fld.map_key_valid = key in MAP_KEY_SCALARS
            vkind, vtype, vvis = model.resolve(nf.map_value or "", scope, file_path)
            fld.map_value_kind = vkind
            fld.map_value_type = vtype
            fld.map_value_visible = vvis
        else:
            kind, fq, vis = model.resolve(nf.type_str, scope, file_path)
            fld.resolved_kind = kind
            fld.resolved_type = fq
            fld.visible = vis
        explicit = fld.json_option()
        if isinstance(explicit, str):
            fld.explicit_json_name = explicit
            fld.json_name = explicit
        else:
            if explicit is not None:
                fld.explicit_json_name = str(explicit)
                fld.json_name = str(explicit)
            else:
                fld.json_name = to_json_name(nf.name)
        out.append(fld)
    return out


def _reserved_lists(nodes: list[ast.ReservedNode]) -> tuple[list[tuple[int, int | None]], set[str]]:
    ranges: list[tuple[int, int | None]] = []
    names: set[str] = set()
    for node in nodes:
        ranges.extend(node.ranges)
        names.update(node.names)
    return ranges, names


def build_model(nodes: dict[str, ast.FileNode],
                parse_errors: dict[str, tuple[str, int, int]] | None = None) -> Model:
    model = Model(parse_errors=dict(parse_errors or {}))
    # 1) 파일 정보 + 전체 이름 등록
    pending_messages: list[tuple[Message, ast.MessageNode, str]] = []
    pending_enums: list[tuple[Enum, ast.EnumNode, str]] = []

    def syntax_of(node: ast.FileNode) -> str:
        if node.edition is not None:
            return "editions"
        if node.syntax is None:
            return "proto2"
        if node.syntax in ("proto2", "proto3"):
            return node.syntax
        return "invalid"

    for path in sorted(nodes):
        node = nodes[path]
        syntax = syntax_of(node)
        info = FileInfo(path=path, node=node, syntax=syntax, edition=node.edition,
                        package=node.package, imports=list(node.imports),
                        messages=[], enums=[], services=[])
        model.files[path] = info

    def register(kind: str, fq: str, file_path: str, line: int) -> bool:
        table = {"message": model.messages, "enum": model.enums, "service": model.services}[kind]
        if fq in table or fq in model.enums or fq in model.services:
            model.duplicates.append({"fq": fq, "kind": kind, "file": file_path, "line": line})
            return False
        return True

    def walk_message(node: ast.MessageNode, prefix: str, file_path: str,
                     parent: Message | None, info: FileInfo) -> Message:
        fq = f"{prefix}.{node.name}" if prefix else node.name
        first = not any(d["fq"] == fq for d in model.duplicates)
        msg = Message(fq_name=fq, name=node.name, file_path=file_path, parent=parent,
                      line=node.line, end_line=node.end_line, comment=node.comment,
                      options=list(node.options), node=node)
        msg.reserved_ranges, msg.reserved_names = _reserved_lists(node.reserved)
        ext_ranges: list[tuple[int, int | None]] = []
        for ext in node.extensions:
            ext_ranges.extend(ext.ranges)
        msg.extensions = ext_ranges
        if fq in model.messages:
            model.duplicates.append({"fq": fq, "kind": "message", "file": file_path, "line": node.line})
        else:
            model.messages[fq] = msg
        pending_messages.append((msg, node, file_path))
        if parent is None:
            info.messages.append(msg)
        else:
            parent.nested_messages.append(msg)
        for sub in node.messages:
            walk_message(sub, fq, file_path, msg, info)
        for sen in node.enums:
            walk_enum(sen, fq, file_path, msg, info)
        return msg

    def walk_enum(node: ast.EnumNode, prefix: str, file_path: str,
                  parent: Message | None, info: FileInfo) -> Enum:
        fq = f"{prefix}.{node.name}" if prefix else node.name
        ranges, names = _reserved_lists(node.reserved)
        values = [EnumValue(name=v.name, number=v.number, options=list(v.options),
                            line=v.line, comment=v.comment) for v in node.values]
        en = Enum(fq_name=fq, name=node.name, file_path=file_path, parent=parent, values=values,
                  options=list(node.options), reserved_ranges=ranges, reserved_names=names,
                  line=node.line, end_line=node.end_line, comment=node.comment, node=node)
        if fq in model.enums:
            model.duplicates.append({"fq": fq, "kind": "enum", "file": file_path, "line": node.line})
        else:
            model.enums[fq] = en
        pending_enums.append((en, node, file_path))
        if parent is None:
            info.enums.append(en)
        else:
            parent.nested_enums.append(en)
        return en

    for path, info in model.files.items():
        node = info.node
        for m in node.messages:
            walk_message(m, node.package, path, None, info)
        for e in node.enums:
            walk_enum(e, node.package, path, None, info)
        for s in node.services:
            fq = f"{node.package}.{s.name}" if node.package else s.name
            if fq in model.services or fq in model.messages or fq in model.enums:
                model.duplicates.append({"fq": fq, "kind": "service", "file": path, "line": s.line})
            svc = Service(fq_name=fq, name=s.name, file_path=path, methods=[], options=list(s.options),
                          line=s.line, end_line=s.end_line, comment=s.comment, node=s)
            if fq not in model.services:
                model.services[fq] = svc
            info.services.append(svc)

    # 2) import 해석 (번들 파일 찾기)
    for path, info in model.files.items():
        for imp in info.imports:
            target = model._resolve_import_path(path, imp.path)
            if target and target not in info.depends:
                info.depends.append(target)

    # 3) 필드·메서드 타입 해석 (심볼 표가 다 찬 뒤)
    for msg, node, file_path in pending_messages:
        info = model.files[file_path]
        msg.fields = _make_fields(info.syntax, node.fields, file_path, msg, msg.fq_name, model)
        for group_node in node.groups:
            msg.fields.extend(_make_fields(info.syntax, [group_node], file_path, msg, msg.fq_name, model))
        for oneof_node in node.oneofs:
            fields = _make_fields(info.syntax, oneof_node.fields, file_path, msg, msg.fq_name,
                                  model, oneof=oneof_node.name)
            for fld in fields:
                msg.fields.append(fld)
            msg.oneofs.append(Oneof(name=oneof_node.name, fields=fields,
                                    options=list(oneof_node.options), line=oneof_node.line,
                                    end_line=oneof_node.end_line, comment=oneof_node.comment))

    for info in model.files.values():
        node = info.node
        for svc, svc_node in zip(info.services, node.services):
            for mnode in svc_node.methods:
                ikind, ifq, ivis = model.resolve(mnode.input_type, svc.fq_name, info.path)
                okind, ofq, ovis = model.resolve(mnode.output_type, svc.fq_name, info.path)
                svc.methods.append(Method(
                    name=mnode.name, input_type_str=mnode.input_type,
                    output_type_str=mnode.output_type, input_fq=ifq, output_fq=ofq,
                    input_kind=ikind, output_kind=okind, input_visible=ivis, output_visible=ovis,
                    client_streaming=mnode.client_streaming,
                    server_streaming=mnode.server_streaming, options=list(mnode.options),
                    line=mnode.line, end_line=mnode.end_line, comment=mnode.comment, service=svc,
                ))

    # 4) extend 대상 확인용 목록
    model_extend_targets: list[dict[str, Any]] = []
    for path, info in model.files.items():
        for ext in info.node.extends:
            kind, fq, vis = model.resolve(ext.target, info.package, path)
            model_extend_targets.append({"file": path, "line": ext.line, "target": ext.target,
                                         "kind": kind, "fq": fq, "visible": vis})
        for msg, node, file_path in pending_messages:
            if file_path != path:
                continue
            for ext in node.extends:
                kind, fq, vis = model.resolve(ext.target, msg.fq_name, path)
                model_extend_targets.append({"file": path, "line": ext.line, "target": ext.target,
                                             "kind": kind, "fq": fq, "visible": vis})
    model.__dict__["extend_targets"] = model_extend_targets
    # 5) 옵션 확장 이름 → 정의 파일 (예: "(google.api.field_info)" → google/api/field_info.proto)
    option_extensions: dict[str, str] = {}
    for path, info in model.files.items():
        for ext in info.node.extends:
            kind, fq, _ = model.resolve(ext.target, info.package, path)
            if kind == "message" and fq and fq.endswith("Options"):
                for f in ext.fields:
                    key = f"({info.package}.{f.name})" if info.package else f"({f.name})"
                    option_extensions.setdefault(key, path)
    model.__dict__["option_extensions"] = option_extensions
    return model


def extend_targets(model: Model) -> list[dict[str, Any]]:
    return model.__dict__.get("extend_targets", [])
