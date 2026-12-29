"""lint — 파일·메시지·enum·서비스·AIP 설계·JSON 표면 규칙을 건다."""

from __future__ import annotations

import re
from typing import Iterable

from . import ast
from .bundle import Bundle
from .finding import Finding, make_finding
from .model import (
    DURATION, EMPTY, EXTERNAL_IMPORT_PREFIXES, FIELD_MASK, FLOAT_TYPES, INT32_TYPES,
    INT64_TYPES, INT_TYPES, MAP_KEY_SCALARS, OPERATION, SCALAR_SET, TIMESTAMP, WKT_SYMBOLS,
    Enum, Field, Message, Method, Model, Service, to_json_name,
)

LOWER_SNAKE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
UPPER_SNAKE = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$")
UPPER_CAMEL = re.compile(r"^[A-Z][A-Za-z0-9]*$")
LOWER_CAMEL = re.compile(r"^[a-z][A-Za-z0-9]*$")
PACKAGE_PART = re.compile(r"^[a-z][a-z0-9_]*$")
FILE_NAME = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*\.proto$")
VERSION_RE = re.compile(r"^v\d+(?:(?:alpha|beta)\d*)?$")
VERSION_MINOR_RE = re.compile(r"^v\d+[._]\d+")
PATH_VAR_RE = re.compile(r"\{([^{}=]+)(?:=[^{}]*)?\}")

SECRET_HINTS = ("password", "passwd", "secret", "api_key", "private_key",
                "access_token", "refresh_token", "auth_token", "credential")
BARE_UNIT_NAMES = {"size", "length", "width", "height", "weight", "distance"}
UNIT_SUFFIX_TYPES = {
    "_bytes": "int", "_miles": "int", "_meters": "int", "_kilometers": "int",
    "_grams": "int", "_kilograms": "int", "_seconds": "int", "_milliseconds": "int",
    "_minutes": "int", "_hours": "int",
}
MUTATING_PREFIXES = ("Create", "Update", "Delete", "BatchCreate", "BatchUpdate", "BatchDelete")
READ_PREFIXES = ("Get", "List", "BatchGet")


# ---------------------------------------------------------------------- 이름 도우미


