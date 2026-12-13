"""SQL 토큰·구문 해석 — 분석에 필요한 만큼만 제대로 읽는다.

전부를 읽지는 않는다. SELECT·INSERT·UPDATE·DELETE 의 **뼈대**(테이블·조건·정렬·묶기)를
AST 로 만들고, 모르는 문법은 조용히 넘기지 않고 `ParseError` 로 말한다. 분석하지 못한
쿼리를 '문제 없음'으로 세지 않기 위해서다.

    >>> parse("SELECT id FROM t WHERE name GLOB 'a*' ORDER BY id DESC LIMIT 5").kind
    'select'
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable


class ParseError(ValueError):
    """해석하지 못한 지점을 위치와 함께 알린다."""

    def __init__(self, message: str, sql: str = "", pos: int = 0):
        self.message = message
        self.sql = sql
        self.pos = pos
        around = sql[max(0, pos - 24): pos + 24].replace("\n", " ")
        super().__init__(f"{message} (위치 {pos}: …{around}…)")

    def as_dict(self) -> dict[str, Any]:
        return {"message": self.message, "pos": self.pos}


# --------------------------------------------------------------------------- 토큰

@dataclass
class Token:
    kind: str          # keyword | ident | string | number | blob | param | op | punct | eof
    text: str          # 원문 그대로
    upper: str         # 대문자(키워드 비교용)
    pos: int
    end: int

    def __repr__(self) -> str:  # pragma: no cover - 디버그용
        return f"Token({self.kind},{self.text!r})"


KEYWORDS = {
    "SELECT", "FROM", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "LIMIT", "OFFSET",
    "JOIN", "LEFT", "RIGHT", "FULL", "INNER", "OUTER", "CROSS", "NATURAL", "ON", "USING",
    "AS", "AND", "OR", "NOT", "NULL", "IS", "IN", "BETWEEN", "LIKE", "GLOB", "MATCH",
    "REGEXP", "ESCAPE", "CASE", "WHEN", "THEN", "ELSE", "END", "CAST", "COLLATE",
    "DISTINCT", "ALL", "UNION", "INTERSECT", "EXCEPT", "WITH", "RECURSIVE", "AS",
    "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE", "CREATE", "DROP", "ALTER",
    "INDEX", "TABLE", "VIEW", "PRAGMA", "ATTACH", "DETACH", "VACUUM", "ANALYZE",
    "BEGIN", "COMMIT", "ROLLBACK", "REPLACE", "EXISTS", "TRUE", "FALSE", "ASC", "DESC",
    "NULLS", "FIRST", "LAST", "INDEXED", "MATERIALIZED", "RETURNING", "WITHOUT", "ROWID",
    "OVER", "PARTITION", "WINDOW", "FILTER", "DO", "NOTHING", "CONFLICT", "DEFAULT",
    "REFERENCES", "PRIMARY", "KEY", "UNIQUE", "CHECK", "CONSTRAINT", "FOREIGN",
    "TRIGGER", "TEMP", "TEMPORARY", "IF", "EXPLAIN", "QUERY", "PLAN", "STRICT",
}

_OPERATORS = ("->>", "->", "||", "<<", ">>", "<=", ">=", "==", "!=", "<>",
              "=", "<", ">", "+", "-", "*", "/", "%", "&", "|", "~", ",", "(", ")",
              ".", ";", ":")


def tokenize(sql: str) -> list[Token]:
    tokens: list[Token] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch in " \t\r\n\f":
            i += 1
            continue
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        start = i
        if ch == "'":
            i += 1
            buf = []
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    break
                buf.append(sql[i])
                i += 1
            else:
                raise ParseError("닫히지 않은 문자열", sql, start)
            tokens.append(Token("string", sql[start:i], "".join(buf), start, i))
            continue
        if ch in '"`[':
            close = '"' if ch == '"' else ("`" if ch == "`" else "]")
            i += 1
            buf = []
            while i < n and sql[i] != close:
                buf.append(sql[i])
                i += 1
            if i >= n:
                raise ParseError("닫히지 않은 인용 식별자", sql, start)
            i += 1
            tokens.append(Token("ident", sql[start:i], "".join(buf), start, i))
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            if sql.startswith(("0x", "0X"), i):
                i += 2
                while i < n and (sql[i].isdigit() or sql[i].lower() in "abcdef"):
                    i += 1
                tokens.append(Token("number", sql[start:i], sql[start:i], start, i))
                continue
            seen_dot = False
            while i < n and (sql[i].isdigit() or (sql[i] == "." and not seen_dot)
                             or sql[i] in "eE" or (sql[i] in "+-" and sql[i - 1] in "eE")):
                seen_dot = seen_dot or sql[i] == "."
                i += 1
            tokens.append(Token("number", sql[start:i], sql[start:i], start, i))
            continue
        if ch.isalpha() or ch == "_" or ch == "$":
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] in "_$"):
                i += 1
            text = sql[start:i]
            up = text.upper()
            if sql.startswith("'", i) and up in ("X", "B"):
                j = sql.find("'", i + 1)
                if j > 0:
                    i = j + 1
                    tokens.append(Token("blob", sql[start:i], sql[start:i], start, i))
                    continue
            kind = "keyword" if up in KEYWORDS else "ident"
            tokens.append(Token(kind, text, up, start, i))
            continue
        if ch in "?:@$":
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            tokens.append(Token("param", sql[start:i], sql[start:i], start, i))
            continue
        for op in _OPERATORS:
            if sql.startswith(op, i):
                kind = "punct" if op in ",().;" else "op"
                tokens.append(Token(kind, op, op, start, start + len(op)))
                i += len(op)
                break
        else:
            raise ParseError(f"알 수 없는 문자 {ch!r}", sql, start)
    tokens.append(Token("eof", "", "", n, n))
    return tokens


# --------------------------------------------------------------------------- AST

@dataclass
class Expr:
    pos: int = 0


@dataclass
class Literal(Expr):
    kind: str = "null"   # null | int | real | text | blob
    value: Any = None
    raw: str = ""


@dataclass
class Param(Expr):
    name: str = "?"


@dataclass
class Column(Expr):
    table: str | None = None
    name: str = ""


@dataclass
class Star(Expr):
    table: str | None = None


@dataclass
class Func(Expr):
    name: str = ""
    args: list[Expr] = field(default_factory=list)
    distinct: bool = False
    over: bool = False


@dataclass
class Binary(Expr):
    op: str = ""
    left: Expr = field(default_factory=Expr)
    right: Expr = field(default_factory=Expr)


@dataclass
class Unary(Expr):
    op: str = ""
    expr: Expr = field(default_factory=Expr)


@dataclass
class Collate(Expr):
    expr: Expr = field(default_factory=Expr)
    collation: str = "BINARY"


@dataclass
class Cast(Expr):
    expr: Expr = field(default_factory=Expr)
    type: str = ""


@dataclass
class Between(Expr):
    expr: Expr = field(default_factory=Expr)
    low: Expr = field(default_factory=Expr)
    high: Expr = field(default_factory=Expr)
    negated: bool = False


@dataclass
class InList(Expr):
    expr: Expr = field(default_factory=Expr)
    items: list[Expr] = field(default_factory=list)
    negated: bool = False


@dataclass
class InSelect(Expr):
    expr: Expr = field(default_factory=Expr)
    select: "Select | None" = None
    negated: bool = False


@dataclass
class IsNull(Expr):
    expr: Expr = field(default_factory=Expr)
    negated: bool = False


@dataclass
class Like(Expr):
    op: str = "LIKE"            # LIKE | GLOB | MATCH | REGEXP
    expr: Expr = field(default_factory=Expr)
    pattern: Expr = field(default_factory=Expr)
    escape: Expr | None = None
    negated: bool = False


@dataclass
class Case(Expr):
    base: Expr | None = None
    whens: list[tuple[Expr, Expr]] = field(default_factory=list)
    otherwise: Expr | None = None


@dataclass
class SubqueryExpr(Expr):
    select: "Select | None" = None


@dataclass
class ExistsExpr(Expr):
    select: "Select | None" = None
    negated: bool = False


@dataclass
class Join:
    join_type: str = "inner"      # inner | left | right | full | cross
    table: str | None = None
    subquery: "Select | None" = None
    alias: str | None = None
    on: Expr | None = None
    using: list[str] = field(default_factory=list)
    natural: bool = False
    pos: int = 0


@dataclass
class FromItem:
    table: str | None = None
    subquery: "Select | None" = None
    alias: str | None = None
    joins: list[Join] = field(default_factory=list)
    indexed_by: str | None = None
    not_indexed: bool = False
    pos: int = 0


@dataclass
class OrderTerm:
    expr: Expr = field(default_factory=Expr)
    desc: bool = False
    nulls: str | None = None


@dataclass
class Select:
    distinct: bool = False
    columns: list[tuple[Expr, str | None]] = field(default_factory=list)
    from_items: list[FromItem] = field(default_factory=list)
    where: Expr | None = None
    group_by: list[Expr] = field(default_factory=list)
    having: Expr | None = None
    order_by: list[OrderTerm] = field(default_factory=list)
    limit: Expr | None = None
    offset: Expr | None = None
    compounds: list[tuple[str, "Select"]] = field(default_factory=list)
    ctes: dict[str, "Select"] = field(default_factory=dict)
    values: list[list[Expr]] = field(default_factory=list)


@dataclass
class Statement:
    kind: str = "other"          # select | insert | update | delete | other
    raw: str = ""
    select: Select | None = None
    tables: list[str] = field(default_factory=list)
    assignments: list[tuple[str, Expr]] = field(default_factory=list)
    verb: str = ""

    def __repr__(self) -> str:  # pragma: no cover
        return f"Statement({self.kind},{self.verb})"


COMPARISONS = {"=", "==", "!=", "<>", "<", "<=", ">", ">="}

_PRECEDENCE = {
    "OR": 1, "AND": 2,
    "=": 4, "==": 4, "!=": 4, "<>": 4, "<": 4, "<=": 4, ">": 4, ">=": 4,
    "IS": 4, "IN": 4, "LIKE": 4, "GLOB": 4, "MATCH": 4, "REGEXP": 4, "BETWEEN": 4,
    "&": 5, "|": 5, "<<": 5, ">>": 5,
    "+": 6, "-": 6,
    "*": 7, "/": 7, "%": 7,
    "||": 8,
}


class Parser:
    def __init__(self, sql: str):
        self.sql = sql
        self.tokens = tokenize(sql)
        self.i = 0

    # -- 토큰 도우미 --------------------------------------------------------
    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def peek(self, offset: int = 1) -> Token:
        return self.tokens[min(self.i + offset, len(self.tokens) - 1)]

    def at(self, *words: str) -> bool:
        return self.tok.kind in ("keyword", "ident") and self.tok.upper in {w.upper() for w in words}

    def at_op(self, *ops: str) -> bool:
        return (self.tok.kind == "op" or self.tok.kind == "punct") and self.tok.text in ops

    def take(self) -> Token:
        token = self.tok
        self.i += 1
        return token

    def expect(self, word: str) -> Token:
        if not self.at(word):
            raise ParseError(f"{word} 가 와야 합니다", self.sql, self.tok.pos)
        return self.take()

    def expect_op(self, op: str) -> Token:
        if not self.at_op(op):
            raise ParseError(f"{op!r} 가 와야 합니다", self.sql, self.tok.pos)
        return self.take()

    def accept(self, *words: str) -> bool:
        if self.at(*words):
            self.take()
            return True
        return False

    def identifier(self) -> tuple[str, int]:
        token = self.tok
        if token.kind == "ident":
            self.take()
            return token.upper if token.text.startswith(('"', "`", "[")) else token.text, token.pos
        if token.kind == "keyword" and token.upper not in ("SELECT", "FROM", "WHERE", "VALUES"):
            # 예약어를 이름으로 쓴 경우(`order` 테이블 등)
            self.take()
            return token.text, token.pos
        if token.kind == "string":
            self.take()
            return token.upper, token.pos
        raise ParseError("식별자가 와야 합니다", self.sql, token.pos)

    # -- 문장 ---------------------------------------------------------------
    def parse_script(self) -> list[Statement]:
        statements = []
        while self.tok.kind != "eof":
            if self.at_op(";"):
                self.take()
                continue
            statements.append(self.parse_statement())
            if self.at_op(";"):
                self.take()
        return statements

    def parse_statement(self) -> Statement:
        start = self.tok.pos
        ctes: dict[str, Select] = {}
        while self.at("WITH"):
            self.take()
            self.accept("RECURSIVE")
            while True:
                name, _ = self.identifier()
                if self.at_op("("):
                    depth = 0
                    while True:
                        if self.at_op("("):
                            depth += 1
                        elif self.at_op(")"):
                            depth -= 1
                        self.take()
                        if depth == 0:
                            break
                self.expect("AS")
                materialized = None
                if self.at("MATERIALIZED") or self.at("NOT"):
                    materialized = self.tok.upper
                    self.take()
                    if materialized == "NOT":
                        self.expect("MATERIALIZED")
                self.expect_op("(")
                ctes[name] = self.parse_select()
                self.expect_op(")")
                if self.at_op(","):
                    self.take()
                    continue
                break

        if self.at("SELECT") or self.at("VALUES"):
            select = self.parse_select()
            select.ctes = ctes
            raw = self.sql[start:].strip().rstrip(";")
            return Statement(kind="select", raw=raw, select=select, verb="SELECT")
        if self.at("INSERT") or self.at("REPLACE"):
            return self.parse_insert(start)
        if self.at("UPDATE"):
            return self.parse_update(start)
        if self.at("DELETE"):
            return self.parse_delete(start)
        # EXPLAIN [QUERY PLAN] SELECT ...
        if self.at("EXPLAIN"):
            self.take()
            if self.at("QUERY"):
                self.take()
            self.expect("PLAN")
            inner = self.parse_statement()
            inner.verb = "EXPLAIN " + inner.verb
            return inner
        word = self.tok.upper or self.tok.text
        # 분석하지 않는 문장 — 이름만 남긴다
        depth = 0
        while self.tok.kind != "eof" and not (self.at_op(";") and depth == 0):
            if self.at_op("("):
                depth += 1
            elif self.at_op(")"):
                depth -= 1
            self.take()
        return Statement(kind="other", raw=self.sql[start:].strip().rstrip(";"), verb=word)

    def parse_insert(self, start: int) -> Statement:
        verb = self.take().upper
        if self.at("OR"):
            self.take()
            self.take()
        self.accept("INTO")
        table, _ = self.identifier()
        columns: list[str] = []
        if self.at_op("("):
            self.take()
            while not self.at_op(")"):
                name, _ = self.identifier()
                columns.append(name)
                if self.at_op(","):
                    self.take()
            self.expect_op(")")
        statement = Statement(kind="insert", raw=self.sql[start:].strip().rstrip(";"),
                              tables=[table], verb=verb)
        if self.at("VALUES"):
            self.take()
            select = Select()
            while self.at_op("("):
                self.take()
                row = []
                while not self.at_op(")"):
                    row.append(self.parse_expr())
                    if self.at_op(","):
                        self.take()
                self.expect_op(")")
                select.values.append(row)
                if self.at_op(","):
                    self.take()
                    continue
                break
            statement.select = select
        elif self.at("SELECT"):
            statement.select = self.parse_select()
        elif self.at("WITH"):
            inner = self.parse_statement()
            statement.select = inner.select
        # RETURNING / ON CONFLICT 는 분석하지 않는다
        while self.tok.kind != "eof" and not self.at_op(";"):
            self.take()
        return statement

    def parse_update(self, start: int) -> Statement:
        self.take()
        if self.at("OR"):
            self.take()
            self.take()
        table, _ = self.identifier()
        alias = None
        if self.at("AS"):
            self.take()
            alias, _ = self.identifier()
        elif self.tok.kind == "ident" and not self.at("SET"):
            alias, _ = self.identifier()
        self.expect("SET")
        assignments: list[tuple[str, Expr]] = []
        while True:
            name, _ = self.identifier()
            if self.at_op("."):
                self.take()
                name, _ = self.identifier()
            self.expect_op("=")
            assignments.append((name, self.parse_expr()))
            if self.at_op(","):
                self.take()
                continue
            break
        where = None
        if self.accept("WHERE"):
            where = self.parse_expr()
        select = Select(where=where)
        if self.at("ORDER"):
            self.take()
            self.expect("BY")
            select.order_by = self.parse_order_terms()
        if self.accept("LIMIT"):
            select.limit = self.parse_expr()
        statement = Statement(kind="update", raw=self.sql[start:].strip().rstrip(";"),
                              select=select, tables=[alias or table], verb="UPDATE")
        statement.assignments = assignments
        while self.tok.kind != "eof" and not self.at_op(";"):
            self.take()
        return statement

    def parse_delete(self, start: int) -> Statement:
        self.take()
        self.expect("FROM")
        table, _ = self.identifier()
        alias = None
        if self.at("AS"):
            self.take()
            alias, _ = self.identifier()
        elif self.tok.kind == "ident" and not self.at("WHERE"):
            alias, _ = self.identifier()
        where = None
        if self.accept("WHERE"):
            where = self.parse_expr()
        select = Select(where=where)
        if self.accept("ORDER"):
            self.expect("BY")
            select.order_by = self.parse_order_terms()
        if self.accept("LIMIT"):
            select.limit = self.parse_expr()
        statement = Statement(kind="delete", raw=self.sql[start:].strip().rstrip(";"),
                              select=select, tables=[alias or table], verb="DELETE")
        while self.tok.kind != "eof" and not self.at_op(";"):
            self.take()
        return statement

    # -- SELECT -------------------------------------------------------------
    def parse_select(self) -> Select:
        select = Select()
        self.expect("SELECT")
        if self.accept("DISTINCT"):
            select.distinct = True
        else:
            self.accept("ALL")
        select.columns = self.parse_result_columns()
        if self.accept("FROM"):
            select.from_items = self.parse_from()
        if self.accept("WHERE"):
            select.where = self.parse_expr()
        if self.at("GROUP"):
            self.take()
            self.expect("BY")
            while True:
                select.group_by.append(self.parse_expr())
                if self.at_op(","):
                    self.take()
                    continue
                break
        if self.accept("HAVING"):
            select.having = self.parse_expr()
        if self.accept("WINDOW"):
            while self.tok.kind != "eof" and not self.at("UNION") and not self.at("ORDER") \
                    and not self.at("LIMIT") and not self.at_op(";"):
                self.take()
        if self.at("UNION") or self.at("INTERSECT") or self.at("EXCEPT"):
            while self.at("UNION") or self.at("INTERSECT") or self.at("EXCEPT"):
                op = self.take().upper
                if op == "UNION" and self.accept("ALL"):
                    op = "UNION ALL"
                right = self.parse_select_body()
                select.compounds.append((op, right))
        if self.at("ORDER"):
            self.take()
            self.expect("BY")
            select.order_by = self.parse_order_terms()
        if self.accept("LIMIT"):
            select.limit = self.parse_expr()
            if self.accept("OFFSET"):
                select.offset = self.parse_expr()
            elif self.at_op(","):
                # LIMIT offset, count
                self.take()
                select.offset = select.limit
                select.limit = self.parse_expr()
        return select

    def parse_select_body(self) -> Select:
        """UNION 뒤쪽 — ORDER/LIMIT 없는 SELECT."""
        bound = self.at("SELECT") or self.at("VALUES")
        if not bound:
            raise ParseError("SELECT 가 와야 합니다", self.sql, self.tok.pos)
        saved = len(self.tokens)
        select = self.parse_select()
        del saved
        return select

    def parse_result_columns(self) -> list[tuple[Expr, str | None]]:
        columns: list[tuple[Expr, str | None]] = []
        while True:
            if self.at_op("*"):
                star = Star(pos=self.tok.pos)
                self.take()
                columns.append((star, None))
            elif self.tok.kind in ("ident", "keyword") and self.peek().text == "." and self.peek(2).text == "*":
                table = self.take().text
                self.take()
                self.take()
                columns.append((Star(table=table, pos=self.tok.pos), None))
            else:
                expr = self.parse_expr()
                alias = None
                if self.at("AS"):
                    self.take()
                    alias, _ = self.identifier()
                elif self.tok.kind == "ident":
                    alias, _ = self.identifier()
                elif self.tok.kind == "string":
                    alias = self.take().upper
                columns.append((expr, alias))
            if self.at_op(","):
                self.take()
                continue
            break
        return columns

    def parse_from(self) -> list[FromItem]:
        items = [self.parse_from_item()]
        while self.at_op(","):
            self.take()
            items.append(self.parse_from_item())
        return items

    def parse_from_item(self) -> FromItem:
        if self.at_op("("):
            self.take()
            if self.at("SELECT") or self.at("WITH"):
                sub = self.parse_select()
                self.expect_op(")")
                alias = self._alias()
                item = FromItem(subquery=sub, alias=alias, pos=self.tok.pos)
            else:
                # (t1 JOIN t2 ...) 묶음 — 첫 테이블만 취한다
                inner = self.parse_from_item()
                while self.at_op(")"):
                    self.take()
                inner.alias = inner.alias or self._alias()
                item = inner
        else:
            table, pos = self.identifier()
            alias = self._alias()
            item = FromItem(table=table, alias=alias, pos=pos)
        if self.at("INDEXED"):
            self.take()
            self.expect("BY")
            name, _ = self.identifier()
            item.indexed_by = name
        elif self.at("NOT") and self.peek().upper == "INDEXED":
            self.take()
            self.take()
            item.not_indexed = True
        while True:
            natural = self.accept("NATURAL")
            join_type = "inner"
            if self.at("LEFT") or self.at("RIGHT") or self.at("FULL"):
                join_type = self.take().upper.lower()
                self.accept("OUTER")
            elif self.at("INNER"):
                self.take()
            elif self.at("CROSS"):
                self.take()
                join_type = "cross"
            if not self.at("JOIN"):
                break
            self.take()
            join = Join(join_type=join_type, natural=natural, pos=self.tok.pos)
            if self.at_op("("):
                self.take()
                if self.at("SELECT"):
                    join.subquery = self.parse_select()
                    self.expect_op(")")
                    join.alias = self._alias()
                else:
                    inner = self.parse_from_item()
                    while self.at_op(")"):
                        self.take()
                    join.table, join.alias = inner.table, inner.alias
            else:
                join.table, _ = self.identifier()
                join.alias = self._alias()
            if self.accept("ON"):
                join.on = self.parse_expr()
            elif self.accept("USING"):
                self.expect_op("(")
                while not self.at_op(")"):
                    name, _ = self.identifier()
                    join.using.append(name)
                    if self.at_op(","):
                        self.take()
                self.expect_op(")")
            item.joins.append(join)
        return item

    def _alias(self) -> str | None:
        if self.at("AS"):
            self.take()
            name, _ = self.identifier()
            return name
        if self.tok.kind == "ident":
            reserved = {"ON", "USING", "JOIN", "WHERE", "GROUP", "ORDER", "LIMIT", "INDEXED",
                        "NATURAL", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "OUTER", "UNION",
                        "EXCEPT", "INTERSECT", "HAVING", "AS", "NOT"}
            if self.tok.upper not in reserved:
                return self.take().text
        return None

    def parse_order_terms(self) -> list[OrderTerm]:
        terms = []
        while True:
            expr = self.parse_expr()
            desc = False
            if self.accept("DESC"):
                desc = True
            else:
                self.accept("ASC")
            nulls = None
            if self.accept("NULLS"):
                nulls = self.take().upper
            terms.append(OrderTerm(expr=expr, desc=desc, nulls=nulls))
            if self.at_op(","):
                self.take()
                continue
            break
        return terms

    # -- 식 -----------------------------------------------------------------
    def parse_expr(self, min_prec: int = 0) -> Expr:
        left = self.parse_unary()
        while True:
            token = self.tok
            op = None
            if token.kind == "keyword" and token.upper in ("OR", "AND"):
                op = token.upper
            elif token.kind == "op" and token.text in _PRECEDENCE:
                op = token.text
            elif token.kind == "keyword" and token.upper in ("IS", "IN", "LIKE", "GLOB",
                                                             "MATCH", "REGEXP", "BETWEEN"):
                op = token.upper
            elif token.kind == "keyword" and token.upper == "NOT" and self.peek().upper in (
                    "IN", "LIKE", "GLOB", "MATCH", "REGEXP", "BETWEEN"):
                self.take()                     # NOT 은 연산자 앞에 붙는다
                left = self.parse_special(self.tok.upper, left, negated=True)
                continue
            if op is None:
                break
            prec = _PRECEDENCE.get(op)
            if op == "BETWEEN":
                prec = 4
            if prec is None or prec <= min_prec - 1 or prec < min_prec:
                break
            if op in ("IS", "IN", "LIKE", "GLOB", "MATCH", "REGEXP", "BETWEEN"):
                left = self.parse_special(op, left)
                continue
            self.take()
            right = self.parse_expr(prec + 1)
            left = Binary(op=op, left=left, right=right, pos=left.pos)
        return left

    def parse_special(self, op: str, left: Expr, negated: bool = False) -> Expr:
        self.take()                          # IS / IN / LIKE / GLOB / BETWEEN
        if op == "IS":
            negated = self.accept("NOT")
            if self.accept("NULL"):
                return IsNull(expr=left, negated=negated, pos=left.pos)
            right = self.parse_expr(5)
            return Binary(op="IS NOT" if negated else "IS", left=left, right=right, pos=left.pos)
        if op == "IN":
            self.expect_op("(")
            if self.at("SELECT") or self.at("WITH"):
                sub = self.parse_select()
                self.expect_op(")")
                return InSelect(expr=left, select=sub, negated=negated, pos=left.pos)
            items = []
            while not self.at_op(")"):
                items.append(self.parse_expr())
                if self.at_op(","):
                    self.take()
            self.expect_op(")")
            return InList(expr=left, items=items, negated=negated, pos=left.pos)
        if op == "BETWEEN":
            low = self.parse_expr(5)
            self.expect("AND")
            high = self.parse_expr(5)
            return Between(expr=left, low=low, high=high, negated=negated, pos=left.pos)
        # LIKE / GLOB / MATCH / REGEXP
        pattern = self.parse_expr(5)
        escape = None
        if self.accept("ESCAPE"):
            escape = self.parse_expr(5)
        return Like(op=op, expr=left, pattern=pattern, escape=escape,
                    negated=negated, pos=left.pos)

    def parse_unary(self) -> Expr:
        return self._collate(self._unary())

    def _collate(self, expr: Expr) -> Expr:
        while self.at("COLLATE"):
            self.take()
            name, _ = self.identifier()
            expr = Collate(expr=expr, collation=name.upper(), pos=expr.pos)
        return expr

    def _unary(self) -> Expr:
        token = self.tok
        if token.kind == "keyword" and token.upper == "NOT":
            self.take()
            if self.accept("EXISTS"):
                self.expect_op("(")
                sub = self.parse_select()
                self.expect_op(")")
                return ExistsExpr(select=sub, negated=True, pos=token.pos)
            return Unary(op="NOT", expr=self.parse_expr(3), pos=token.pos)
        if token.kind == "op" and token.text in ("-", "+", "~"):
            self.take()
            return Unary(op=token.text, expr=self._collate(self.parse_primary()), pos=token.pos)
        if token.kind == "keyword" and token.upper == "EXISTS":
            self.take()
            self.expect_op("(")
            sub = self.parse_select()
            self.expect_op(")")
            return ExistsExpr(select=sub, pos=token.pos)
        return self.parse_primary()

    def parse_primary(self) -> Expr:
        token = self.tok
        if token.kind == "number":
            self.take()
            raw = token.text
            if raw.lower().startswith("0x"):
                return Literal(kind="int", value=int(raw, 16), raw=raw, pos=token.pos)
            if any(ch in raw for ch in ".eE"):
                return Literal(kind="real", value=float(raw), raw=raw, pos=token.pos)
            return Literal(kind="int", value=int(raw), raw=raw, pos=token.pos)
        if token.kind == "string":
            self.take()
            value = token.upper
            while self.tok.kind == "string":       # 'a' 'b' 는 이어진다
                value += self.take().upper
            return Literal(kind="text", value=value, raw=token.text, pos=token.pos)
        if token.kind == "blob":
            self.take()
            return Literal(kind="blob", value=token.text, raw=token.text, pos=token.pos)
        if token.kind == "param":
            self.take()
            return Param(name=token.text, pos=token.pos)
        if token.kind == "keyword" and token.upper in ("NULL", "TRUE", "FALSE"):
            self.take()
            if token.upper == "NULL":
                return Literal(kind="null", value=None, raw="NULL", pos=token.pos)
            return Literal(kind="int", value=1 if token.upper == "TRUE" else 0,
                           raw=token.upper, pos=token.pos)
        if token.kind == "keyword" and token.upper == "CAST":
            self.take()
            self.expect_op("(")
            inner = self.parse_expr()
            self.expect("AS")
            parts = []
            while not self.at_op(")"):
                parts.append(self.take().text)
            self.expect_op(")")
            return Cast(expr=inner, type=" ".join(parts).upper(), pos=token.pos)
        if token.kind == "keyword" and token.upper == "CASE":
            return self.parse_case()
        if token.kind == "keyword" and token.upper == "CURRENT" and self.peek().kind == "ident":
            self.take()
            name = self.take()
            return Column(table="CURRENT", name=name.text.upper(), pos=token.pos)
        if self.at_op("("):
            self.take()
            if self.at("SELECT") or self.at("WITH"):
                sub = self.parse_select()
                self.expect_op(")")
                return SubqueryExpr(select=sub, pos=token.pos)
            expr = self.parse_expr()
            self.expect_op(")")
            return expr
        if self.at_op("*"):
            self.take()
            return Star(pos=token.pos)
        if token.kind in ("ident", "keyword"):
            name, pos = self.identifier()
            if self.at_op("("):
                self.take()
                distinct = self.accept("DISTINCT")
                args: list[Expr] = []
                if self.at_op("*"):
                    self.take()
                    args.append(Star(pos=pos))
                else:
                    while not self.at_op(")"):
                        args.append(self.parse_expr())
                        if self.at_op(","):
                            self.take()
                self.expect_op(")")
                # FILTER (WHERE ...) / OVER (...) — 계산에는 안 쓰고 표시만
                if self.accept("FILTER"):
                    depth = 0
                    while True:
                        if self.at_op("("):
                            depth += 1
                        elif self.at_op(")"):
                            depth -= 1
                        self.take()
                        if depth == 0:
                            break
                over = False
                if self.accept("OVER"):
                    over = True
                    if self.at_op("("):
                        depth = 0
                        while True:
                            if self.at_op("("):
                                depth += 1
                            elif self.at_op(")"):
                                depth -= 1
                            self.take()
                            if depth == 0:
                                break
                    else:
                        self.take()
                return Func(name=name, args=args, distinct=distinct, over=over, pos=pos)
            if self.at_op("."):
                self.take()
                if self.at_op("*"):
                    self.take()
                    return Star(table=name, pos=pos)
                second, _ = self.identifier()
                if self.at_op("."):
                    # schema.table.column → 마지막 둘만
                    self.take()
                    third, _ = self.identifier()
                    return Column(table=second, name=third, pos=pos)
                return Column(table=name, name=second, pos=pos)
            return Column(table=None, name=name, pos=pos)
        raise ParseError(f"식을 해석할 수 없습니다 ({token.text or '끝'})", self.sql, token.pos)

    def parse_case(self) -> Expr:
        pos = self.take().pos
        base = None
        if not self.at("WHEN"):
            base = self.parse_expr()
        whens = []
        while self.accept("WHEN"):
            cond = self.parse_expr()
            self.expect("THEN")
            value = self.parse_expr()
            whens.append((cond, value))
        otherwise = None
        if self.accept("ELSE"):
            otherwise = self.parse_expr()
        self.expect("END")
        return Case(base=base, whens=whens, otherwise=otherwise, pos=pos)


def parse(sql: str) -> Statement:
    parser = Parser(sql)
    statement = parser.parse_statement()
    if not statement.raw:
        statement.raw = sql.strip().rstrip(";")
    return statement


def parse_script(sql: str) -> list[Statement]:
    return Parser(sql).parse_script()


# --------------------------------------------------------------------------- 걷기

def walk(expr: Expr | None) -> Iterable[Expr]:
    """식 트리의 모든 마디(자기 포함)."""
    if expr is None:
        return
    yield expr
    if isinstance(expr, Binary):
        yield from walk(expr.left)
        yield from walk(expr.right)
    elif isinstance(expr, Unary):
        yield from walk(expr.expr)
    elif isinstance(expr, Collate):
        yield from walk(expr.expr)
    elif isinstance(expr, Cast):
        yield from walk(expr.expr)
    elif isinstance(expr, Between):
        yield from walk(expr.expr)
        yield from walk(expr.low)
        yield from walk(expr.high)
    elif isinstance(expr, InList):
        yield from walk(expr.expr)
        for item in expr.items:
            yield from walk(item)
    elif isinstance(expr, InSelect):
        yield from walk(expr.expr)
    elif isinstance(expr, IsNull):
        yield from walk(expr.expr)
    elif isinstance(expr, Like):
        yield from walk(expr.expr)
        yield from walk(expr.pattern)
        if expr.escape is not None:
            yield from walk(expr.escape)
    elif isinstance(expr, Func):
        for arg in expr.args:
            yield from walk(arg)
    elif isinstance(expr, Case):
        yield from walk(expr.base)
        for cond, value in expr.whens:
            yield from walk(cond)
            yield from walk(value)
        yield from walk(expr.otherwise)
    elif isinstance(expr, SubqueryExpr):
        yield from walk_select(expr.select)
    elif isinstance(expr, ExistsExpr):
        yield from walk_select(expr.select)


def walk_select(select: Select | None) -> Iterable[Expr]:
    if select is None:
        return
    for expr, _ in select.columns:
        yield from walk(expr)
    for item in select.from_items:
        for join in item.joins:
            yield from walk(join.on)
    yield from walk(select.where)
    for expr in select.group_by:
        yield from walk(expr)
    yield from walk(select.having)
    for term in select.order_by:
        yield from walk(term.expr)
    for _, other in select.compounds:
        yield from walk_select(other)
    for sub in select.ctes.values():
        yield from walk_select(sub)
    for row in select.values:
        for expr in row:
            yield from walk(expr)
    for item in select.from_items:
        if item.subquery is not None:
            yield from walk_select(item.subquery)
        for join in item.joins:
            if join.subquery is not None:
                yield from walk_select(join.subquery)


def conjoin(expr: Expr | None) -> list[Expr]:
    """최상위 AND 를 납작하게 편다."""
    if expr is None:
        return []
    if isinstance(expr, Binary) and expr.op == "AND":
        return conjoin(expr.left) + conjoin(expr.right)
    return [expr]


def disjoin(expr: Expr) -> list[Expr]:
    if isinstance(expr, Binary) and expr.op == "OR":
        return disjoin(expr.left) + disjoin(expr.right)
    return [expr]


def bare_column(expr: Expr | None) -> Column | None:
    if isinstance(expr, Column):
        return expr
    if isinstance(expr, Collate):
        return bare_column(expr.expr)
    return None


def literal_value(expr: Expr | None) -> tuple[bool, Any]:
    """리터럴인가, 값은 무엇인가. 음수 리터럴(-1)도 리터럴로 본다."""
    if isinstance(expr, Literal):
        return True, expr.value
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.expr, Literal) \
            and expr.expr.kind in ("int", "real"):
        return True, -expr.expr.value
    return False, None


def expr_text(expr: Expr | None) -> str:
    """사람이 읽는 짧은 형태 — 증거에 쓴다."""
    if expr is None:
        return ""
    if isinstance(expr, Literal):
        if expr.kind == "text":
            return "'" + str(expr.value).replace("'", "''") + "'"
        return expr.raw or str(expr.value)
    if isinstance(expr, Param):
        return expr.name
    if isinstance(expr, Column):
        return f"{expr.table}.{expr.name}" if expr.table else expr.name
    if isinstance(expr, Star):
        return f"{expr.table}.*" if expr.table else "*"
    if isinstance(expr, Func):
        inner = ", ".join(expr_text(arg) for arg in expr.args)
        return f"{expr.name.upper()}({'DISTINCT ' if expr.distinct else ''}{inner})"
    if isinstance(expr, Binary):
        return f"{expr_text(expr.left)} {expr.op} {expr_text(expr.right)}"
    if isinstance(expr, Unary):
        return f"{expr.op} {expr_text(expr.expr)}" if expr.op == "NOT" else f"{expr.op}{expr_text(expr.expr)}"
    if isinstance(expr, Collate):
        return f"{expr_text(expr.expr)} COLLATE {expr.collation}"
    if isinstance(expr, Cast):
        return f"CAST({expr_text(expr.expr)} AS {expr.type})"
    if isinstance(expr, Between):
        return f"{expr_text(expr.expr)} {'NOT ' if expr.negated else ''}BETWEEN {expr_text(expr.low)} AND {expr_text(expr.high)}"
    if isinstance(expr, InList):
        return f"{expr_text(expr.expr)} {'NOT ' if expr.negated else ''}IN ({', '.join(expr_text(i) for i in expr.items[:4])}{'…' if len(expr.items) > 4 else ''})"
    if isinstance(expr, InSelect):
        return f"{expr_text(expr.expr)} {'NOT ' if expr.negated else ''}IN (SELECT …)"
    if isinstance(expr, IsNull):
        return f"{expr_text(expr.expr)} IS {'NOT ' if expr.negated else ''}NULL"
    if isinstance(expr, Like):
        tail = f" ESCAPE {expr_text(expr.escape)}" if expr.escape is not None else ""
        return f"{expr_text(expr.expr)} {'NOT ' if expr.negated else ''}{expr.op} {expr_text(expr.pattern)}{tail}"
    if isinstance(expr, Case):
        return "CASE … END"
    if isinstance(expr, SubqueryExpr):
        return "(SELECT …)"
    if isinstance(expr, ExistsExpr):
        return f"{'NOT ' if expr.negated else ''}EXISTS (SELECT …)"
    return type(expr).__name__
