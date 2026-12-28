"""Build a schema model from SDL AST and report structural problems.

The model keeps field/argument/enum details and source positions so that
validation, metrics, design rules and the breaking-change diff all work from
the same reading of the SDL. Built-in scalars, introspection types and the
built-in directives (``@include``, ``@skip``, ``@deprecated``, ``@specifiedBy``,
``@oneOf``) are added here; user types that collide with them are reported.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import ast as A
from .parser import DIRECTIVE_LOCATIONS, parse_document
from .errors import GraphQLError

SCALAR = "SCALAR"
OBJECT = "OBJECT"
INTERFACE = "INTERFACE"
UNION = "UNION"
ENUM = "ENUM"
INPUT_OBJECT = "INPUT_OBJECT"

KIND_KO = {
    SCALAR: "스칼라", OBJECT: "객체", INTERFACE: "인터페이스", UNION: "유니온",
    ENUM: "enum", INPUT_OBJECT: "input",
}

BUILTIN_SCALARS = ("Int", "Float", "String", "Boolean", "ID")

INTROSPECTION_SDL = '''
type __Schema {
  description: String
  types: [__Type!]!
  queryType: __Type!
  mutationType: __Type
  subscriptionType: __Type
  directives: [__Directive!]!
}

type __Type {
  kind: __TypeKind!
  name: String
  description: String
  specifiedByURL: String
  fields(includeDeprecated: Boolean = false): [__Field!]
  interfaces: [__Type!]
  possibleTypes: [__Type!]
  enumValues(includeDeprecated: Boolean = false): [__EnumValue!]
  inputFields(includeDeprecated: Boolean = false): [__InputValue!]
  ofType: __Type
  isOneOf: Boolean
}

type __Field {
  name: String!
  description: String
  args(includeDeprecated: Boolean = false): [__InputValue!]!
  type: __Type!
  isDeprecated: Boolean!
  deprecationReason: String
}

type __InputValue {
  name: String!
  description: String
  type: __Type!
  defaultValue: String
  isDeprecated: Boolean!
  deprecationReason: String
}

type __EnumValue {
  name: String!
  description: String
  isDeprecated: Boolean!
  deprecationReason: String
}

enum __TypeKind {
  SCALAR
  OBJECT
  INTERFACE
  UNION
  ENUM
  INPUT_OBJECT
  LIST
  NON_NULL
}

type __Directive {
  name: String!
  description: String
  isRepeatable: Boolean!
  locations: [__DirectiveLocation!]!
  args(includeDeprecated: Boolean = false): [__InputValue!]!
}

enum __DirectiveLocation {
  QUERY
  MUTATION
  SUBSCRIPTION
  FIELD
  FRAGMENT_DEFINITION
  FRAGMENT_SPREAD
  INLINE_FRAGMENT
  VARIABLE_DEFINITION
  SCHEMA
  SCALAR
  OBJECT
  FIELD_DEFINITION
  ARGUMENT_DEFINITION
  INTERFACE
  UNION
  ENUM
  ENUM_VALUE
  INPUT_OBJECT
  INPUT_FIELD_DEFINITION
}
'''

BUILTIN_DIRECTIVES_SDL = '''
directive @include(if: Boolean!) on FIELD | FRAGMENT_SPREAD | INLINE_FRAGMENT
directive @skip(if: Boolean!) on FIELD | FRAGMENT_SPREAD | INLINE_FRAGMENT
directive @deprecated(reason: String = "No longer supported") on FIELD_DEFINITION | ARGUMENT_DEFINITION | INPUT_FIELD_DEFINITION | ENUM_VALUE
directive @specifiedBy(url: String!) on SCALAR
directive @oneOf on INPUT_OBJECT
'''


# --------------------------------------------------------------------------- type refs


def type_str(node) -> str:
    if isinstance(node, A.NonNullType):
        return type_str(node.type) + "!"
    if isinstance(node, A.ListType):
        return "[" + type_str(node.type) + "]"
    if isinstance(node, A.NamedType):
        return node.name
    return "?"


def named_type(node) -> str:
    while isinstance(node, (A.NonNullType, A.ListType)):
        node = node.type
    return node.name if isinstance(node, A.NamedType) else ""


def is_non_null(node) -> bool:
    return isinstance(node, A.NonNullType)


def is_list_type(node) -> bool:
    if isinstance(node, A.NonNullType):
        node = node.type
    return isinstance(node, A.ListType)


def strip_non_null(node):
    return node.type if isinstance(node, A.NonNullType) else node


def type_signature(node) -> str:
    """A comparable signature: names + list/non-null shape."""
    return type_str(node)


# --------------------------------------------------------------------------- model dataclasses


@dataclass
class SchemaIssue:
    rule: str
    message: str
    file: str = "schema.graphql"
    line: int = 1
    col: int = 1


@dataclass
class InputValueInfo:
    name: str
    type: object
    default: object | None = None
    has_default: bool = False
    description: str | None = None
    deprecated: bool = False
    deprecated_reason: str | None = None
    pos: A.Pos | None = None
    file: str = "schema.graphql"
    owner: str = ""


@dataclass
class FieldInfo:
    name: str
    type: object
    args: dict[str, InputValueInfo] = field(default_factory=dict)
    arg_order: list[str] = field(default_factory=list)
    description: str | None = None
    deprecated: bool = False
    deprecated_reason: str | None = None
    pos: A.Pos | None = None
    file: str = "schema.graphql"
    owner: str = ""


@dataclass
class EnumValueInfo:
    name: str
    description: str | None = None
    deprecated: bool = False
    deprecated_reason: str | None = None
    pos: A.Pos | None = None
    file: str = "schema.graphql"


@dataclass
class TypeInfo:
    name: str
    kind: str
    description: str | None = None
    fields: dict[str, FieldInfo] = field(default_factory=dict)
    field_order: list[str] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    union_types: list[str] = field(default_factory=list)
    enum_values: dict[str, EnumValueInfo] = field(default_factory=dict)
    enum_order: list[str] = field(default_factory=list)
    pos: A.Pos | None = None
    file: str = "schema.graphql"
    builtin: bool = False
    defined: bool = False  # False when only an extension was seen

    @property
    def line(self) -> int:
        return self.pos.line if self.pos else 1


@dataclass
class DirectiveInfo:
    name: str
    args: dict[str, InputValueInfo] = field(default_factory=dict)
    arg_order: list[str] = field(default_factory=list)
    repeatable: bool = False
    locations: list[str] = field(default_factory=list)
    description: str | None = None
    pos: A.Pos | None = None
    file: str = "schema.graphql"
    builtin: bool = False


# --------------------------------------------------------------------------- schema model


class SchemaModel:
    def __init__(self) -> None:
        self.types: dict[str, TypeInfo] = {}
        self.directives: dict[str, DirectiveInfo] = {}
        self.roots: dict[str, str | None] = {"query": None, "mutation": None, "subscription": None}
        self.explicit_roots = False
        self.issues: list[SchemaIssue] = []
        self.files: list[str] = []
        self.ast_objects: list = []

    # -- lookups ------------------------------------------------------------
    def get_type(self, name: str) -> TypeInfo | None:
        return self.types.get(name)

    def has_type(self, name: str) -> bool:
        return name in self.types

    def kind(self, name: str) -> str | None:
        info = self.types.get(name)
        return info.kind if info else None

    def is_builtin_scalar(self, name: str) -> bool:
        info = self.types.get(name)
        return bool(info and info.kind == SCALAR and info.builtin and not name.startswith("__"))

    def is_introspection(self, name: str) -> bool:
        return name.startswith("__")

    def is_composite(self, name: str) -> bool:
        return self.kind(name) in (OBJECT, INTERFACE, UNION)

    def is_input_type(self, name: str) -> bool:
        return self.kind(name) in (SCALAR, ENUM, INPUT_OBJECT)

    def is_output_type(self, name: str) -> bool:
        return self.kind(name) in (SCALAR, ENUM, OBJECT, INTERFACE, UNION)

    def is_abstract(self, name: str) -> bool:
        return self.kind(name) in (INTERFACE, UNION)

    def user_types(self) -> list[TypeInfo]:
        return [t for t in self.types.values() if not t.builtin and not t.name.startswith("__")]

    def root_type(self, operation: str) -> str | None:
        return self.roots.get(operation)

    def root_kind_name(self, operation: str) -> str:
        return {"query": "Query", "mutation": "Mutation", "subscription": "Subscription"}.get(operation, operation)

    def possible_types(self, name: str) -> list[str]:
        info = self.types.get(name)
        if info is None:
            return []
        if info.kind == OBJECT:
            return [name]
        if info.kind == UNION:
            return list(info.union_types)
        if info.kind == INTERFACE:
            out = []
            for t in self.types.values():
                if t.kind == OBJECT and name in t.interfaces:
                    out.append(t.name)
            return out
        return []

    def types_overlap(self, a: str, b: str) -> bool:
        if a == b:
            return True
        ka, kb = self.kind(a), self.kind(b)
        if ka not in (OBJECT, INTERFACE, UNION) or kb not in (OBJECT, INTERFACE, UNION):
            return False
        pa, pb = set(self.possible_types(a)), set(self.possible_types(b))
        return bool(pa & pb)

    def find_field(self, type_name: str, field_name: str) -> FieldInfo | None:
        info = self.types.get(type_name)
        if info is None:
            return None
        return info.fields.get(field_name)

    def field_deprecated(self, field: FieldInfo) -> bool:
        return field.deprecated

    def stats(self) -> dict:
        user = self.user_types()
        by_kind = {k: 0 for k in (SCALAR, OBJECT, INTERFACE, UNION, ENUM, INPUT_OBJECT)}
        fields = 0
        args = 0
        enum_values = 0
        for t in user:
            by_kind[t.kind] = by_kind.get(t.kind, 0) + 1
            fields += len(t.fields)
            if t.kind in (OBJECT, INTERFACE):
                args += sum(len(f.args) for f in t.fields.values())
            enum_values += len(t.enum_values)
        return {
            "types": len(user), "by_kind": by_kind, "fields": fields, "args": args,
            "enum_values": enum_values,
            "directives": len([d for d in self.directives.values() if not d.builtin]),
            "builtin_types": len([t for t in self.types.values() if t.builtin]),
        }

    # -- issue helper -------------------------------------------------------
    def issue(self, rule: str, message: str, *, file: str = "schema.graphql",
              pos: A.Pos | None = None) -> None:
        self.issues.append(SchemaIssue(rule=rule, message=message, file=file,
                                       line=pos.line if pos else 1, col=pos.col if pos else 1))


# --------------------------------------------------------------------------- directive helpers


def directive_names(directives: list[A.Directive]) -> list[str]:
    return [d.name for d in directives]


def find_directive(directives: list[A.Directive], name: str) -> A.Directive | None:
    for d in directives:
        if d.name == name:
            return d
    return None


def _string_arg(directive: A.Directive | None, name: str) -> str | None:
    if directive is None:
        return None
    for arg in directive.arguments:
        if arg.name == name and isinstance(arg.value, A.StringValue):
            return arg.value.value
    return None


# --------------------------------------------------------------------------- built-ins


def _add_builtins(model: SchemaModel) -> None:
    for scalar in BUILTIN_SCALARS:
        model.types[scalar] = TypeInfo(name=scalar, kind=SCALAR, builtin=True, defined=True,
                                       description=f"내장 스칼라 {scalar}")
    intro = parse_document(INTROSPECTION_SDL, "builtin:__introspection")
    for definition in intro.definitions:
        if isinstance(definition, A.ObjectTypeDefinition):
            info = TypeInfo(name=definition.name, kind=OBJECT, builtin=True, defined=True)
            for f in definition.fields:
                info.fields[f.name] = FieldInfo(name=f.name, type=f.type, owner=definition.name)
                info.field_order.append(f.name)
            model.types[definition.name] = info
        elif isinstance(definition, A.EnumTypeDefinition):
            info = TypeInfo(name=definition.name, kind=ENUM, builtin=True, defined=True)
            for v in definition.values:
                info.enum_values[v.name] = EnumValueInfo(name=v.name)
                info.enum_order.append(v.name)
            model.types[definition.name] = info
    directives_doc = parse_document(BUILTIN_DIRECTIVES_SDL, "builtin:__directives")
    for definition in directives_doc.definitions:
        if isinstance(definition, A.DirectiveDefinition):
            info = DirectiveInfo(name=definition.name, repeatable=definition.repeatable,
                                 locations=list(definition.locations), builtin=True)
            for arg in definition.arguments:
                info.args[arg.name] = InputValueInfo(name=arg.name, type=arg.type,
                                                     default=arg.default_value,
                                                     has_default=arg.default_value is not None)
                info.arg_order.append(arg.name)
            model.directives[definition.name] = info


# --------------------------------------------------------------------------- build


KIND_CLASS = {
    A.ScalarTypeDefinition: SCALAR,
    A.ObjectTypeDefinition: OBJECT,
    A.InterfaceTypeDefinition: INTERFACE,
    A.UnionTypeDefinition: UNION,
    A.EnumTypeDefinition: ENUM,
    A.InputObjectTypeDefinition: INPUT_OBJECT,
}


def _build_typeinfo(definition, kind: str, file: str) -> TypeInfo:
    info = TypeInfo(name=definition.name, kind=kind, description=getattr(definition, "description", None),
                    pos=definition.pos, file=file, defined=not getattr(definition, "extend", False))
    info._directives = list(getattr(definition, "directives", []))  # type: ignore[attr-defined]
    if kind in (OBJECT, INTERFACE):
        info.interfaces = list(definition.interfaces)
        for f in definition.fields:
            fpos = f.pos
            dep = find_directive(f.directives, "deprecated")
            field_info = FieldInfo(name=f.name, type=f.type, description=f.description,
                                   deprecated=dep is not None,
                                   deprecated_reason=_string_arg(dep, "reason"),
                                   pos=fpos, file=file, owner=definition.name)
            field_info._directives = list(f.directives)  # type: ignore[attr-defined]
            for arg in f.arguments:
                adep = find_directive(arg.directives, "deprecated")
                arg_info = InputValueInfo(
                    name=arg.name, type=arg.type, default=arg.default_value,
                    has_default=arg.default_value is not None, description=arg.description,
                    deprecated=adep is not None, deprecated_reason=_string_arg(adep, "reason"),
                    pos=arg.pos, file=file, owner=f"{definition.name}.{f.name}")
                arg_info._directives = list(arg.directives)  # type: ignore[attr-defined]
                field_info.args[arg.name] = arg_info
                field_info.arg_order.append(arg.name)
            # duplicate fields inside the same definition are kept in a list on the side
            info.fields[f.name] = field_info
            info.field_order.append(f.name)
        info._raw_fields = list(definition.fields)  # type: ignore[attr-defined]
    elif kind == UNION:
        info.union_types = list(definition.types)
    elif kind == ENUM:
        for v in definition.values:
            dep = find_directive(v.directives, "deprecated")
            ev = EnumValueInfo(name=v.name, description=v.description,
                               deprecated=dep is not None,
                               deprecated_reason=_string_arg(dep, "reason"),
                               pos=v.pos, file=file)
            ev._directives = list(v.directives)  # type: ignore[attr-defined]
            info.enum_values[v.name] = ev
            info.enum_order.append(v.name)
        info._raw_enum = list(definition.values)  # type: ignore[attr-defined]
    elif kind == INPUT_OBJECT:
        for f in definition.fields:
            dep = find_directive(f.directives, "deprecated")
            fi = InputValueInfo(
                name=f.name, type=f.type, default=f.default_value,
                has_default=f.default_value is not None, description=f.description,
                deprecated=dep is not None, deprecated_reason=_string_arg(dep, "reason"),
                pos=f.pos, file=file, owner=definition.name)
            fi._directives = list(f.directives)  # type: ignore[attr-defined]
            info.fields[f.name] = fi
            info.field_order.append(f.name)
        info._raw_input = list(definition.fields)  # type: ignore[attr-defined]
    return info


def _input_fields_for_input_object(info: TypeInfo) -> list[InputValueInfo]:
    out: list[InputValueInfo] = []
    for f in info.field_order:
        fi = info.fields[f]
        out.append(InputValueInfo(name=fi.name, type=fi.type, description=fi.description,
                                  deprecated=fi.deprecated, deprecated_reason=fi.deprecated_reason,
                                  pos=fi.pos, file=fi.file, owner=fi.owner))
    return out


def _merge_extension(model: SchemaModel, definition, kind: str, file: str) -> None:
    base = model.types.get(definition.name)
    if base is None or base.builtin:
        model.issue("schema-extend-unknown-type",
                    f"extend {definition.name} — 정의 없는 타입을 확장합니다", file=file, pos=definition.pos)
        return
    if base.kind != kind:
        model.issue("schema-extend-kind-mismatch",
                    f"extend {definition.name} — 원래 {KIND_KO.get(base.kind, base.kind)} 인데 {KIND_KO.get(kind, kind)} 로 확장합니다",
                    file=file, pos=definition.pos)
        return
    if kind in (OBJECT, INTERFACE):
        for iface in definition.interfaces:
            if iface not in base.interfaces:
                base.interfaces.append(iface)
        for f in definition.fields:
            if f.name in base.fields:
                model.issue("schema-duplicate-field",
                            f"{definition.name}.{f.name} — 확장에서 필드를 다시 정의합니다", file=file, pos=f.pos)
                continue
            dep = find_directive(f.directives, "deprecated")
            field_info = FieldInfo(name=f.name, type=f.type, description=f.description,
                                   deprecated=dep is not None, deprecated_reason=_string_arg(dep, "reason"),
                                   pos=f.pos, file=file, owner=definition.name)
            for arg in f.arguments:
                adep = find_directive(arg.directives, "deprecated")
                field_info.args[arg.name] = InputValueInfo(
                    name=arg.name, type=arg.type, default=arg.default_value,
                    has_default=arg.default_value is not None, description=arg.description,
                    deprecated=adep is not None, deprecated_reason=_string_arg(adep, "reason"),
                    pos=arg.pos, file=file, owner=f"{definition.name}.{f.name}")
                field_info.arg_order.append(arg.name)
            base.fields[f.name] = field_info
            base.field_order.append(f.name)
    elif kind == UNION:
        for member in definition.types:
            if member in base.union_types:
                model.issue("schema-union-duplicate-member",
                            f"{definition.name} — 유니온 멤버 {member} 를 다시 넣습니다", file=file, pos=definition.pos)
                continue
            base.union_types.append(member)
    elif kind == ENUM:
        for v in definition.values:
            if v.name in base.enum_values:
                model.issue("schema-enum-duplicate",
                            f"{definition.name}.{v.name} — enum 값을 다시 정의합니다", file=file, pos=v.pos)
                continue
            dep = find_directive(v.directives, "deprecated")
            base.enum_values[v.name] = EnumValueInfo(name=v.name, description=v.description,
                                                     deprecated=dep is not None,
                                                     deprecated_reason=_string_arg(dep, "reason"),
                                                     pos=v.pos, file=file)
            base.enum_order.append(v.name)
    elif kind == INPUT_OBJECT:
        for f in definition.fields:
            if f.name in base.fields:
                model.issue("schema-duplicate-field",
                            f"{definition.name}.{f.name} — input 필드를 다시 정의합니다", file=file, pos=f.pos)
                continue
            dep = find_directive(f.directives, "deprecated")
            base.fields[f.name] = InputValueInfo(
                name=f.name, type=f.type, default=f.default_value,
                has_default=f.default_value is not None, description=f.description,
                deprecated=dep is not None, deprecated_reason=_string_arg(dep, "reason"),
                pos=f.pos, file=file, owner=definition.name)
            base.fields[f.name]._directives = list(f.directives)  # type: ignore[attr-defined]
            base.field_order.append(f.name)


def build_schema(documents: list[tuple[str, A.Document]],
                 extra_directives: set[str] | None = None) -> SchemaModel:
    """Build a model from ``[(file_name, Document), ...]`` (all SDL definitions)."""
    model = SchemaModel()
    _add_builtins(model)
    definitions: list[tuple[str, object]] = []
    for file, doc in documents:
        model.files.append(file)
        model.ast_objects.append(doc)
        for definition in doc.definitions:
            if isinstance(definition, (A.OperationDefinition, A.FragmentDefinition)):
                continue
            definitions.append((file, definition))

    schema_defs: list[tuple[str, A.SchemaDefinition]] = []
    schema_exts: list[tuple[str, A.SchemaExtension]] = []
    extensions: list[tuple[str, object, str]] = []

    for file, definition in definitions:
        if isinstance(definition, A.SchemaDefinition):
            schema_defs.append((file, definition))
            continue
        if isinstance(definition, A.SchemaExtension):
            schema_exts.append((file, definition))
            continue
        if isinstance(definition, A.DirectiveDefinition):
            if definition.name in model.directives and not model.directives[definition.name].builtin:
                model.issue("schema-duplicate-directive",
                            f"directive @{definition.name} 를 두 번 정의합니다", file=file, pos=definition.pos)
                continue
            if definition.name in model.directives and model.directives[definition.name].builtin:
                model.issue("schema-duplicate-directive",
                            f"directive @{definition.name} 는 내장 디렉티브와 이름이 겹칩니다", file=file, pos=definition.pos)
                continue
            info = DirectiveInfo(name=definition.name, repeatable=definition.repeatable,
                                 locations=list(definition.locations), description=definition.description,
                                 pos=definition.pos, file=file)
            for arg in definition.arguments:
                adep = find_directive(arg.directives, "deprecated")
                if arg.name in info.args:
                    model.issue("schema-duplicate-arg",
                                f"directive @{definition.name} — 인자 {arg.name} 중복", file=file, pos=arg.pos)
                    continue
                info.args[arg.name] = InputValueInfo(
                    name=arg.name, type=arg.type, default=arg.default_value,
                    has_default=arg.default_value is not None, description=arg.description,
                    deprecated=adep is not None, deprecated_reason=_string_arg(adep, "reason"),
                    pos=arg.pos, file=file, owner=f"@{definition.name}")
                info.arg_order.append(arg.name)
            for loc in definition.locations:
                if loc not in DIRECTIVE_LOCATIONS:
                    model.issue("schema-directive-location-invalid",
                                f"directive @{definition.name} — 모르는 위치 {loc}", file=file, pos=definition.pos)
            if not definition.locations:
                model.issue("schema-directive-location-invalid",
                            f"directive @{definition.name} — 위치(location)가 없습니다", file=file, pos=definition.pos)
            model.directives[definition.name] = info
            continue
        kind = KIND_CLASS.get(type(definition))
        if kind is None:
            continue
        if getattr(definition, "extend", False):
            extensions.append((file, definition, kind))
            continue
        name = definition.name
        if name in model.types and model.types[name].builtin:
            model.issue("schema-duplicate-type",
                        f"{name} — 내장 타입과 이름이 겹칩니다", file=file, pos=definition.pos)
            continue
        if name in model.types:
            model.issue("schema-duplicate-type", f"{name} — 타입을 두 번 정의합니다", file=file, pos=definition.pos)
            continue
        if name.startswith("__"):
            model.issue("schema-reserved-name", f"{name} — '__' 로 시작하는 이름은 예약되어 있습니다",
                        file=file, pos=definition.pos)
        info = _build_typeinfo(definition, kind, file)
        model.types[name] = info

    # duplicates inside one definition (fields keep the last one in dict)
    for file, definition in definitions:
        kind = KIND_CLASS.get(type(definition))
        if kind is None or getattr(definition, "extend", False):
            continue
        info = model.types.get(definition.name)
        if info is None:
            continue
        raw_fields = getattr(info, "_raw_fields", None) or getattr(info, "_raw_input", None) or []
        seen: set[str] = set()
        for f in raw_fields:
            if f.name in seen:
                model.issue("schema-duplicate-field", f"{definition.name}.{f.name} — 필드를 두 번 정의합니다",
                            file=file, pos=f.pos)
            seen.add(f.name)
        if kind == ENUM:
            seen_v: set[str] = set()
            for v in getattr(info, "_raw_enum", []):
                if v.name in seen_v:
                    model.issue("schema-enum-duplicate", f"{definition.name}.{v.name} — enum 값 중복",
                                file=file, pos=v.pos)
                seen_v.add(v.name)
        if kind == UNION:
            seen_m: set[str] = set()
            for member in definition.types:
                if member in seen_m:
                    model.issue("schema-union-duplicate-member",
                                f"union {definition.name} — 멤버 {member} 중복", file=file, pos=definition.pos)
                seen_m.add(member)
        if kind in (OBJECT, INTERFACE):
            for f in raw_fields:
                seen_a: set[str] = set()
                for arg in f.arguments:
                    if arg.name in seen_a:
                        model.issue("schema-duplicate-arg", f"{definition.name}.{f.name}({arg.name}) — 인자 중복",
                                    file=file, pos=arg.pos)
                    seen_a.add(arg.name)

    # extensions
    for file, definition, kind in extensions:
        _merge_extension(model, definition, kind, file)

    # roots
    def apply_operation_types(file: str, operation_types: list[tuple[str, str]], pos: A.Pos | None,
                              explicit: bool) -> None:
        if explicit:
            model.explicit_roots = True
        for op, type_name in operation_types:
            if op in model.roots and model.roots[op] is not None:
                model.issue("schema-duplicate-root",
                            f"schema 루트 {op} 를 두 번 지정합니다 ({model.roots[op]} → {type_name})",
                            file=file, pos=pos)
            model.roots[op] = type_name

    if len(schema_defs) > 1:
        file, extra = schema_defs[1]
        model.issue("schema-duplicate-definition", "schema 정의가 두 번 나옵니다", file=file, pos=extra.pos)
    for file, sdef in schema_defs[:1]:
        _check_directives(model, sdef.directives, "SCHEMA", file)
        apply_operation_types(file, sdef.operation_types, sdef.pos, explicit=True)
    for file, sext in schema_exts:
        _check_directives(model, sext.directives, "SCHEMA", file)
        apply_operation_types(file, sext.operation_types, sext.pos, explicit=True)
    if not model.explicit_roots:
        for op, default in (("query", "Query"), ("mutation", "Mutation"), ("subscription", "Subscription")):
            if default in model.types:
                model.roots[op] = default
    if model.roots["query"] is None:
        model.issue("schema-root-missing", "Query 루트 타입이 없습니다 — 스키마에 쿼리 진입점이 없습니다")
    for op in ("query", "mutation", "subscription"):
        root = model.roots.get(op)
        if root is None:
            continue
        info = model.types.get(root)
        if info is None:
            model.issue("schema-root-missing", f"{op} 루트 타입 {root} 가 정의에 없습니다")
        elif info.kind != OBJECT:
            model.issue("schema-root-not-object",
                        f"{op} 루트 타입 {root} 는 객체(OBJECT)여야 하는데 {KIND_KO.get(info.kind, info.kind)} 입니다",
                        file=info.file, pos=info.pos)

    # structural validation pass
    _validate_types(model, extra_directives)
    return model


def _check_directives(model: SchemaModel, directives: list[A.Directive], location: str, file: str) -> None:
    """Check directive usage on a schema element (unknown, location, args, uniqueness)."""
    seen: dict[str, int] = {}
    for d in directives:
        seen[d.name] = seen.get(d.name, 0) + 1
        info = model.directives.get(d.name)
        if info is None:
            model.issue("schema-directive-unknown", f"@{d.name} — 정의되지 않은 디렉티브", file=file, pos=d.pos)
            continue
        if location not in info.locations:
            model.issue("schema-directive-location-invalid",
                        f"@{d.name} — {location} 위치에 쓸 수 없습니다 (허용: {', '.join(info.locations)})",
                        file=file, pos=d.pos)
        if seen[d.name] == 1 and not info.repeatable and sum(1 for x in directives if x.name == d.name) > 1:
            model.issue("schema-directive-unique",
                        f"@{d.name} — 반복할 수 없는 디렉티브를 두 번 썼습니다", file=file, pos=d.pos)
        arg_names = set()
        for arg in d.arguments:
            arg_names.add(arg.name)
            if arg.name not in info.args:
                model.issue("schema-directive-arg-unknown",
                            f"@{d.name} 에 없는 인자: {arg.name}", file=file, pos=arg.pos)
        for required_name, arg_info in info.args.items():
            if isinstance(arg_info.type, A.NonNullType) and not arg_info.has_default and required_name not in arg_names:
                model.issue("schema-directive-arg-missing",
                            f"@{d.name} — 필수 인자 {required_name} 가 빠졌습니다", file=file, pos=d.pos)


def _contains_named(node) -> str:
    return named_type(node)


def _output_compatible(schema: SchemaModel, impl, iface) -> bool:
    """Is output type ``impl`` a valid narrowing (subtype) of interface type ``iface``?"""
    if isinstance(iface, A.NonNullType):
        if not isinstance(impl, A.NonNullType):
            return False
        return _output_compatible(schema, impl.type, iface.type)
    if isinstance(impl, A.NonNullType):
        return _output_compatible(schema, impl.type, iface)
    if isinstance(iface, A.ListType):
        if not isinstance(impl, A.ListType):
            return False
        return _output_compatible(schema, impl.type, iface.type)
    if isinstance(impl, A.ListType):
        return False
    if not isinstance(iface, A.NamedType) or not isinstance(impl, A.NamedType):
        return False
    if impl.name == iface.name:
        return True
    # covariance: an object/interface field may return a subtype of an abstract type
    if schema.is_abstract(iface.name) and schema.types_overlap(iface.name, impl.name):
        if schema.kind(impl.name) == OBJECT and impl.name in schema.possible_types(iface.name):
            return True
    return False


def _validate_types(model: SchemaModel, extra_directives: set[str] | None = None) -> None:
    # user directives argument types
    for dinfo in model.directives.values():
        if dinfo.builtin:
            continue
        for arg in dinfo.args.values():
            base = named_type(arg.type)
            if base not in model.types:
                model.issue("schema-unknown-type",
                            f"@{dinfo.name}({arg.name}) — 정의 없는 타입 {base}", file=dinfo.file, pos=arg.pos)
            elif not model.is_input_type(base):
                model.issue("schema-arg-not-input-type",
                            f"@{dinfo.name}({arg.name}) — 인자 타입 {base} 는 input 타입이 아닙니다",
                            file=dinfo.file, pos=arg.pos)

    for info in model.user_types():
        file = info.file
        # directives on the type definition
        _check_directives(model, _type_directives(info), _type_location(info.kind), file)

        if info.kind in (OBJECT, INTERFACE):
            for fname in info.field_order:
                f = info.fields[fname]
                _check_directives(model, _field_directives(f), "FIELD_DEFINITION", f.file)
                if fname.startswith("__"):
                    model.issue("schema-reserved-name", f"{info.name}.{fname} — '__' 로 시작하는 필드 이름은 예약되어 있습니다",
                                file=f.file, pos=f.pos)
                base = named_type(f.type)
                if base not in model.types:
                    model.issue("schema-unknown-type", f"{info.name}.{fname}: {type_str(f.type)} — 정의 없는 타입 {base}",
                                file=f.file, pos=f.pos)
                elif not model.is_output_type(base):
                    model.issue("schema-output-field-input-type",
                                f"{info.name}.{fname}: {type_str(f.type)} — input 타입은 반환 타입이 될 수 없습니다",
                                file=f.file, pos=f.pos)
                if f.name.startswith("__") or any(a.startswith("__") for a in f.args):
                    model.issue("schema-reserved-name", f"{info.name}.{fname} — 인자 이름이 '__' 로 시작합니다",
                                file=f.file, pos=f.pos)
                for aname in f.arg_order:
                    arg = f.args[aname]
                    _check_directives(model, _arg_directives(arg), "ARGUMENT_DEFINITION", arg.file)
                    abase = named_type(arg.type)
                    if abase not in model.types:
                        model.issue("schema-unknown-type",
                                    f"{info.name}.{fname}({aname}): {type_str(arg.type)} — 정의 없는 타입 {abase}",
                                    file=arg.file, pos=arg.pos)
                    elif not model.is_input_type(abase):
                        model.issue("schema-arg-not-input-type",
                                    f"{info.name}.{fname}({aname}): {type_str(arg.type)} — 인자 타입은 input 타입이어야 합니다",
                                    file=arg.file, pos=arg.pos)
                    if arg.deprecated and isinstance(arg.type, A.NonNullType) and not arg.has_default:
                        model.issue("schema-deprecated-required",
                                    f"{info.name}.{fname}({aname}) — 기본값 없는 필수 인자는 @deprecated 할 수 없습니다",
                                    file=arg.file, pos=arg.pos)
                if f.deprecated and f.deprecated_reason is None and find_directive(_field_directives(f), "deprecated"):
                    d = find_directive(_field_directives(f), "deprecated")
                    if d is not None and not d.arguments:
                        # design rule (not structural): missing reason is checked by the design rules
                        pass

            # interface implementation checks
            for iface_name in info.interfaces:
                iface = model.types.get(iface_name)
                if iface is None:
                    model.issue("schema-unknown-interface", f"{info.name} implements {iface_name} — 정의 없는 인터페이스",
                                file=file, pos=info.pos)
                    continue
                if iface.kind != INTERFACE:
                    model.issue("schema-unknown-interface",
                                f"{info.name} implements {iface_name} — {iface_name} 는 인터페이스가 아닙니다",
                                file=file, pos=info.pos)
                    continue
                for iface_field_name in iface.field_order:
                    ifield = iface.fields[iface_field_name]
                    if iface_field_name not in info.fields:
                        model.issue("schema-interface-field-missing",
                                    f"{info.name} — 인터페이스 {iface_name}.{iface_field_name} 를 구현하지 않았습니다",
                                    file=file, pos=info.pos)
                        continue
                    own = info.fields[iface_field_name]
                    if not _output_compatible(model, own.type, ifield.type):
                        model.issue("schema-interface-field-type-mismatch",
                                    f"{info.name}.{iface_field_name}: {type_str(own.type)} — 인터페이스 {iface_name}.{iface_field_name}: {type_str(ifield.type)} 와 호환되지 않습니다",
                                    file=own.file, pos=own.pos)
                    for a_name in ifield.arg_order:
                        iarg = ifield.args[a_name]
                        if a_name not in own.args:
                            model.issue("schema-interface-arg-mismatch",
                                        f"{info.name}.{iface_field_name} — 인터페이스 인자 {a_name} 가 빠졌습니다",
                                        file=own.file, pos=own.pos)
                            continue
                        oarg = own.args[a_name]
                        if type_signature(oarg.type) != type_signature(iarg.type):
                            model.issue("schema-interface-arg-mismatch",
                                        f"{info.name}.{iface_field_name}({a_name}): {type_str(oarg.type)} — 인터페이스 인자 타입 {type_str(iarg.type)} 와 다릅니다",
                                        file=oarg.file, pos=oarg.pos)
                    for a_name in own.arg_order:
                        if a_name in ifield.args:
                            continue
                        oarg = own.args[a_name]
                        if isinstance(oarg.type, A.NonNullType) and not oarg.has_default:
                            model.issue("schema-interface-arg-mismatch",
                                        f"{info.name}.{iface_field_name}({a_name}) — 인터페이스에 없는 필수 인자를 더했습니다",
                                        file=oarg.file, pos=oarg.pos)

        elif info.kind == UNION:
            for member in info.union_types:
                mt = model.types.get(member)
                if mt is None:
                    model.issue("schema-unknown-type", f"union {info.name} — 정의 없는 타입 {member}",
                                file=file, pos=info.pos)
                elif mt.kind != OBJECT:
                    model.issue("schema-union-non-object",
                                f"union {info.name} — {member} 는 객체(OBJECT)가 아닙니다 ({KIND_KO.get(mt.kind, mt.kind)})",
                                file=file, pos=info.pos)

        elif info.kind == ENUM:
            if not info.enum_order:
                model.issue("schema-enum-empty", f"enum {info.name} — 값이 하나도 없습니다", file=file, pos=info.pos)
            for vname in info.enum_order:
                v = info.enum_values[vname]
                _check_directives(model, _enum_value_directives(v), "ENUM_VALUE", v.file)

        elif info.kind == INPUT_OBJECT:
            if not info.field_order:
                model.issue("schema-empty-input", f"input {info.name} — 필드가 하나도 없습니다", file=file, pos=info.pos)
            for fname in info.field_order:
                f = info.fields[fname]
                _check_directives(model, _field_directives(f), "INPUT_FIELD_DEFINITION", f.file)
                base = named_type(f.type)
                if base not in model.types:
                    model.issue("schema-unknown-type",
                                f"{info.name}.{fname}: {type_str(f.type)} — 정의 없는 타입 {base}", file=f.file, pos=f.pos)
                elif not model.is_input_type(base):
                    model.issue("schema-input-field-output-type",
                                f"{info.name}.{fname}: {type_str(f.type)} — input 필드에는 input 타입만 쓸 수 있습니다",
                                file=f.file, pos=f.pos)
                if f.deprecated and isinstance(f.type, A.NonNullType) and not f.has_default:
                    model.issue("schema-deprecated-required",
                                f"{info.name}.{fname} — 기본값 없는 필수 input 필드는 @deprecated 할 수 없습니다",
                                file=f.file, pos=f.pos)


# The AST directives are kept next to the model so design checks can see them.
def _type_directives(info: TypeInfo) -> list:
    return getattr(info, "_directives", [])


def _field_directives(field_info) -> list:
    return getattr(field_info, "_directives", [])


def _arg_directives(arg_info) -> list:
    return getattr(arg_info, "_directives", [])


def _enum_value_directives(value_info) -> list:
    return getattr(value_info, "_directives", [])


def _type_location(kind: str) -> str:
    return {SCALAR: "SCALAR", OBJECT: "OBJECT", INTERFACE: "INTERFACE", UNION: "UNION",
            ENUM: "ENUM", INPUT_OBJECT: "INPUT_OBJECT"}.get(kind, "OBJECT")


def attach_directives(model: SchemaModel) -> None:
    """Copy raw AST directive lists onto the model objects (run inside build_schema)."""
    pass


# Patch build_schema to remember directives: wrap _build_typeinfo output.
_orig_build_typeinfo = _build_typeinfo


def _build_typeinfo_with_directives(definition, kind, file):  # type: ignore[no-redef]
    info = _orig_build_typeinfo(definition, kind, file)
    info._directives = list(definition.directives)  # type: ignore[attr-defined]
    for f in info.field_order:
        fi = info.fields[f]
        fi._directives = []
    raw_fields = getattr(info, "_raw_fields", None) or getattr(info, "_raw_input", None) or []
    for f in raw_fields:
        fi = info.fields.get(f.name)
        if fi is not None:
            fi._directives = list(f.directives)
            for arg in getattr(f, "arguments", []) or []:
                if arg.name in fi.args:
                    fi.args[arg.name]._directives = list(arg.directives)
    for v in getattr(info, "_raw_enum", []):
        if v.name in info.enum_values:
            info.enum_values[v.name]._directives = list(v.directives)
    return info


_build_typeinfo = _build_typeinfo_with_directives


# Extension fields also need their directives kept.
_orig_merge_extension = _merge_extension


def _merge_extension_with_directives(model, definition, kind, file):  # type: ignore[no-redef]
    before_fields = {name: set(base.fields) for name, base in model.types.items()}
    before_enums = {name: set(base.enum_values) for name, base in model.types.items()}
    _orig_merge_extension(model, definition, kind, file)
    if kind in (OBJECT, INTERFACE, INPUT_OBJECT):
        base = model.types.get(definition.name)
        if base is not None:
            for f in definition.fields:
                if f.name in base.fields and f.name not in before_fields.get(base.name, set()):
                    fi = base.fields[f.name]
                    fi._directives = list(f.directives)  # type: ignore[attr-defined]
                    for arg in f.arguments:
                        if arg.name in fi.args:
                            fi.args[arg.name]._directives = list(arg.directives)  # type: ignore[attr-defined]
    elif kind == ENUM:
        base = model.types.get(definition.name)
        if base is not None:
            for v in definition.values:
                if v.name in base.enum_values and v.name not in before_enums.get(base.name, set()):
                    base.enum_values[v.name]._directives = list(v.directives)  # type: ignore[attr-defined]


_merge_extension = _merge_extension_with_directives
