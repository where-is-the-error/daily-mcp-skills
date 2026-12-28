"""Recursive-descent GraphQL parser for SDL and executable documents.

It follows the shape of the GraphQL grammar: one ``Document`` holds type
system definitions, executable operations and fragments. Descriptions are
kept as string nodes so design rules can tell "no description" from an
empty one. Every node gets a ``Pos`` (line, column, start, end offset).
"""

from __future__ import annotations

from . import ast as A
from .errors import LexError, ParseError
from .lexer import Lexer, Token

OPERATION_KEYWORDS = ("query", "mutation", "subscription")
SCHEMA_KEYWORDS = ("schema", "scalar", "type", "interface", "union", "enum", "input", "directive")
DIRECTIVE_LOCATIONS = {
    "QUERY", "MUTATION", "SUBSCRIPTION", "FIELD", "FRAGMENT_DEFINITION", "FRAGMENT_SPREAD",
    "INLINE_FRAGMENT", "VARIABLE_DEFINITION", "SCHEMA", "SCALAR", "OBJECT", "FIELD_DEFINITION",
    "ARGUMENT_DEFINITION", "INTERFACE", "UNION", "ENUM", "ENUM_VALUE", "INPUT_OBJECT",
    "INPUT_FIELD_DEFINITION",
}


