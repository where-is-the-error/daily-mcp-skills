"""`.proto` 파서 — proto2 · proto3 · edition 선언을 읽는다.

표준 라이브러리만 쓴다. 구문 오류는 `ParseError`(줄·열 포함)로 던지고,
bundle 이 그 파일을 `parse-error` 로 남긴다.
"""

from __future__ import annotations

from . import ast
from .errors import ParseError
from .lexer import Comment, Token, leading_comment, tokenize


class Parser:
    def __init__(self, source: str, path: str = ""):
        self.source = source
        self.path = path
        self.tokens, self.comments = tokenize(source, path)
        self.pos = 0

    # ------------------------------------------------------------------ 토큰
    def peek(self, k: int = 0) -> Token:
        idx = self.pos + k
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def error(self, message: str, tok: Token | None = None):
        t = tok or self.peek()
        raise ParseError(message, line=t.line, col=t.col, file=self.path)

    def expect_sym(self, value: str) -> Token:
        tok = self.peek()
        if not tok.is_sym(value):
            self.error(f"'{value}' 기대 — {tok.value!r} 발견", tok)
        return self.advance()

    def expect_ident(self, value: str | None = None) -> Token:
        tok = self.peek()
        if tok.kind != "ident" or (value is not None and tok.value != value):
            want = value if value is not None else "식별자"
            self.error(f"{want} 기대 — {tok.value!r} 발견", tok)
        return self.advance()

    def _comment_at(self, line: int) -> str:
        return leading_comment(self.comments, line)

    # ------------------------------------------------------------------ 파일
    def parse_file(self) -> ast.FileNode:
        node = ast.FileNode(path=self.path, source=self.source)
        while self.peek().kind != "eof":
            tok = self.peek()
            if tok.is_sym(";"):
                self.advance()
                continue
            if tok.kind != "ident":
                self.error(f"파일 수준에서 예상 못 한 토큰 {tok.value!r}", tok)
            kw = tok.value
            if kw == "local":
                # 최신 protobuf 의 파일 안 가시성 수정자 (local message ...)
                self.advance()
                continue
            if kw == "syntax":
                self.advance()
                self.expect_sym("=")
                st = self.peek()
                if st.kind != "string":
                    self.error("syntax 값은 문자열이어야 합니다", st)
                self.advance()
                self.expect_sym(";")
                node.syntax = str(st.value)
                node.syntax_line = tok.line
            elif kw == "edition":
                self.advance()
                self.expect_sym("=")
                et = self.peek()
                if et.kind != "string":
                    self.error("edition 값은 문자열이어야 합니다", et)
                self.advance()
                self.expect_sym(";")
                node.edition = str(et.value)
                node.syntax_line = tok.line
            elif kw == "package":
                self.advance()
                node.package = self.parse_full_name()
                node.package_line = tok.line
                self.expect_sym(";")
            elif kw == "import":
                node.imports.append(self.parse_import())
            elif kw == "option":
                node.options.append(self.parse_option_stmt())
            elif kw == "message":
                node.messages.append(self.parse_message())
            elif kw == "enum":
                node.enums.append(self.parse_enum())
            elif kw == "service":
                node.services.append(self.parse_service())
            elif kw == "extend":
                node.extends.append(self.parse_extend())
            else:
                self.error(f"알 수 없는 선언 {kw!r}", tok)
        return node

    def parse_full_name(self) -> str:
        first = self.expect_ident()
        name = str(first.value)
        while self.peek().is_sym(".") and self.peek(1).kind == "ident":
            self.advance()
            name += "." + str(self.advance().value)
        return name

    def parse_type_ref(self) -> str:
        prefix = ""
        if self.peek().is_sym("."):
            self.advance()
            prefix = "."
        tok = self.peek()
        if tok.kind != "ident":
            self.error(f"타입 이름 기대 — {tok.value!r} 발견", tok)
        name = prefix + str(self.advance().value)
        while self.peek().is_sym(".") and self.peek(1).kind == "ident":
            self.advance()
            name += "." + str(self.advance().value)
        return name

    def parse_import(self) -> ast.ImportNode:
        tok = self.expect_ident("import")
        modifier = None
        if self.peek().kind == "ident" and self.peek().value in ("public", "weak", "option"):
            modifier = str(self.advance().value)
        st = self.peek()
        if st.kind != "string":
            self.error("import 경로는 문자열이어야 합니다", st)
        self.advance()
        end = self.expect_sym(";")
        return ast.ImportNode(path=str(st.value), modifier=modifier, line=tok.line, end_line=end.line)

    # ------------------------------------------------------------------ 옵션
    def parse_option_stmt(self) -> ast.Option:
        self.expect_ident("option")
        opt = self.parse_option_assignment()
        self.expect_sym(";")
        return opt

    def parse_option_assignment(self) -> ast.Option:
        line = self.peek().line
        col = self.peek().col
        name = self.parse_option_name()
        self.expect_sym("=")
        value = self.parse_value()
        return ast.Option(name=name, value=value, line=line, col=col)

    def parse_option_name(self) -> str:
        parts: list[str] = []
        while True:
            if self.peek().is_sym("("):
                self.advance()
                inner = ""
                if self.peek().is_sym("."):
                    self.advance()
                    inner = "."
                inner += self.parse_full_name()
                self.expect_sym(")")
                parts.append("(" + inner + ")")
            elif self.peek().kind == "ident":
                parts.append(str(self.advance().value))
            else:
                self.error("옵션 이름 기대")
            if self.peek().is_sym(".") and (self.peek(1).kind == "ident" or self.peek(1).is_sym("(")):
                self.advance()
                continue
            break
        return ".".join(parts)

    def parse_value(self):
        tok = self.peek()
        if tok.kind == "string":
            pieces = []
            while self.peek().kind == "string":
                pieces.append(str(self.advance().value))
            return "".join(pieces)
        if tok.is_sym("{"):
            return self.parse_aggregate()
        if tok.is_sym("["):
            self.advance()
            items = []
            while not self.peek().is_sym("]"):
                if self.peek().kind == "eof":
                    self.error("']' 기대")
                items.append(self.parse_value())
                if self.peek().is_sym(","):
                    self.advance()
                elif not self.peek().is_sym("]"):
                    self.error("',' 또는 ']' 기대")
            self.advance()
            return items
        if tok.is_sym("-") or tok.is_sym("+"):
            sign = str(self.advance().value)
            nxt = self.peek()
            if nxt.kind in ("int", "float"):
                self.advance()
                value = nxt.value
                return -value if sign == "-" else value
            if nxt.kind == "ident":
                self.advance()
                return ast.EIdent(sign + str(nxt.value))
            self.error("숫자 기대", nxt)
        if tok.kind in ("int", "float"):
            self.advance()
            return tok.value
        if tok.kind == "ident":
            name = str(self.advance().value)
            while self.peek().is_sym(".") and self.peek(1).kind == "ident":
                self.advance()
                name += "." + str(self.advance().value)
            if name == "true":
                return True
            if name == "false":
                return False
            return ast.EIdent(name)
        self.error(f"옵션 값 기대 — {tok.value!r} 발견", tok)

    def parse_aggregate(self) -> ast.Aggregate:
        start = self.expect_sym("{")
        depth = 1
        end_tok = start
        while depth > 0:
            tok = self.advance()
            if tok.kind == "eof":
                self.error("'{' 가 닫히지 않음", start)
            if tok.is_sym("{"):
                depth += 1
            elif tok.is_sym("}"):
                depth -= 1
                end_tok = tok
        return ast.Aggregate(self.source[start.start:end_tok.end])

    def parse_field_options(self) -> list[ast.Option]:
        self.expect_sym("[")
        options: list[ast.Option] = []
        while not self.peek().is_sym("]"):
            if self.peek().kind == "eof":
                self.error("']' 기대")
            options.append(self.parse_option_assignment())
            if self.peek().is_sym(","):
                self.advance()
            elif not self.peek().is_sym("]"):
                self.error("',' 또는 ']' 기대")
        self.advance()
        return options

    # ------------------------------------------------------------------ 숫자
    def parse_signed_int(self) -> int:
        sign = 1
        if self.peek().is_sym("-"):
            self.advance()
            sign = -1
        elif self.peek().is_sym("+"):
            self.advance()
        tok = self.peek()
        if tok.kind != "int":
            self.error(f"정수 기대 — {tok.value!r} 발견", tok)
        self.advance()
        return sign * int(tok.value)

    # ------------------------------------------------------------------ 메시지
    def parse_message(self) -> ast.MessageNode:
        tok = self.expect_ident("message")
        name = str(self.expect_ident().value)
        self.expect_sym("{")
        node = ast.MessageNode(name=name, line=tok.line, comment=self._comment_at(tok.line))
        self._parse_message_body(node)
        node.end_line = self.expect_sym("}").line
        return node

    def _looks_like_label(self) -> bool:
        nxt = self.peek(1)
        return nxt.kind == "ident" or nxt.is_sym(".")

    def _parse_message_body(self, node: ast.MessageNode) -> None:
        while not self.peek().is_sym("}"):
            tok = self.peek()
            if tok.kind == "eof":
                self.error(f"메시지 {node.name} 의 '}}' 가 닫히지 않음", tok)
            if tok.is_sym(";"):
                self.advance()
                continue
            if tok.is_sym("."):
                node.fields.append(self.parse_field())
                continue
            if tok.kind != "ident":
                self.error(f"메시지 안에서 예상 못 한 토큰 {tok.value!r}", tok)
            kw = str(tok.value)
            if kw == "local":
                self.advance()
                continue
            if kw == "message":
                node.messages.append(self.parse_message())
            elif kw == "enum":
                node.enums.append(self.parse_enum())
            elif kw == "oneof":
                node.oneofs.append(self.parse_oneof())
            elif kw == "reserved":
                node.reserved.append(self.parse_reserved())
            elif kw == "extensions":
                node.extensions.append(self.parse_reserved(keyword="extensions"))
            elif kw == "extend":
                node.extends.append(self.parse_extend())
            elif kw == "option":
                node.options.append(self.parse_option_stmt())
            elif kw == "map" and self.peek(1).is_sym("<"):
                node.fields.append(self.parse_map_field())
            elif kw in ("repeated", "optional", "required") and self._looks_like_label():
                self.advance()
                if self.peek().is_ident("group"):
                    node.groups.append(self.parse_group(kw))
                    continue
                node.fields.append(self.parse_field(label=kw))
            elif kw == "group":
                node.groups.append(self.parse_group(None))
            else:
                node.fields.append(self.parse_field())

    def parse_field(self, label: str | None = None, in_oneof: str | None = None) -> ast.FieldNode:
        start = self.peek()
        if self.peek().is_ident("map") and self.peek(1).is_sym("<"):
            return self.parse_map_field(in_oneof=in_oneof)
        type_str = self.parse_type_ref()
        name_tok = self.expect_ident()
        self.expect_sym("=")
        number = self.parse_signed_int()
        options = self.parse_field_options() if self.peek().is_sym("[") else []
        end = self.expect_sym(";")
        return ast.FieldNode(name=str(name_tok.value), number=number, type_str=type_str,
                             label=label, options=options, line=start.line, end_line=end.line,
                             col=start.col, comment=self._comment_at(start.line),
                             in_oneof=in_oneof)

    def parse_map_field(self, in_oneof: str | None = None) -> ast.FieldNode:
        start = self.expect_ident("map")
        self.expect_sym("<")
        key = self.parse_type_ref()
        self.expect_sym(",")
        value = self.parse_type_ref()
        self.expect_sym(">")
        name_tok = self.expect_ident()
        self.expect_sym("=")
        number = self.parse_signed_int()
        options = self.parse_field_options() if self.peek().is_sym("[") else []
        end = self.expect_sym(";")
        return ast.FieldNode(name=str(name_tok.value), number=number,
                             type_str=f"map<{key}, {value}>", label=None, options=options,
                             line=start.line, end_line=end.line, col=start.col,
                             comment=self._comment_at(start.line), is_map=True,
                             map_key=key, map_value=value, in_oneof=in_oneof)

    def parse_group(self, label: str | None) -> ast.FieldNode:
        start = self.expect_ident("group")
        name_tok = self.expect_ident()
        self.expect_sym("=")
        number = self.parse_signed_int()
        self.expect_sym("{")
        depth = 1
        end_tok = start
        while depth > 0:
            tok = self.advance()
            if tok.kind == "eof":
                self.error("group 의 '}' 가 닫히지 않음", start)
            if tok.is_sym("{"):
                depth += 1
            elif tok.is_sym("}"):
                depth -= 1
                end_tok = tok
        return ast.FieldNode(name=str(name_tok.value), number=number, type_str="group",
                             label=label, line=start.line, end_line=end_tok.line, col=start.col,
                             comment=self._comment_at(start.line), group=True)

    def parse_oneof(self) -> ast.OneofNode:
        tok = self.expect_ident("oneof")
        name = str(self.expect_ident().value)
        self.expect_sym("{")
        node = ast.OneofNode(name=name, line=tok.line, comment=self._comment_at(tok.line))
        while not self.peek().is_sym("}"):
            cur = self.peek()
            if cur.kind == "eof":
                self.error(f"oneof {name} 의 '}}' 가 닫히지 않음", cur)
            if cur.is_sym(";"):
                self.advance()
                continue
            if cur.is_ident("option"):
                node.options.append(self.parse_option_stmt())
                continue
            if cur.is_ident("map") and self.peek(1).is_sym("<"):
                node.fields.append(self.parse_map_field(in_oneof=name))
                continue
            if cur.is_sym("."):
                node.fields.append(self.parse_field(in_oneof=name))
                continue
            label = None
            if cur.kind == "ident" and cur.value in ("repeated", "optional", "required") and self._looks_like_label():
                label = str(self.advance().value)
            node.fields.append(self.parse_field(label=label, in_oneof=name))
        node.end_line = self.expect_sym("}").line
        return node

    def parse_reserved(self, keyword: str = "reserved") -> ast.ReservedNode:
        tok = self.expect_ident(keyword)
        node = ast.ReservedNode(line=tok.line)
        if self.peek().kind == "string" or (self.peek().kind == "ident" and self.peek().value not in ("to", "max")):
            while True:
                st = self.peek()
                if st.kind not in ("string", "ident"):
                    self.error("reserved 이름은 문자열이나 식별자여야 합니다", st)
                node.names.append(str(self.advance().value))
                if self.peek().is_sym(","):
                    self.advance()
                    continue
                break
        else:
            while True:
                start = self.parse_signed_int()
                end = start
                if self.peek().is_ident("to"):
                    self.advance()
                    if self.peek().is_ident("max"):
                        self.advance()
                        end = None
                    else:
                        end = self.parse_signed_int()
                node.ranges.append((start, end))
                if self.peek().is_sym(","):
                    self.advance()
                    continue
                break
            if keyword == "extensions" and self.peek().is_sym("["):
                # extensions 4 to max [verification = UNVERIFIED];
                self.parse_field_options()
        node.end_line = self.expect_sym(";").line
        return node

    def parse_extend(self) -> ast.ExtendNode:
        tok = self.expect_ident("extend")
        target = self.parse_type_ref()
        self.expect_sym("{")
        node = ast.ExtendNode(target=target, line=tok.line, comment=self._comment_at(tok.line))
        while not self.peek().is_sym("}"):
            cur = self.peek()
            if cur.kind == "eof":
                self.error("extend 의 '}' 가 닫히지 않음", cur)
            if cur.is_sym(";"):
                self.advance()
                continue
            if cur.is_ident("option"):
                self.parse_option_stmt()
                continue
            if cur.is_sym("."):
                node.fields.append(self.parse_field())
                continue
            if cur.kind == "ident" and cur.value in ("repeated", "optional", "required") and self._looks_like_label():
                label = str(self.advance().value)
                if self.peek().is_ident("group"):
                    node.fields.append(self.parse_group(label))
                    continue
                node.fields.append(self.parse_field(label=label))
            else:
                node.fields.append(self.parse_field())
        node.end_line = self.expect_sym("}").line
        return node

    # ------------------------------------------------------------------ enum
    def parse_enum(self) -> ast.EnumNode:
        tok = self.expect_ident("enum")
        name = str(self.expect_ident().value)
        self.expect_sym("{")
        node = ast.EnumNode(name=name, line=tok.line, comment=self._comment_at(tok.line))
        while not self.peek().is_sym("}"):
            cur = self.peek()
            if cur.kind == "eof":
                self.error(f"enum {name} 의 '}}' 가 닫히지 않음", cur)
            if cur.is_sym(";"):
                self.advance()
                continue
            if cur.is_ident("option"):
                node.options.append(self.parse_option_stmt())
                continue
            if cur.is_ident("reserved"):
                node.reserved.append(self.parse_reserved())
                continue
            if cur.kind != "ident":
                self.error(f"enum 안에서 예상 못 한 토큰 {cur.value!r}", cur)
            value_tok = self.advance()
            self.expect_sym("=")
            number = self.parse_signed_int()
            options = self.parse_field_options() if self.peek().is_sym("[") else []
            end = self.expect_sym(";")
            node.values.append(ast.EnumValueNode(name=str(value_tok.value), number=number,
                                                 options=options, line=value_tok.line,
                                                 end_line=end.line,
                                                 comment=self._comment_at(value_tok.line)))
        node.end_line = self.expect_sym("}").line
        return node

    # ------------------------------------------------------------------ 서비스
    def parse_service(self) -> ast.ServiceNode:
        tok = self.expect_ident("service")
        name = str(self.expect_ident().value)
        self.expect_sym("{")
        node = ast.ServiceNode(name=name, line=tok.line, comment=self._comment_at(tok.line))
        while not self.peek().is_sym("}"):
            cur = self.peek()
            if cur.kind == "eof":
                self.error(f"서비스 {name} 의 '}}' 가 닫히지 않음", cur)
            if cur.is_sym(";"):
                self.advance()
                continue
            if cur.is_ident("option"):
                node.options.append(self.parse_option_stmt())
                continue
            if cur.is_ident("rpc"):
                node.methods.append(self.parse_rpc())
                continue
            self.error(f"서비스 안에서 예상 못 한 토큰 {cur.value!r}", cur)
        node.end_line = self.expect_sym("}").line
        return node

    def parse_rpc(self) -> ast.MethodNode:
        tok = self.expect_ident("rpc")
        name = str(self.expect_ident().value)
        self.expect_sym("(")
        client = False
        if self.peek().is_ident("stream"):
            self.advance()
            client = True
        input_type = self.parse_type_ref()
        self.expect_sym(")")
        self.expect_ident("returns")
        self.expect_sym("(")
        server = False
        if self.peek().is_ident("stream"):
            self.advance()
            server = True
        output_type = self.parse_type_ref()
        self.expect_sym(")")
        options: list[ast.Option] = []
        if self.peek().is_sym(";"):
            end_line = self.advance().line
        elif self.peek().is_sym("{"):
            self.advance()
            while not self.peek().is_sym("}"):
                cur = self.peek()
                if cur.kind == "eof":
                    self.error("rpc 옵션 블록의 '}' 가 닫히지 않음", cur)
                if cur.is_sym(";"):
                    self.advance()
                    continue
                if cur.is_ident("option"):
                    options.append(self.parse_option_stmt())
                    continue
                self.error(f"rpc 안에서 option 만 기대 — {cur.value!r} 발견", cur)
            end_line = self.expect_sym("}").line
        else:
            self.error("';' 또는 '{' 기대")
        return ast.MethodNode(name=name, input_type=input_type, output_type=output_type,
                              client_streaming=client, server_streaming=server, options=options,
                              line=tok.line, end_line=end_line,
                              comment=self._comment_at(tok.line))


def parse(source: str, path: str = "") -> ast.FileNode:
    return Parser(source, path).parse_file()