def to_snake(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    return s2.lower()


def upper_snake(name: str) -> str:
    return to_snake(name).upper()


def _versioned(item) -> bool:
    return isinstance(item, (ast.Aggregate, ast.EIdent, str, bool, int, float, list))


def _wkt_import_path(fq: str) -> str | None:
    if fq.startswith("google.protobuf."):
        short = fq.split(".")[-1]
        if short in ("Timestamp", "Duration", "Empty", "Any", "FieldMask"):
            return "google/protobuf/" + to_snake(short) + ".proto"
        if short in ("Struct", "Value", "ListValue", "NullValue"):
            return "google/protobuf/struct.proto"
        if short.endswith("Value"):
            return "google/protobuf/wrappers.proto"
        if short.endswith("Options"):
            return "google/protobuf/descriptor.proto"
        return None
    if fq.startswith("google.rpc."):
        short = fq.split(".")[-1]
        if short in ("Status", "Code"):
            return "google/rpc/status.proto"
        return "google/rpc/error_details.proto"
    if fq.startswith("google.longrunning."):
        return "google/longrunning/operations.proto"
    if fq.startswith("google.type."):
        return "google/type/" + to_snake(fq.split(".")[-1]) + ".proto"
    return None


OPTION_IMPORT_HINTS = {
    "(google.api.http)": "google/api/annotations.proto",
    "(google.api.resource)": "google/api/resource.proto",
    "(google.api.field_behavior)": "google/api/field_behavior.proto",
    "(google.api.resource_reference)": "google/api/resource.proto",
    "(google.api.method_signature)": "google/api/client.proto",
    "(google.api.default_host)": "google/api/client.proto",
    "(google.api.oauth_scopes)": "google/api/client.proto",
}
KNOWN_EXTERNAL_IMPORTS = set(OPTION_IMPORT_HINTS.values()) | {
    "google/protobuf/timestamp.proto", "google/protobuf/duration.proto",
    "google/protobuf/empty.proto", "google/protobuf/any.proto",
    "google/protobuf/field_mask.proto", "google/protobuf/struct.proto",
    "google/protobuf/wrappers.proto", "google/protobuf/descriptor.proto",
    "google/rpc/status.proto", "google/rpc/error_details.proto",
    "google/longrunning/operations.proto",
}


# ---------------------------------------------------------------------- 공통 검사


class Linter:
    def __init__(self, bundle: Bundle):
        self.bundle = bundle
        self.model = bundle.model
        self.findings: list[Finding] = []

    def add(self, rule: str, message: str, *, file: str = "", line: int = 1, col: int = 1,
            symbol: str = "") -> None:
        self.findings.append(make_finding(rule, message, file=file, line=line, col=col, symbol=symbol))

    # ------------------------------------------------------------------ 파일
    def lint_read_errors(self) -> None:
        for path, reason in self.bundle.read_errors:
            self.add("file-read-error", f"{path}: {reason}", file=path, line=1)
        for path, (msg, line, col) in sorted(self.bundle.errors.items()):
            self.add("parse-error", msg, file=path, line=line, col=col)

    def lint_syntax(self, info) -> None:
        node = info.node
        if node.edition is not None:
            self.add("edition-partial", f"edition = \"{node.edition}\" — 일부 규칙만 적용합니다",
                     file=info.path, line=node.syntax_line or 1)
        elif node.syntax is None:
            self.add("syntax-missing", "syntax 선언이 없어 proto2 로 해석됩니다",
                     file=info.path, line=1)
        elif node.syntax not in ("proto2", "proto3"):
            self.add("syntax-invalid", f"syntax = \"{node.syntax}\" — proto2/proto3 만",
                     file=info.path, line=node.syntax_line or 1)

    def lint_package(self, info) -> None:
        pkg = info.package
        if not pkg:
            self.add("package-missing", "package 선언이 없습니다", file=info.path,
                     line=info.node.package_line or 1)
            return
        bad = [p for p in pkg.split(".") if not PACKAGE_PART.match(p)]
        if bad:
            self.add("package-style", f"package '{pkg}' 의 {', '.join(bad)} 가 소문자 식별자가 아닙니다",
                     file=info.path, line=info.node.package_line or 1)

    def _used_imports(self, info) -> tuple[set[str], set[str]]:
        """(로컬에서 쓰인 파일 경로 집합, 외부에서 쓰인 import 경로 집합)."""
        model = self.model
        local_used: set[str] = set()
        external_used: set[str] = set()

        def note_path(path: str):
            local = model._resolve_import_path(info.path, path)
            if local:
                local_used.add(local)
            else:
                external_used.add(path)

        def note_type(kind, fq):
            if kind == "message" and fq in model.messages:
                local_used.add(model.messages[fq].file_path)
            elif kind == "enum" and fq in model.enums:
                local_used.add(model.enums[fq].file_path)
            elif fq in WKT_SYMBOLS:
                path = _wkt_import_path(fq)
                if path:
                    note_path(path)

        option_ext = model.__dict__.get("option_extensions", {})
        fq_type_re = re.compile(r"\bgoogle\.[a-z0-9_]+(?:\.[a-z0-9_]+)*\.[A-Z][A-Za-z0-9_]*")

        def note_option(opt: ast.Option):
            base = opt.name[: opt.name.index(")") + 1] if opt.name.startswith("(") and ")" in opt.name else opt.name
            if base in option_ext:
                local_used.add(option_ext[base])
            for hint, path in OPTION_IMPORT_HINTS.items():
                if opt.name == hint or opt.name.startswith(hint + "."):
                    note_path(path)
            if isinstance(opt.value, ast.Aggregate):
                # aggregate 안의 타입 이름 문자열 (예: metadata_type: "google.protobuf.Empty")
                for match in fq_type_re.findall(opt.value.text):
                    wpath = _wkt_import_path(match)
                    if wpath:
                        note_path(wpath)
            elif isinstance(opt.value, list):
                for item in opt.value:
                    if isinstance(item, ast.Aggregate):
                        for match in fq_type_re.findall(item.text):
                            wpath = _wkt_import_path(match)
                            if wpath:
                                note_path(wpath)

        def walk_message(msg: Message):
            for opt in msg.options:
                note_option(opt)
            for fld in msg.fields:
                for opt in fld.options:
                    note_option(opt)
                if fld.is_map:
                    note_type(fld.map_value_kind, fld.map_value_type)
                else:
                    note_type(fld.resolved_kind, fld.resolved_type)
            for oneof in msg.oneofs:
                for opt in oneof.options:
                    note_option(opt)
            for sub in msg.nested_messages:
                walk_message(sub)
            for en in msg.nested_enums:
                for val in en.values:
                    for opt in val.options:
                        note_option(opt)

        for opt in info.node.options:
            note_option(opt)
        for msg in info.messages:
            walk_message(msg)
        for en in info.enums:
            for val in en.values:
                for opt in val.options:
                    note_option(opt)
            for opt in en.options:
                note_option(opt)
        for svc in info.services:
            for opt in svc.options:
                note_option(opt)
            for method in svc.methods:
                for opt in method.options:
                    note_option(opt)
                note_type(method.input_kind, method.input_fq)
                note_type(method.output_kind, method.output_fq)
        for ext in info.node.extends:
            kind, fq, _ = model.resolve(ext.target, info.package, info.path)
            note_type(kind, fq)
            for field_node in ext.fields:
                fkind, ffq, _ = model.resolve(field_node.type_str, info.package, info.path)
                note_type(fkind, ffq)
                if field_node.is_map:
                    vk, vfq, _ = model.resolve(field_node.map_value or "", info.package, info.path)
                    note_type(vk, vfq)
        for msg in info.messages:
            self._extend_types(msg, note_type)
        return local_used, external_used

    def _extend_types(self, msg: Message, note_type) -> None:
        if msg.node is None:
            return
        for ext in msg.node.extends:
            kind, fq, _ = self.model.resolve(ext.target, msg.fq_name, msg.file_path)
            note_type(kind, fq)
            for field_node in ext.fields:
                fkind, ffq, _ = self.model.resolve(field_node.type_str, msg.fq_name, msg.file_path)
                note_type(fkind, ffq)
                if field_node.is_map:
                    vk, vfq, _ = self.model.resolve(field_node.map_value or "", msg.fq_name, msg.file_path)
                    note_type(vk, vfq)
        for sub in msg.nested_messages:
            self._extend_types(sub, note_type)

    def _public_closure(self, path: str) -> set[str]:
        out = {path}
        seen = {path}
        stack = [path]
        while stack:
            cur = stack.pop()
            info = self.model.files.get(cur)
            if info is None:
                continue
            for imp in info.imports:
                if imp.modifier != "public":
                    continue
                target = self.model._resolve_import_path(cur, imp.path)
                if target and target not in seen:
                    seen.add(target)
                    out.add(target)
                    stack.append(target)
        return out

    def lint_imports(self, info) -> None:
        model = self.model
        seen_paths: set[str] = set()
        local_used, external_used = self._used_imports(info)
        for imp in info.imports:
            if imp.path in seen_paths:
                self.add("import-duplicate", f"import \"{imp.path}\" 중복", file=info.path, line=imp.line)
                continue
            seen_paths.add(imp.path)
            if imp.modifier == "weak":
                self.add("import-weak", f"weak import \"{imp.path}\"", file=info.path, line=imp.line)
            target = model._resolve_import_path(info.path, imp.path)
            external = imp.path.startswith(EXTERNAL_IMPORT_PREFIXES)
            if target is None and not external:
                self.add("import-not-found", f"import \"{imp.path}\" 를 묶음에서 찾을 수 없습니다",
                         file=info.path, line=imp.line)
                continue
            if imp.modifier in ("public", "option"):
                continue  # re-export·option 전용 import 는 그 자체가 사용
            if target is not None:
                closure = self._public_closure(target)
                if not (closure & local_used):
                    self.add("import-unused", f"import \"{imp.path}\" 을 이 파일에서 쓰지 않습니다",
                             file=info.path, line=imp.line, symbol=imp.path)
            elif imp.path in KNOWN_EXTERNAL_IMPORTS and imp.path not in external_used:
                self.add("import-unused", f"import \"{imp.path}\" 을 이 파일에서 쓰지 않습니다",
                         file=info.path, line=imp.line, symbol=imp.path)

    def lint_import_cycles(self) -> None:
        model = self.model
        state: dict[str, int] = {}
        stack: list[str] = []
        in_cycle: set[str] = set()

        def dfs(node: str) -> None:
            state[node] = 1
            stack.append(node)
            info = model.files.get(node)
            if info:
                for dep in info.depends:
                    if dep not in model.files:
                        continue
                    if state.get(dep, 0) == 0:
                        dfs(dep)
                    elif state.get(dep) == 1:
                        idx = stack.index(dep)
                        in_cycle.update(stack[idx:])
            stack.pop()
            state[node] = 2

        for path in model.files:
            if state.get(path, 0) == 0:
                dfs(path)
        for path in sorted(in_cycle):
            info = model.files[path]
            line = info.imports[0].line if info.imports else 1
            self.add("import-cycle", "import 순환에 포함됩니다", file=path, line=line)

    def lint_file(self, info) -> None:
        self.lint_syntax(info)
        self.lint_package(info)
        self.lint_imports(info)
        base = info.path.rsplit("/", 1)[-1]
        if not FILE_NAME.match(base):
            self.add("file-name-style", f"파일 이름 '{base}' — lower_snake_case.proto 가 아닙니다",
                     file=info.path, line=1)
        if not (info.messages or info.enums or info.services or info.node.extends):
            self.add("file-empty", "메시지·enum·서비스·extend 선언이 없습니다", file=info.path, line=1)

    def lint_duplicates(self) -> None:
        for dup in self.model.duplicates:
            self.add("duplicate-symbol", f"전체 이름 '{dup['fq']}' 가 중복 정의되었습니다",
                     file=dup["file"], line=dup["line"], symbol=dup["fq"])

    def lint_extend_targets(self) -> None:
        for ext in self.model.__dict__.get("extend_targets", []):
            if ext["kind"] is None:
                self.add("extend-target-unknown", f"extend 대상 '{ext['target']}' 을 찾을 수 없습니다",
                         file=ext["file"], line=ext["line"])
            elif not ext["visible"]:
                self.add("extend-target-unknown", f"extend 대상 '{ext['target']}' 이 import 로 보이지 않습니다",
                         file=ext["file"], line=ext["line"])

    # ------------------------------------------------------------------ reserved
    def _check_reserved(self, file_path: str, line: int, symbol: str,
                        ranges: list[tuple[int, int | None]], allow_zero: bool = False) -> None:
        prev: tuple[int, int | None] | None = None
        for start, end in sorted(ranges, key=lambda r: (r[0], 10 ** 18 if r[1] is None else r[1])):
            if (not allow_zero and start <= 0) or (end is not None and start > end):
                self.add("reserved-range-invalid",
                         f"reserved 범위 {start} to {end if end is not None else 'max'} 가 잘못되었습니다",
                         file=file_path, line=line, symbol=symbol)
            if prev is not None:
                p_start, p_end = prev
                if p_end is None or start <= p_end:
                    self.add("reserved-range-overlap", f"reserved 범위 {start} 이 이전 범위와 겹칩니다",
                             file=file_path, line=line, symbol=symbol)
            if prev is None or (prev[1] is not None and (end is None or end > prev[1])):
                prev = (start, end)

    # ------------------------------------------------------------------ 메시지
    def lint_message(self, msg: Message) -> None:
        info = self.model.files[msg.file_path]
        syntax = info.syntax
        if not msg.fields:
            self.add("message-empty", f"메시지 {msg.name} 에 필드가 없습니다",
                     file=msg.file_path, line=msg.line, symbol=msg.fq_name)
        if not UPPER_CAMEL.match(msg.name):
            self.add("message-name-style", f"'{msg.name}' — UpperCamelCase 가 아닙니다",
                     file=msg.file_path, line=msg.line, symbol=msg.fq_name)
        if not msg.comment:
            self.add("message-no-comment", f"메시지 {msg.name} 에 설명 주석이 없습니다",
                     file=msg.file_path, line=msg.line, symbol=msg.fq_name)

        self._check_reserved(msg.file_path, msg.line, msg.fq_name, msg.reserved_ranges)

        # oneof
        oneof_names: set[str] = set()
        field_names_all = {f.name for f in msg.fields}
        for oneof in msg.oneofs:
            if oneof.name in oneof_names or oneof.name in field_names_all:
                self.add("field-oneof-name-duplicate",
                         f"oneof '{oneof.name}' 이름이 중복이거나 필드 이름과 겹칩니다",
                         file=msg.file_path, line=oneof.line, symbol=msg.fq_name)
            oneof_names.add(oneof.name)
            if not LOWER_SNAKE.match(oneof.name):
                self.add("oneof-name-style", f"oneof '{oneof.name}' — lower_snake_case 가 아닙니다",
                         file=msg.file_path, line=oneof.line, symbol=msg.fq_name)
            if not oneof.fields:
                self.add("oneof-empty", f"oneof '{oneof.name}' 에 필드가 없습니다",
                         file=msg.file_path, line=oneof.line, symbol=f"{msg.fq_name}.{oneof.name}")

        seen_numbers: dict[int, str] = {}
        seen_names: dict[str, int] = {}
        for fld in msg.fields:
            symbol = f"{msg.fq_name}.{fld.name}"
            if not LOWER_SNAKE.match(fld.name):
                self.add("field-name-style", f"'{fld.name}' — lower_snake_case 가 아닙니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            num = fld.number
            if num < 1 or num > 536_870_911:
                self.add("field-number-invalid", f"필드 번호 {num} 이 1~536,870,911 밖입니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            elif 19000 <= num <= 19999:
                self.add("field-number-invalid", f"필드 번호 {num} 이 protobuf 내부 예약 구간 19000~19999 입니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            if msg.reserved_contains(num):
                self.add("field-number-reserved", f"필드 번호 {num} 이 reserved 범위 안입니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            if fld.name in msg.reserved_names:
                self.add("field-name-reserved", f"필드 이름 '{fld.name}' 이 reserved 이름입니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            if num in seen_numbers:
                self.add("field-number-duplicate", f"필드 번호 {num} 이 {seen_numbers[num]} 와 중복입니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            else:
                seen_numbers[num] = fld.name
            if fld.name in seen_names:
                self.add("field-name-duplicate", f"필드 이름 '{fld.name}' 중복",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            else:
                seen_names[fld.name] = fld.line

            # 타입
            if fld.resolved_kind == "group":
                self.add("group-unsupported", "proto2 group 문법은 검사하지 않습니다",
                         file=msg.file_path, line=fld.line, symbol=symbol)
            elif fld.is_map:
                if not fld.map_key_valid:
                    self.add("field-map-key-type", f"map 키 타입 '{fld.map_key}' 은 허용되지 않습니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if fld.map_value_kind is None:
                    self.add("field-type-unknown", f"map 값 타입 '{fld.map_value}' 을 찾을 수 없습니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                elif not fld.map_value_visible:
                    self.add("field-type-not-visible",
                             f"map 값 타입 '{fld.map_value_type}' 이 import 로 보이지 않습니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
            else:
                if fld.resolved_kind is None:
                    self.add("field-type-unknown", f"필드 타입 '{fld.type_str}' 을 찾을 수 없습니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                elif not fld.visible:
                    self.add("field-type-not-visible",
                             f"타입 '{fld.resolved_type}' 이 있지만 import 로 보이지 않습니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)

            if fld.oneof:
                if fld.is_map:
                    self.add("field-map-in-oneof", f"oneof '{fld.oneof}' 안에 map 필드 '{fld.name}'",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if fld.label == "repeated":
                    self.add("field-repeated-in-oneof",
                             f"oneof '{fld.oneof}' 안에 repeated 필드 '{fld.name}'",
                             file=msg.file_path, line=fld.line, symbol=symbol)

            if fld.label == "required":
                if syntax == "proto3":
                    self.add("field-required-in-proto3", f"proto3 에 required 필드 '{fld.name}'",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                elif syntax == "proto2":
                    self.add("field-required-proto2", f"proto2 required 필드 '{fld.name}'",
                             file=msg.file_path, line=fld.line, symbol=symbol)

            default = fld.default_option()
            if default is not None:
                if syntax == "proto3":
                    self.add("field-default-in-proto3", f"proto3 필드 '{fld.name}' 에 default 옵션",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if fld.label == "repeated":
                    self.add("field-default-on-repeated", f"repeated 필드 '{fld.name}' 에 default 옵션",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if not (syntax == "proto3" or fld.label == "repeated"):
                    reason = self._default_invalid(fld, default)
                    if reason:
                        self.add("field-default-invalid", f"'{fld.name}' default {default!r}: {reason}",
                                 file=msg.file_path, line=fld.line, symbol=symbol)

        for sub in msg.nested_messages:
            self.lint_message(sub)
        for en in msg.nested_enums:
            self.lint_enum(en)

    def _default_invalid(self, fld: Field, value) -> str:
        if fld.resolved_kind == "scalar":
            name = fld.resolved_type
            if name in INT_TYPES:
                if not isinstance(value, int) or isinstance(value, bool):
                    return "정수 타입인데 정수가 아닙니다"
            elif name in FLOAT_TYPES:
                if isinstance(value, bool):
                    return "부동소수 타입인데 bool 입니다"
                if isinstance(value, ast.EIdent):
                    if value.name not in ("inf", "nan", "-inf", "+inf", "-nan"):
                        return "부동소수 타입인데 숫자가 아닙니다"
                elif not isinstance(value, (int, float)):
                    return "부동소수 타입인데 숫자가 아닙니다"
            elif name == "bool":
                if not isinstance(value, bool):
                    return "bool 타입인데 bool 이 아닙니다"
            elif name in ("string", "bytes"):
                if not isinstance(value, str):
                    return f"{name} 타입인데 문자열이 아닙니다"
        elif fld.resolved_kind == "enum":
            en = self.model.enums.get(fld.resolved_type or "")
            if isinstance(value, ast.EIdent):
                if en is not None and en.value_by_name(value.name) is None:
                    return f"enum {en.name} 에 '{value.name}' 값이 없습니다"
            else:
                return "enum 타입인데 enum 값 이름이 아닙니다"
        return ""

    # ------------------------------------------------------------------ enum
    def lint_enum(self, en: Enum) -> None:
        info = self.model.files[en.file_path]
        syntax = info.syntax
        if not en.values:
            self.add("enum-empty", f"enum {en.name} 에 값이 없습니다",
                     file=en.file_path, line=en.line, symbol=en.fq_name)
            return
        if not UPPER_CAMEL.match(en.name):
            self.add("enum-name-style", f"'{en.name}' — UpperCamelCase 가 아닙니다",
                     file=en.file_path, line=en.line, symbol=en.fq_name)
        if not en.comment:
            self.add("enum-no-comment", f"enum {en.name} 에 설명 주석이 없습니다",
                     file=en.file_path, line=en.line, symbol=en.fq_name)
        self._check_reserved(en.file_path, en.line, en.fq_name, en.reserved_ranges, allow_zero=True)

        first = en.values[0]
        if syntax == "proto3":
            if first.number != 0:
                self.add("enum-zero-missing",
                         f"proto3 enum {en.name} 의 첫 값 {first.name} = {first.number} — 0 이어야 합니다",
                         file=en.file_path, line=first.line, symbol=en.fq_name)
        else:
            if first.number != 0:
                self.add("enum-first-not-zero", f"enum {en.name} 의 첫 값이 0 이 아닙니다 ({first.number})",
                         file=en.file_path, line=first.line, symbol=en.fq_name)

        zero = en.value_by_number(0)
        if zero is not None and not (zero.name == "UNSPECIFIED" or zero.name.endswith("_UNSPECIFIED")):
            self.add("enum-zero-name", f"0 값 '{zero.name}' 이 *_UNSPECIFIED 가 아닙니다",
                     file=en.file_path, line=zero.line, symbol=en.fq_name)

        prefix = upper_snake(en.name) + "_"
        seen_numbers: dict[int, str] = {}
        seen_names: set[str] = set()
        alias_used = False
        for val in en.values:
            symbol = f"{en.fq_name}.{val.name}"
            if not UPPER_SNAKE.match(val.name):
                self.add("enum-value-name-style", f"'{val.name}' — UPPER_SNAKE_CASE 가 아닙니다",
                         file=en.file_path, line=val.line, symbol=symbol)
            if not val.name.startswith(prefix):
                self.add("enum-value-prefix", f"'{val.name}' 이 '{prefix}' 접두사로 시작하지 않습니다",
                         file=en.file_path, line=val.line, symbol=symbol)
            if val.number in seen_numbers:
                alias_used = True
                if not en.allow_alias:
                    self.add("enum-value-number-duplicate",
                             f"enum {en.name} 값 번호 {val.number} 이 {seen_numbers[val.number]} 와 중복 — allow_alias 없음",
                             file=en.file_path, line=val.line, symbol=symbol)
            else:
                seen_numbers[val.number] = val.name
            if val.name in seen_names:
                self.add("enum-value-name-duplicate", f"enum 값 이름 '{val.name}' 중복",
                         file=en.file_path, line=val.line, symbol=symbol)
            seen_names.add(val.name)
            if en.reserved_contains(val.number):
                self.add("enum-value-number-reserved", f"enum 값 번호 {val.number} 이 reserved 범위 안입니다",
                         file=en.file_path, line=val.line, symbol=symbol)
            if val.name in en.reserved_names:
                self.add("enum-value-name-reserved", f"enum 값 이름 '{val.name}' 이 reserved 이름입니다",
                         file=en.file_path, line=val.line, symbol=symbol)
        if en.allow_alias and not alias_used:
            self.add("enum-allow-alias-unused", f"enum {en.name} 에 allow_alias 가 있지만 alias 가 없습니다",
                     file=en.file_path, line=en.line, symbol=en.fq_name)

    # ------------------------------------------------------------------ 서비스
    def lint_service(self, svc: Service) -> None:
        if not UPPER_CAMEL.match(svc.name):
            self.add("service-name-style", f"'{svc.name}' — UpperCamelCase 가 아닙니다",
                     file=svc.file_path, line=svc.line, symbol=svc.fq_name)
        if not svc.name.endswith("Service"):
            self.add("service-name-suffix", f"서비스 '{svc.name}' 이 Service 로 끝나지 않습니다",
                     file=svc.file_path, line=svc.line, symbol=svc.fq_name)
        if not svc.methods:
            self.add("service-empty", f"서비스 {svc.name} 에 메서드가 없습니다",
                     file=svc.file_path, line=svc.line, symbol=svc.fq_name)
        if not svc.comment:
            self.add("service-no-comment", f"서비스 {svc.name} 에 설명 주석이 없습니다",
                     file=svc.file_path, line=svc.line, symbol=svc.fq_name)

        seen: set[str] = set()
        for method in svc.methods:
            symbol = f"{svc.fq_name}.{method.name}"
            if not UPPER_CAMEL.match(method.name):
                self.add("rpc-name-style", f"RPC '{method.name}' — UpperCamelCase 가 아닙니다",
                         file=svc.file_path, line=method.line, symbol=symbol)
            if method.name in seen:
                self.add("rpc-duplicate-name", f"RPC 이름 '{method.name}' 중복",
                         file=svc.file_path, line=method.line, symbol=symbol)
            seen.add(method.name)
            if not method.comment:
                self.add("rpc-comment-missing", f"RPC {method.name} 에 설명 주석이 없습니다",
                         file=svc.file_path, line=method.line, symbol=symbol)

            if method.input_kind is None:
                self.add("rpc-input-unknown", f"입력 타입 '{method.input_type_str}' 을 찾을 수 없습니다",
                         file=svc.file_path, line=method.line, symbol=symbol)
            elif not method.input_visible:
                self.add("rpc-input-unknown", f"입력 타입 '{method.input_fq}' 이 import 로 보이지 않습니다",
                         file=svc.file_path, line=method.line, symbol=symbol)
            elif method.input_kind != "message":
                self.add("rpc-input-not-message", f"입력 타입 '{method.input_fq}' 이 메시지가 아닙니다",
                         file=svc.file_path, line=method.line, symbol=symbol)
            if method.output_kind is None:
                self.add("rpc-output-unknown", f"출력 타입 '{method.output_type_str}' 을 찾을 수 없습니다",
                         file=svc.file_path, line=method.line, symbol=symbol)
            elif not method.output_visible:
                self.add("rpc-output-unknown", f"출력 타입 '{method.output_fq}' 이 import 로 보이지 않습니다",
                         file=svc.file_path, line=method.line, symbol=symbol)
            elif method.output_kind != "message":
                self.add("rpc-output-not-message", f"출력 타입 '{method.output_fq}' 이 메시지가 아닙니다",
                         file=svc.file_path, line=method.line, symbol=symbol)

            in_short = method.input_fq.split(".")[-1] if method.input_fq else ""
            out_short = method.output_fq.split(".")[-1] if method.output_fq else ""
            if method.input_kind == "message" and method.input_fq and not method.input_fq.startswith("google."):
                if in_short != method.name + "Request":
                    self.add("rpc-request-convention",
                             f"입력 타입 '{in_short}' — '{method.name}Request' 관례와 다릅니다",
                             file=svc.file_path, line=method.line, symbol=symbol)
            if method.output_kind == "message" and method.output_fq and not method.output_fq.startswith("google."):
                suffix = _standard_suffix(method.name)
                allowed = {method.name + "Response"}
                if suffix and method.name.startswith(("Get", "Create", "Update", "Delete")):
                    allowed.add(suffix)
                if out_short not in allowed:
                    self.add("rpc-response-convention",
                             f"출력 타입 '{out_short}' — '{method.name}Response'·Empty·Operation·리소스 관례와 다릅니다",
                             file=svc.file_path, line=method.line, symbol=symbol)
            if method.input_fq and method.output_fq and method.input_fq == method.output_fq:
                self.add("rpc-same-input-output", f"입력과 출력이 같은 메시지 '{in_short}' 입니다",
                         file=svc.file_path, line=method.line, symbol=symbol)

            if not method.name.startswith(READ_PREFIXES) and method.input_kind == "message":
                req = self.model.messages.get(method.input_fq or "")
                if req is not None and req.file_path == svc.file_path and req.field_by_name("request_id") is None:
                    self.add("rpc-no-request-id",
                             f"상태를 바꾸는 RPC {method.name} 요청 {in_short} 에 request_id 가 없습니다",
                             file=svc.file_path, line=method.line, symbol=symbol)

            http = method.http_rule()
            if http is not None:
                verb, path, body = http
                if verb in ("get", "delete") and body:
                    self.add("rpc-http-body-on-get",
                             f"{verb.upper()} 매핑에 body=\"{body}\" 가 있습니다",
                             file=svc.file_path, line=method.line, symbol=symbol)
                req = self.model.messages.get(method.input_fq or "")
                if req is not None:
                    for var in PATH_VAR_RE.findall(path):
                        var = var.strip()
                        if not var:
                            continue
                        if not _message_has_path(req, var, self.model):
                            self.add("rpc-http-variable-unknown",
                                     f"경로 변수 '{{{var}}}' 이 요청 메시지 {req.name} 에 없습니다",
                                     file=svc.file_path, line=method.line, symbol=symbol)


def _standard_suffix(name: str) -> str:
    for prefix in ("BatchGet", "BatchCreate", "BatchUpdate", "BatchDelete",
                   "Get", "List", "Create", "Update", "Delete"):
        if name.startswith(prefix) and len(name) > len(prefix) and name[len(prefix)].isupper():
            return name[len(prefix):]
    return ""


def _message_has_path(message: Message, var: str, model: Model) -> bool:
    parts = var.split(".")
    cur: Message | None = message
    for part in parts:
        if cur is None:
            return False
        fld = cur.field_by_name(part)
        if fld is None:
            return False
        if part != parts[-1]:
            if fld.is_map or fld.resolved_kind != "message":
                return False
            cur = model.messages.get(fld.resolved_type or "")
    return True


# ---------------------------------------------------------------------- AIP 설계


def _is_scalar(fld: Field, name: str) -> bool:
    return fld.resolved_kind == "scalar" and fld.resolved_type == name and fld.label != "repeated"


def _is_message(fld: Field, fq: str) -> bool:
    return fld.resolved_kind == "message" and fld.resolved_type == fq


def _field_type_text(fld: Field) -> str:
    if fld.is_map:
        return fld.type_str
    if fld.resolved_kind == "scalar":
        return fld.resolved_type or fld.type_str
    return fld.resolved_type or fld.type_str


class AipLinter(Linter):
    def _method_side(self) -> tuple[set[str], set[str], set[str]]:
        inputs, outputs, items = set(), set(), set()
        for svc in self.model.services.values():
            for m in svc.methods:
                if m.input_kind == "message" and m.input_fq and not m.input_fq.startswith("google."):
                    inputs.add(m.input_fq)
                if m.output_kind == "message" and m.output_fq and not m.output_fq.startswith("google."):
                    outputs.add(m.output_fq)
                    if m.name.startswith("List"):
                        out_msg = self.model.messages.get(m.output_fq)
                        if out_msg:
                            for fld in out_msg.fields:
                                if fld.label == "repeated" and fld.resolved_kind == "message" \
                                        and fld.resolved_type in self.model.messages:
                                    items.add(fld.resolved_type)
        return inputs, outputs, items

    def _resource_candidates(self) -> set[str]:
        candidates: set[str] = set()
        for svc in self.model.services.values():
            for m in svc.methods:
                if m.output_kind != "message" or not m.output_fq:
                    continue
                if m.name.startswith(("Get", "Create", "Update")) and m.output_fq in self.model.messages:
                    candidates.add(m.output_fq)
                if m.name.startswith("List") and m.output_fq in self.model.messages:
                    out_msg = self.model.messages[m.output_fq]
                    for fld in out_msg.fields:
                        if fld.label == "repeated" and fld.resolved_kind == "message" \
                                and fld.resolved_type in self.model.messages:
                            candidates.add(fld.resolved_type)
        return candidates

    def lint_aip(self) -> None:
        model = self.model
        # 패키지 버전
        for info in model.files.values():
            pkg = info.package
            if not pkg:
                continue
            last = pkg.split(".")[-1]
            if VERSION_RE.match(last):
                continue
            if VERSION_MINOR_RE.match(last):
                self.add("aip-package-version-minor",
                         f"package '{pkg}' 에 minor 버전이 붙었습니다 — major 버전만 (v1)",
                         file=info.path, line=info.node.package_line or 1)
            else:
                self.add("aip-package-version-missing",
                         f"package '{pkg}' 끝에 버전(v1·v1beta1)이 없습니다",
                         file=info.path, line=info.node.package_line or 1)

        candidates = self._resource_candidates()
        inputs, outputs, items = self._method_side()
        output_like = outputs | candidates | items

        for fq in sorted(candidates):
            msg = model.messages.get(fq)
            if msg is None:
                continue
            name_fld = msg.field_by_name("name")
            if name_fld is None:
                self.add("aip-resource-name-missing", f"리소스 후보 {msg.name} 에 name 필드가 없습니다",
                         file=msg.file_path, line=msg.line, symbol=fq)
            elif not _is_scalar(name_fld, "string"):
                self.add("aip-name-field-type",
                         f"리소스 {msg.name}.name 이 {_field_type_text(name_fld)} 입니다 — string 이어야 합니다",
                         file=msg.file_path, line=name_fld.line, symbol=fq)
            if not msg.has_option("(google.api.resource)"):
                self.add("aip-resource-annotation-missing",
                         f"리소스 {msg.name} 에 (google.api.resource) 옵션이 없습니다",
                         file=msg.file_path, line=msg.line, symbol=fq)
            state = msg.field_by_name("state")
            if state is not None and "OUTPUT_ONLY" not in state.field_behaviors():
                self.add("aip-state-output-only",
                         f"{msg.name}.state 에 (google.api.field_behavior) = OUTPUT_ONLY 가 없습니다",
                         file=msg.file_path, line=state.line, symbol=fq)

        # 표준 메서드 모양
        message_names = {msg.name for msg in model.messages.values()}
        for svc in model.services.values():
            for m in svc.methods:
                suffix = _standard_suffix(m.name)
                if not suffix:
                    continue
                req = model.messages.get(m.input_fq or "")
                resp = model.messages.get(m.output_fq or "")
                prefix = m.name[:-len(suffix)]
                if prefix == "Get":
                    if req is not None and req.file_path == svc.file_path:
                        nf = req.field_by_name("name")
                        if nf is None or not _is_scalar(nf, "string"):
                            self.add("aip-get-name-field", f"{m.name} 요청 {req.name} 에 string name 필드가 없습니다",
                                     file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                    if (resp is not None and m.output_fq in model.messages and resp.name != suffix
                            and m.output_fq not in (OPERATION, EMPTY) and suffix in message_names):
                        self.add("aip-standard-response-type",
                                 f"{m.name} 이 {resp.name} 을(를) 반환합니다 — {suffix} 이어야 합니다",
                                 file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                elif prefix == "Create" or prefix == "Update":
                    if (resp is not None and m.output_fq in model.messages and resp.name != suffix
                            and m.output_fq not in (OPERATION, EMPTY) and suffix in message_names):
                        self.add("aip-standard-response-type",
                                 f"{m.name} 이 {resp.name} 을(를) 반환합니다 — {suffix} 이어야 합니다",
                                 file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                if prefix == "Update" and req is not None and req.file_path == svc.file_path:
                    mask = req.field_by_name("update_mask")
                    if mask is None:
                        self.add("aip-update-mask-missing", f"{m.name} 요청 {req.name} 에 update_mask 가 없습니다",
                                 file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                    elif not _is_message(mask, FIELD_MASK):
                        self.add("aip-update-mask-type",
                                 f"{req.name}.update_mask 가 {_field_type_text(mask)} 입니다 — google.protobuf.FieldMask 여야 합니다",
                                 file=req.file_path, line=mask.line, symbol=f"{svc.fq_name}.{m.name}")
                if prefix == "List":
                    if req is not None and req.file_path == svc.file_path:
                        ps = req.field_by_name("page_size")
                        if ps is None:
                            self.add("aip-list-request-page-size", f"{m.name} 요청 {req.name} 에 page_size 가 없습니다",
                                     file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                        pt = req.field_by_name("page_token")
                        if pt is None:
                            self.add("aip-list-request-page-token", f"{m.name} 요청 {req.name} 에 page_token 이 없습니다",
                                     file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                    if resp is not None and resp.file_path == svc.file_path:
                        npt = resp.field_by_name("next_page_token")
                        if npt is None:
                            self.add("aip-list-response-next-token",
                                     f"{m.name} 응답 {resp.name} 에 next_page_token 이 없습니다",
                                     file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                        has_items = any(f.label == "repeated" and f.resolved_kind == "message"
                                        and (f.resolved_type or "") in model.messages
                                        for f in resp.fields)
                        if not has_items:
                            self.add("aip-list-response-items",
                                     f"{m.name} 응답 {resp.name} 에 반복 리소스 필드가 없습니다",
                                     file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")
                if prefix == "Delete":
                    if m.output_fq and m.output_fq not in (EMPTY, OPERATION) and m.output_kind == "message":
                        out_short = m.output_fq.split(".")[-1]
                        if out_short != suffix:
                            self.add("aip-delete-response",
                                     f"{m.name} 이 {out_short} 을(를) 반환합니다 — Empty·리소스·Operation 이어야 합니다",
                                     file=svc.file_path, line=m.line, symbol=f"{svc.fq_name}.{m.name}")

        # 필드 타입·이름 규칙
        for msg in model.messages.values():
            for fld in msg.fields:
                symbol = f"{msg.fq_name}.{fld.name}"
                name = fld.name
                tname = _field_type_text(fld)
                if name == "request_id" and not _is_scalar(fld, "string"):
                    self.add("aip-request-id-type", f"{msg.name}.request_id 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "validate_only" and not _is_scalar(fld, "bool"):
                    self.add("aip-validate-only-type", f"{msg.name}.validate_only 가 {tname} — bool 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "show_deleted" and not _is_scalar(fld, "bool"):
                    self.add("aip-show-deleted-type", f"{msg.name}.show_deleted 가 {tname} — bool 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "etag" and not _is_scalar(fld, "string"):
                    self.add("aip-etag-type", f"{msg.name}.etag 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "filter" and not _is_scalar(fld, "string"):
                    self.add("aip-filter-type", f"{msg.name}.filter 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "order_by" and not _is_scalar(fld, "string"):
                    self.add("aip-order-by-type", f"{msg.name}.order_by 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "page_size" and not _is_scalar(fld, "int32"):
                    self.add("aip-page-size-type", f"{msg.name}.page_size 가 {tname} — int32 여야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name in ("page_token", "next_page_token") and not _is_scalar(fld, "string"):
                    self.add("aip-page-token-type", f"{msg.name}.{name} 이(가) {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name.endswith("_time") and not _is_message(fld, TIMESTAMP):
                    self.add("aip-timestamp-type",
                             f"{msg.name}.{name} 이(가) {tname} — google.protobuf.Timestamp 여야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if _is_message(fld, TIMESTAMP) and not name.endswith("_time"):
                    self.add("aip-timestamp-name", f"{msg.name}.{name} 이 Timestamp 인데 이름이 *_time 이 아닙니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name.endswith("_duration") and not _is_message(fld, DURATION):
                    self.add("aip-duration-type",
                             f"{msg.name}.{name} 이(가) {tname} — google.protobuf.Duration 여야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name in BARE_UNIT_NAMES and fld.resolved_kind == "scalar" and tname in INT_TYPES | FLOAT_TYPES:
                    self.add("aip-unit-missing", f"{msg.name}.{name} — 단위 접미사가 없습니다 (예: {name}_bytes)",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                for suffix, want in UNIT_SUFFIX_TYPES.items():
                    if name.endswith(suffix) and fld.resolved_kind == "scalar" and tname not in INT_TYPES:
                        self.add("aip-unit-suffix-type",
                                 f"{msg.name}.{name} 이(가) {tname} — 단위 접미사 필드는 정수여야 합니다",
                                 file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "language_code" and not _is_scalar(fld, "string"):
                    self.add("aip-language-code-type", f"{msg.name}.language_code 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "region_code" and not _is_scalar(fld, "string"):
                    self.add("aip-region-code-type", f"{msg.name}.region_code 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                if name == "currency_code" and not _is_scalar(fld, "string"):
                    self.add("aip-currency-code-type", f"{msg.name}.currency_code 가 {tname} — string 이어야 합니다",
                             file=msg.file_path, line=fld.line, symbol=symbol)
                lname = name.lower()
                if any(hint in lname for hint in SECRET_HINTS):
                    if msg.fq_name in output_like:
                        self.add("aip-secret-output",
                                 f"{msg.name}.{name} — 응답·리소스 메시지에 비밀 필드가 있습니다",
                                 file=msg.file_path, line=fld.line, symbol=symbol)
                    elif msg.fq_name in inputs and "INPUT_ONLY" not in fld.field_behaviors():
                        self.add("aip-secret-not-input-only",
                                 f"{msg.name}.{name} 에 (google.api.field_behavior) = INPUT_ONLY 가 없습니다",
                                 file=msg.file_path, line=fld.line, symbol=symbol)

    # ------------------------------------------------------------------ json 표면
    def lint_json(self) -> None:
        for msg in self.model.messages.values():
            by_json: dict[str, list[Field]] = {}
            for fld in msg.fields:
                by_json.setdefault(fld.json_name, []).append(fld)
                explicit = fld.explicit_json_name
                if explicit is not None:
                    if explicit == "":
                        self.add("json-name-empty", f"{msg.name}.{fld.name} 의 json_name 이 빈 문자열입니다",
                                 file=msg.file_path, line=fld.line, symbol=f"{msg.fq_name}.{fld.name}")
                    else:
                        if not LOWER_CAMEL.match(explicit):
                            self.add("json-name-style",
                                     f"{msg.name}.{fld.name} 의 json_name '{explicit}' 이 lowerCamelCase 가 아닙니다",
                                     file=msg.file_path, line=fld.line, symbol=f"{msg.fq_name}.{fld.name}")
                        default = to_json_name(fld.name)
                        if explicit == default:
                            self.add("json-name-redundant",
                                     f"{msg.name}.{fld.name} 의 json_name '{explicit}' 이 기본값과 같습니다",
                                     file=msg.file_path, line=fld.line, symbol=f"{msg.fq_name}.{fld.name}")
                        elif LOWER_CAMEL.match(explicit):
                            self.add("json-explicit-name-contract",
                                     f"{msg.name}.{fld.name} 의 json_name 이 '{explicit}' — 이름 기반 계약이 됩니다",
                                     file=msg.file_path, line=fld.line, symbol=f"{msg.fq_name}.{fld.name}")
                if fld.resolved_kind == "scalar" and fld.resolved_type in INT64_TYPES:
                    self.add("json-int64-string",
                             f"{msg.name}.{fld.name} 은 64비트 정수 — ProtoJSON·MCP 에서 문자열입니다",
                             file=msg.file_path, line=fld.line, symbol=f"{msg.fq_name}.{fld.name}")
            if len(by_json) < len(msg.fields):
                for jname, group in by_json.items():
                    if len(group) > 1:
                        names = ", ".join(f.name for f in group)
                        for fld in group:
                            self.add("json-name-collision",
                                     f"{msg.name} 필드 {names} 의 JSON 이름이 '{jname}' 로 같습니다",
                                     file=msg.file_path, line=fld.line, symbol=f"{msg.fq_name}.{fld.name}")
        # MCP 툴 이름 충돌
        tool_map: dict[str, list[tuple[str, Method]]] = {}
        for svc in self.model.services.values():
            for m in svc.methods:
                if m.client_streaming or m.server_streaming:
                    continue
                token = to_snake(m.name)
                tool_map.setdefault(token, []).append((svc.fq_name, m))
        for token, entries in tool_map.items():
            if len(entries) > 1:
                for svc_fq, m in entries[1:]:
                    self.add("json-mcp-tool-name-collision",
                             f"MCP 툴 이름 '{token}' 이 다른 RPC 와 충돌합니다",
                             file=m.service.file_path if m.service else "", line=m.line,
                             symbol=f"{svc_fq}.{m.name}")

    # ------------------------------------------------------------------ 전체
    def run(self) -> list[Finding]:
        self.lint_read_errors()
        for path, info in self.model.files.items():
            self.lint_file(info)
        self.lint_import_cycles()
        self.lint_duplicates()
        self.lint_extend_targets()
        for msg in list(self.model.messages.values()):
            if msg.parent is None:
                self.lint_message(msg)
        for en in list(self.model.enums.values()):
            if en.parent is None:
                self.lint_enum(en)
        for svc in self.model.services.values():
            self.lint_service(svc)
        self.lint_aip()
        self.lint_json()
        self.findings.sort(key=lambda f: f.sort_key())
        return self.findings


def lint_bundle(bundle: Bundle) -> list[Finding]:
    return AipLinter(bundle).run()