class Parser:
    def __init__(self, source: str):
        self.source = source
        try:
            self.tokens = Lexer(source).tokenize()
        except LexError as exc:
            raise exc
        self.i = 0

    # -- token helpers ------------------------------------------------------
    @property
    def current(self) -> Token:
        return self.tokens[self.i]

    def peek(self, offset: int = 0) -> Token:
        index = min(self.i + offset, len(self.tokens) - 1)
        return self.tokens[index]

    def advance(self) -> Token:
        tok = self.tokens[self.i]
        if self.i < len(self.tokens) - 1:
            self.i += 1
        return tok

    def prev(self) -> Token:
        return self.tokens[max(0, self.i - 1)]

    def at_punct(self, text: str) -> bool:
        return self.current.is_punct(text)

    def at_name(self, text: str | None = None) -> bool:
        return self.current.is_name(text)

    def fail(self, code: str, message: str, token: Token | None = None) -> ParseError:
        tok = token or self.current
        return ParseError(code=code, message=message, line=tok.line, col=tok.col, index=tok.start)

    def expect_punct(self, text: str) -> Token:
        if not self.at_punct(text):
            raise self.fail("unexpected_token",
                            f"'{text}' 가 와야 하는데 {self._describe(self.current)} 가 왔습니다")
        return self.advance()

    def expect_name(self, text: str | None = None) -> Token:
        if self.current.kind != "NAME" or (text is not None and self.current.value != text):
            wanted = f"'{text}'" if text else "이름(Name)"
            raise self.fail("expected_name",
                            f"{wanted} 이 와야 하는데 {self._describe(self.current)} 가 왔습니다")
        return self.advance()

    def expect_keyword(self, text: str) -> Token:
        return self.expect_name(text)

    @staticmethod
    def _describe(tok: Token) -> str:
        if tok.kind == "EOF":
            return "파일 끝"
        if tok.kind == "STRING":
            return "문자열"
        return f"'{tok.raw}'"

    def pos(self, start: Token) -> A.Pos:
        return A.Pos(line=start.line, col=start.col, start=start.start, end=self.prev().end)

    def pos_from_offset(self, start: Token) -> A.Pos:
        return self.pos(start)

    # -- document -----------------------------------------------------------
    def document(self) -> A.Document:
        definitions: list = []
        start = self.current
        while self.current.kind != "EOF":
            definitions.append(self.definition())
        if not definitions:
            raise self.fail("empty_document", "문서가 비어 있습니다", start)
        return A.Document(definitions=definitions, source=self.source,
                          pos=A.Pos(line=start.line, col=start.col, start=start.start, end=self.prev().end))

    def definition(self):
        tok = self.current
        if tok.is_punct("{"):
            return self.operation(shorthand=True)
        if tok.kind == "STRING":
            desc_token = self.advance()
            description = desc_token.value
            nxt = self.current
            if nxt.kind != "NAME":
                raise self.fail("unexpected_token",
                                f"설명 뒤에는 정의가 와야 하는데 {self._describe(nxt)} 가 왔습니다")
            return self.type_system_definition(description, desc_token)
        if tok.kind != "NAME":
            raise self.fail("unexpected_token", f"정의가 와야 하는데 {self._describe(tok)} 가 왔습니다")
        if tok.value in OPERATION_KEYWORDS:
            return self.operation()
        if tok.value == "fragment":
            return self.fragment_definition()
        return self.type_system_definition(None, None)

    # -- executable ---------------------------------------------------------
    def operation(self, shorthand: bool = False):
        start = self.current
        if shorthand:
            selection_set = self.selection_set()
            return A.OperationDefinition(operation="query", name=None, selection_set=selection_set,
                                         shorthand=True, name_insert=start.start,
                                         pos=A.Pos(line=start.line, col=start.col,
                                                   start=start.start, end=self.prev().end))
        keyword = self.advance()
        operation = keyword.value
        name = None
        if self.current.kind == "NAME":
            name = self.advance().value
        variables: list[A.VariableDefinition] = []
        if self.at_punct("("):
            variables = self.variable_definitions()
        directives = self.directives(const=False)
        selection_set = self.selection_set()
        return A.OperationDefinition(operation=operation, name=name, variables=variables,
                                     directives=directives, selection_set=selection_set,
                                     shorthand=False, name_insert=keyword.end,
                                     pos=A.Pos(line=start.line, col=start.col,
                                               start=start.start, end=self.prev().end))

    def variable_definitions(self) -> list[A.VariableDefinition]:
        self.expect_punct("(")
        out: list[A.VariableDefinition] = []
        if self.at_punct(")"):
            raise self.fail("empty_variable_definitions", "변수 목록이 비어 있습니다 ()")
        while not self.at_punct(")"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "변수 목록이 닫히지 않았습니다")
            start = self.expect_punct("$")
            name = self.expect_name().value
            self.expect_punct(":")
            type_node = self.type_ref()
            default = None
            if self.at_punct("="):
                self.advance()
                default = self.value(const=True)
            directives = self.directives(const=True)
            out.append(A.VariableDefinition(name=name, type=type_node, default_value=default,
                                            directives=directives, pos=self.pos(start)))
        self.expect_punct(")")
        return out

    def selection_set(self) -> A.SelectionSet:
        start = self.expect_punct("{")
        selections: list = []
        if self.at_punct("}"):
            raise self.fail("empty_selection", "선택 집합이 비어 있습니다 {}")
        while not self.at_punct("}"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "선택 집합이 닫히지 않았습니다 ('}' 없음)")
            selections.append(self.selection())
        self.expect_punct("}")
        return A.SelectionSet(selections=selections, pos=self.pos(start))

    def selection(self):
        if self.at_punct("..."):
            return self.fragment_selection()
        if self.current.kind != "NAME":
            raise self.fail("expected_selection",
                            f"필드나 '...' 가 와야 하는데 {self._describe(self.current)} 가 왔습니다")
        start = self.current
        first = self.advance().value
        alias = None
        if self.at_punct(":"):
            self.advance()
            alias = first
            name = self.expect_name().value
        else:
            name = first
        arguments = self.arguments(const=False) if self.at_punct("(") else []
        directives = self.directives(const=False)
        selection_set = self.selection_set() if self.at_punct("{") else None
        return A.Field(alias=alias, name=name, arguments=arguments, directives=directives,
                       selection_set=selection_set, pos=self.pos(start))

    def fragment_selection(self):
        start = self.expect_punct("...")
        if self.at_name("on"):
            self.advance()
            type_condition = self.expect_name().value
            directives = self.directives(const=False)
            selection_set = self.selection_set()
            return A.InlineFragment(type_condition=type_condition, directives=directives,
                                    selection_set=selection_set, pos=self.pos(start))
        if self.current.kind == "NAME":
            name = self.advance().value
            directives = self.directives(const=False)
            return A.FragmentSpread(name=name, directives=directives, pos=self.pos(start))
        # inline fragment without type condition: ... @include(if: $x) { ... }
        directives = self.directives(const=False)
        selection_set = self.selection_set()
        return A.InlineFragment(type_condition=None, directives=directives,
                                selection_set=selection_set, pos=self.pos(start))

    def fragment_definition(self):
        start = self.expect_keyword("fragment")
        name_tok = self.expect_name()
        if name_tok.value == "on":
            raise self.fail("unexpected_token", "fragment 이름은 'on' 일 수 없습니다", name_tok)
        self.expect_keyword("on")
        type_condition = self.expect_name().value
        directives = self.directives(const=False)
        selection_set = self.selection_set()
        return A.FragmentDefinition(name=name_tok.value, type_condition=type_condition,
                                    directives=directives, selection_set=selection_set,
                                    pos=self.pos(start))

    # -- common syntax ------------------------------------------------------
    def arguments(self, const: bool) -> list[A.Argument]:
        self.expect_punct("(")
        out: list[A.Argument] = []
        if self.at_punct(")"):
            raise self.fail("empty_arguments", "인자 목록이 비어 있습니다 ()")
        while not self.at_punct(")"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "인자 목록이 닫히지 않았습니다")
            start = self.current
            name = self.expect_name().value
            self.expect_punct(":")
            value = self.value(const=const)
            out.append(A.Argument(name=name, value=value, pos=self.pos(start)))
        self.expect_punct(")")
        return out

    def directives(self, const: bool) -> list[A.Directive]:
        out: list[A.Directive] = []
        while self.at_punct("@"):
            start = self.advance()
            name = self.expect_name().value
            arguments = self.arguments(const=const) if self.at_punct("(") else []
            out.append(A.Directive(name=name, arguments=arguments, pos=self.pos(start)))
        return out

    def value(self, const: bool):
        tok = self.current
        if tok.is_punct("$"):
            if const:
                raise self.fail("unexpected_variable", "여기에는 변수($)를 쓸 수 없습니다")
            self.advance()
            name = self.expect_name().value
            return A.Variable(name=name, pos=self.pos(tok))
        if tok.kind == "INT":
            self.advance()
            return A.IntValue(value=int(tok.value), raw=tok.raw, pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
        if tok.kind == "FLOAT":
            self.advance()
            return A.FloatValue(value=float(tok.value), raw=tok.raw, pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
        if tok.kind == "STRING":
            self.advance()
            return A.StringValue(value=str(tok.value), block=tok.block,
                                 pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
        if tok.kind == "NAME":
            self.advance()
            if tok.value == "true":
                return A.BooleanValue(value=True, pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
            if tok.value == "false":
                return A.BooleanValue(value=False, pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
            if tok.value == "null":
                return A.NullValue(pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
            return A.EnumValue(value=tok.value, pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
        if tok.is_punct("["):
            start = self.advance()
            values: list = []
            while not self.at_punct("]"):
                if self.current.kind == "EOF":
                    raise self.fail("unexpected_eof", "리스트가 닫히지 않았습니다 ('[')")
                values.append(self.value(const=const))
            self.expect_punct("]")
            return A.ListValue(values=values, pos=self.pos(start))
        if tok.is_punct("{"):
            start = self.advance()
            fields: list[A.ObjectField] = []
            while not self.at_punct("}"):
                if self.current.kind == "EOF":
                    raise self.fail("unexpected_eof", "입력 객체가 닫히지 않았습니다 ('{')")
                fstart = self.current
                fname = self.expect_name().value
                self.expect_punct(":")
                fvalue = self.value(const=const)
                fields.append(A.ObjectField(name=fname, value=fvalue, pos=self.pos(fstart)))
            self.expect_punct("}")
            return A.ObjectValue(fields=fields, pos=self.pos(start))
        raise self.fail("expected_value", f"값이 와야 하는데 {self._describe(tok)} 가 왔습니다")

    def type_ref(self):
        tok = self.current
        if tok.is_punct("["):
            start = self.advance()
            inner = self.type_ref()
            self.expect_punct("]")
            node = A.ListType(type=inner, pos=self.pos(start))
        elif tok.kind == "NAME":
            self.advance()
            node = A.NamedType(name=tok.value, pos=A.Pos(tok.line, tok.col, tok.start, tok.end))
        else:
            raise self.fail("expected_type", f"타입이 와야 하는데 {self._describe(tok)} 가 왔습니다")
        if self.at_punct("!"):
            bang = self.advance()
            node = A.NonNullType(type=node, pos=A.Pos(tok.line, tok.col, tok.start, bang.end))
        return node

    # -- type system --------------------------------------------------------
    def type_system_definition(self, description: str | None, desc_token: Token | None):
        tok = self.current
        if tok.kind != "NAME":
            raise self.fail("unexpected_token", f"정의가 와야 하는데 {self._describe(tok)} 가 왔습니다")
        if tok.value == "extend":
            if description is not None:
                raise self.fail("unexpected_description", "extend 정의에는 설명을 붙일 수 없습니다", tok)
            return self.extension()
        handler = {
            "schema": self.schema_definition,
            "scalar": self.scalar_definition,
            "type": self.object_definition,
            "interface": self.interface_definition,
            "union": self.union_definition,
            "enum": self.enum_definition,
            "input": self.input_definition,
            "directive": self.directive_definition,
        }.get(tok.value)
        if handler is None:
            raise self.fail("unexpected_token", f"모르는 정의 키워드: {tok.value}")
        return handler(description)

    def extension(self):
        start = self.expect_keyword("extend")
        tok = self.current
        if tok.kind != "NAME":
            raise self.fail("unexpected_token", f"extend 뒤에는 종류가 와야 합니다")
        kind = tok.value
        if kind == "schema":
            self.advance()
            directives = self.directives(const=True)
            operation_types = self.operation_type_definitions() if self.at_punct("{") else []
            if not directives and not operation_types:
                raise self.fail("empty_extension", "extend schema 에 바뀌는 것이 없습니다")
            return A.SchemaExtension(directives=directives, operation_types=operation_types,
                                     pos=self.pos(start))
        if kind == "scalar":
            self.advance()
            name = self.expect_name().value
            directives = self.directives(const=True)
            if not directives:
                raise self.fail("empty_extension", "extend scalar 에 바뀌는 것이 없습니다")
            return A.ScalarTypeDefinition(name=name, directives=directives, extend=True, pos=self.pos(start))
        if kind in ("type", "interface"):
            node = self.object_like(description=None, extend=True)
            return node
        if kind == "union":
            self.advance()
            name = self.expect_name().value
            directives = self.directives(const=True)
            types = self.union_members() if self.at_punct("=") else []
            if not directives and not types:
                raise self.fail("empty_extension", "extend union 에 바뀌는 것이 없습니다")
            return A.UnionTypeDefinition(name=name, directives=directives, types=types,
                                         extend=True, pos=self.pos(start))
        if kind == "enum":
            self.advance()
            name = self.expect_name().value
            directives = self.directives(const=True)
            values = self.enum_values() if self.at_punct("{") else []
            if not directives and not values:
                raise self.fail("empty_extension", "extend enum 에 바뀌는 것이 없습니다")
            return A.EnumTypeDefinition(name=name, directives=directives, values=values,
                                        extend=True, pos=self.pos(start))
        if kind == "input":
            self.advance()
            name = self.expect_name().value
            directives = self.directives(const=True)
            fields = self.input_fields() if self.at_punct("{") else []
            if not directives and not fields:
                raise self.fail("empty_extension", "extend input 에 바뀌는 것이 없습니다")
            return A.InputObjectTypeDefinition(name=name, directives=directives, fields=fields,
                                               extend=True, pos=self.pos(start))
        raise self.fail("unexpected_token", f"extend 뒤에 올 수 없는 종류: {kind}")

    def schema_definition(self, description: str | None):
        start = self.expect_keyword("schema")
        directives = self.directives(const=True)
        operation_types = self.operation_type_definitions() if self.at_punct("{") else []
        return A.SchemaDefinition(description=description, directives=directives,
                                  operation_types=operation_types, pos=self.pos(start))

    def operation_type_definitions(self) -> list[tuple[str, str]]:
        self.expect_punct("{")
        out: list[tuple[str, str]] = []
        if self.at_punct("}"):
            raise self.fail("empty_schema", "schema 블록이 비어 있습니다")
        while not self.at_punct("}"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "schema 블록이 닫히지 않았습니다")
            op_tok = self.expect_name()
            if op_tok.value not in OPERATION_KEYWORDS:
                raise self.fail("unexpected_token",
                                f"query·mutation·subscription 중 하나가 와야 합니다: {op_tok.value}", op_tok)
            self.expect_punct(":")
            type_name = self.expect_name().value
            out.append((op_tok.value, type_name))
        self.expect_punct("}")
        return out

    def scalar_definition(self, description: str | None):
        start = self.expect_keyword("scalar")
        name = self.expect_name().value
        directives = self.directives(const=True)
        return A.ScalarTypeDefinition(name=name, directives=directives, description=description,
                                      pos=self.pos(start))

    def implements_clause(self) -> list[str]:
        if not self.at_name("implements"):
            return []
        self.advance()
        if self.at_punct("&"):
            self.advance()
        out = [self.expect_name().value]
        while self.at_punct("&"):
            self.advance()
            out.append(self.expect_name().value)
        return out

    def object_like(self, description: str | None, extend: bool):
        kind_tok = self.expect_name()
        kind = kind_tok.value
        name = self.expect_name().value
        interfaces = self.implements_clause()
        directives = self.directives(const=True)
        fields = self.fields_definition() if self.at_punct("{") else []
        if extend and not (interfaces or directives or fields):
            raise self.fail("empty_extension", f"extend {kind} 에 바뀌는 것이 없습니다")
        common = dict(name=name, interfaces=interfaces, directives=directives, fields=fields,
                      description=description, extend=extend, pos=self.pos(kind_tok))
        if kind == "type":
            return A.ObjectTypeDefinition(**common)
        return A.InterfaceTypeDefinition(**common)

    def object_definition(self, description: str | None):
        return self.object_like(description, extend=False)

    def interface_definition(self, description: str | None):
        return self.object_like(description, extend=False)

    def fields_definition(self) -> list[A.FieldDefinition]:
        self.expect_punct("{")
        out: list[A.FieldDefinition] = []
        if self.at_punct("}"):
            raise self.fail("empty_fields", "필드 정의가 비어 있습니다 {}")
        while not self.at_punct("}"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "필드 정의가 닫히지 않았습니다 ('{')")
            out.append(self.field_definition())
        self.expect_punct("}")
        return out

    def field_definition(self) -> A.FieldDefinition:
        description = None
        if self.current.kind == "STRING":
            description = self.advance().value
        start = self.current
        if start.kind != "NAME":
            raise self.fail("expected_name", f"필드 이름이 와야 하는데 {self._describe(start)} 가 왔습니다")
        name = self.advance().value
        arguments: list[A.InputValueDefinition] = []
        if self.at_punct("("):
            arguments = self.arguments_definition()
        self.expect_punct(":")
        type_node = self.type_ref()
        directives = self.directives(const=True)
        return A.FieldDefinition(name=name, arguments=arguments, type=type_node, directives=directives,
                                 description=description, pos=self.pos(start))

    def arguments_definition(self) -> list[A.InputValueDefinition]:
        self.expect_punct("(")
        out: list[A.InputValueDefinition] = []
        if self.at_punct(")"):
            raise self.fail("empty_arguments", "인자 정의가 비어 있습니다 ()")
        while not self.at_punct(")"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "인자 정의가 닫히지 않았습니다 ('(')")
            out.append(self.input_value_definition())
        self.expect_punct(")")
        return out

    def input_value_definition(self) -> A.InputValueDefinition:
        description = None
        if self.current.kind == "STRING":
            description = self.advance().value
        start = self.current
        if start.kind != "NAME":
            raise self.fail("expected_name", f"인자 이름이 와야 하는데 {self._describe(start)} 가 왔습니다")
        name = self.advance().value
        self.expect_punct(":")
        type_node = self.type_ref()
        default = None
        if self.at_punct("="):
            self.advance()
            default = self.value(const=True)
        directives = self.directives(const=True)
        return A.InputValueDefinition(name=name, type=type_node, default_value=default,
                                      directives=directives, description=description, pos=self.pos(start))

    def union_definition(self, description: str | None):
        start = self.expect_keyword("union")
        name = self.expect_name().value
        directives = self.directives(const=True)
        types = self.union_members() if self.at_punct("=") else []
        return A.UnionTypeDefinition(name=name, directives=directives, types=types,
                                     description=description, pos=self.pos(start))

    def union_members(self) -> list[str]:
        self.expect_punct("=")
        if self.at_punct("|"):
            self.advance()
        out = [self.expect_name().value]
        while self.at_punct("|"):
            self.advance()
            out.append(self.expect_name().value)
        return out

    def enum_definition(self, description: str | None):
        start = self.expect_keyword("enum")
        name = self.expect_name().value
        directives = self.directives(const=True)
        values = self.enum_values() if self.at_punct("{") else []
        return A.EnumTypeDefinition(name=name, directives=directives, values=values,
                                    description=description, pos=self.pos(start))

    def enum_values(self) -> list[A.EnumValueDefinition]:
        self.expect_punct("{")
        out: list[A.EnumValueDefinition] = []
        if self.at_punct("}"):
            raise self.fail("empty_enum", "enum 값이 비어 있습니다 {}")
        while not self.at_punct("}"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "enum 값이 닫히지 않았습니다 ('{')")
            description = None
            if self.current.kind == "STRING":
                description = self.advance().value
            start = self.current
            tok = self.expect_name()
            if tok.value in ("true", "false", "null"):
                raise self.fail("unexpected_token", f"enum 값은 '{tok.value}' 일 수 없습니다", tok)
            directives = self.directives(const=True)
            out.append(A.EnumValueDefinition(name=tok.value, directives=directives,
                                             description=description, pos=self.pos(start)))
        self.expect_punct("}")
        return out

    def input_definition(self, description: str | None):
        start = self.expect_keyword("input")
        name = self.expect_name().value
        directives = self.directives(const=True)
        fields = self.input_fields() if self.at_punct("{") else []
        return A.InputObjectTypeDefinition(name=name, directives=directives, fields=fields,
                                           description=description, pos=self.pos(start))

    def input_fields(self) -> list[A.InputValueDefinition]:
        self.expect_punct("{")
        out: list[A.InputValueDefinition] = []
        if self.at_punct("}"):
            raise self.fail("empty_fields", "input 필드가 비어 있습니다 {}")
        while not self.at_punct("}"):
            if self.current.kind == "EOF":
                raise self.fail("unexpected_eof", "input 필드가 닫히지 않았습니다 ('{')")
            out.append(self.input_value_definition())
        self.expect_punct("}")
        return out

    def directive_definition(self, description: str | None):
        start = self.expect_keyword("directive")
        self.expect_punct("@")
        name = self.expect_name().value
        arguments = self.arguments_definition() if self.at_punct("(") else []
        repeatable = False
        if self.at_name("repeatable"):
            self.advance()
            repeatable = True
        self.expect_keyword("on")
        if self.at_punct("|"):
            self.advance()
        locations: list[str] = []
        tok = self.expect_name()
        locations.append(tok.value)
        while self.at_punct("|"):
            self.advance()
            locations.append(self.expect_name().value)
        return A.DirectiveDefinition(name=name, arguments=arguments, repeatable=repeatable,
                                     locations=locations, description=description, pos=self.pos(start))


def parse_document(source: str, path: str = "") -> A.Document:
    document = Parser(source).document()
    document.path = path
    return document


def parse_schema(source: str, path: str = "schema.graphql") -> A.Document:
    return parse_document(source, path)


def parse_operation(source: str, path: str = "operation.graphql") -> A.Document:
    return parse_document(source, path)
