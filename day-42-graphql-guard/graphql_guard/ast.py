"""AST nodes for GraphQL SDL and executable documents.

Every node carries ``pos`` — line, column and source offsets — so that a
finding or an auto-fix can point at the exact slice of the source file.
Nothing here interprets a schema; that is ``schema.py``'s job.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Pos:
    line: int = 1
    col: int = 1
    start: int = 0
    end: int = 0


# --------------------------------------------------------------------------- values


@dataclass
class Variable:
    name: str
    pos: Pos | None = None


@dataclass
class IntValue:
    value: int
    raw: str = ""
    pos: Pos | None = None


@dataclass
class FloatValue:
    value: float
    raw: str = ""
    pos: Pos | None = None


@dataclass
class StringValue:
    value: str
    block: bool = False
    pos: Pos | None = None


@dataclass
class BooleanValue:
    value: bool
    pos: Pos | None = None


@dataclass
class NullValue:
    pos: Pos | None = None


@dataclass
class EnumValue:
    value: str
    pos: Pos | None = None


@dataclass
class ListValue:
    values: list = field(default_factory=list)
    pos: Pos | None = None


@dataclass
class ObjectField:
    name: str
    value: object
    pos: Pos | None = None


@dataclass
class ObjectValue:
    fields: list[ObjectField] = field(default_factory=list)
    pos: Pos | None = None


# --------------------------------------------------------------------------- types


@dataclass
class NamedType:
    name: str
    pos: Pos | None = None


@dataclass
class ListType:
    type: object
    pos: Pos | None = None


@dataclass
class NonNullType:
    type: object
    pos: Pos | None = None


# --------------------------------------------------------------------------- shared


@dataclass
class Argument:
    name: str
    value: object
    pos: Pos | None = None


@dataclass
class Directive:
    name: str
    arguments: list[Argument] = field(default_factory=list)
    pos: Pos | None = None


# --------------------------------------------------------------------------- SDL


@dataclass
class InputValueDefinition:
    name: str
    type: object
    default_value: object | None = None
    directives: list[Directive] = field(default_factory=list)
    description: str | None = None
    pos: Pos | None = None


@dataclass
class FieldDefinition:
    name: str
    arguments: list[InputValueDefinition] = field(default_factory=list)
    type: object | None = None
    directives: list[Directive] = field(default_factory=list)
    description: str | None = None
    pos: Pos | None = None


@dataclass
class EnumValueDefinition:
    name: str
    directives: list[Directive] = field(default_factory=list)
    description: str | None = None
    pos: Pos | None = None


@dataclass
class SchemaDefinition:
    description: str | None = None
    directives: list[Directive] = field(default_factory=list)
    operation_types: list[tuple[str, str]] = field(default_factory=list)
    pos: Pos | None = None


@dataclass
class SchemaExtension:
    directives: list[Directive] = field(default_factory=list)
    operation_types: list[tuple[str, str]] = field(default_factory=list)
    pos: Pos | None = None


@dataclass
class ScalarTypeDefinition:
    name: str = ""
    directives: list[Directive] = field(default_factory=list)
    description: str | None = None
    extend: bool = False
    pos: Pos | None = None


@dataclass
class ObjectTypeDefinition:
    name: str = ""
    interfaces: list[str] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    fields: list[FieldDefinition] = field(default_factory=list)
    description: str | None = None
    extend: bool = False
    pos: Pos | None = None


@dataclass
class InterfaceTypeDefinition:
    name: str = ""
    interfaces: list[str] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    fields: list[FieldDefinition] = field(default_factory=list)
    description: str | None = None
    extend: bool = False
    pos: Pos | None = None


@dataclass
class UnionTypeDefinition:
    name: str = ""
    directives: list[Directive] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    description: str | None = None
    extend: bool = False
    pos: Pos | None = None


@dataclass
class EnumTypeDefinition:
    name: str = ""
    directives: list[Directive] = field(default_factory=list)
    values: list[EnumValueDefinition] = field(default_factory=list)
    description: str | None = None
    extend: bool = False
    pos: Pos | None = None


@dataclass
class InputObjectTypeDefinition:
    name: str = ""
    directives: list[Directive] = field(default_factory=list)
    fields: list[InputValueDefinition] = field(default_factory=list)
    description: str | None = None
    extend: bool = False
    pos: Pos | None = None


@dataclass
class DirectiveDefinition:
    name: str = ""
    arguments: list[InputValueDefinition] = field(default_factory=list)
    repeatable: bool = False
    locations: list[str] = field(default_factory=list)
    description: str | None = None
    pos: Pos | None = None


# --------------------------------------------------------------------------- executable


@dataclass
class VariableDefinition:
    name: str
    type: object
    default_value: object | None = None
    directives: list[Directive] = field(default_factory=list)
    pos: Pos | None = None


@dataclass
class SelectionSet:
    selections: list = field(default_factory=list)
    pos: Pos | None = None


@dataclass
class Field:
    alias: str | None
    name: str
    arguments: list[Argument] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    selection_set: SelectionSet | None = None
    pos: Pos | None = None


@dataclass
class FragmentSpread:
    name: str
    directives: list[Directive] = field(default_factory=list)
    pos: Pos | None = None


@dataclass
class InlineFragment:
    type_condition: str | None
    directives: list[Directive] = field(default_factory=list)
    selection_set: SelectionSet | None = None
    pos: Pos | None = None


@dataclass
class OperationDefinition:
    operation: str
    name: str | None = None
    variables: list[VariableDefinition] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    selection_set: SelectionSet | None = None
    shorthand: bool = False
    name_insert: int | None = None
    pos: Pos | None = None


@dataclass
class FragmentDefinition:
    name: str
    type_condition: str
    directives: list[Directive] = field(default_factory=list)
    selection_set: SelectionSet | None = None
    pos: Pos | None = None


@dataclass
class Document:
    definitions: list = field(default_factory=list)
    source: str = ""
    path: str = ""
    pos: Pos | None = None

    def operations(self) -> list[OperationDefinition]:
        return [d for d in self.definitions if isinstance(d, OperationDefinition)]

    def fragments(self) -> list[FragmentDefinition]:
        return [d for d in self.definitions if isinstance(d, FragmentDefinition)]

    def schema_definitions(self) -> list:
        """Everything that is not an executable definition."""
        return [d for d in self.definitions
                if not isinstance(d, (OperationDefinition, FragmentDefinition))]


SDL_TYPES = (ScalarTypeDefinition, ObjectTypeDefinition, InterfaceTypeDefinition,
             UnionTypeDefinition, EnumTypeDefinition, InputObjectTypeDefinition)
