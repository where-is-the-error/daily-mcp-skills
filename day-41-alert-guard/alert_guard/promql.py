"""PromQL 렉서·파서·정적 분석.

Prometheus 가 규칙 파일을 읽을 때와 같은 자리에서 실패하는 것(문법·함수 이름·인자 개수·인자 종류·
정규식·빈 선택자)을 먼저 잡는다. 쿼리를 평가하지는 않는다 — 시계열 데이터 없이 식의 모양만 본다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .duration import DurationError, parse_duration

# --------------------------------------------------------------------------- 오류


class ParseError(ValueError):
    def __init__(self, kind: str, message: str, pos: int | None = None):
        self.kind = kind
        self.message = message
        self.pos = pos
        super().__init__(f"{message} (위치 {pos})" if pos is not None else message)


# --------------------------------------------------------------------------- 정규식 (RE2)

_RE2_BAD = [
    (re.compile(r"\(\?[=!<]"), "lookahead/lookbehind (?= ?! ?<= ?<!)"),
    (re.compile(r"\\[1-9]"), "역참조 \\1"),
    (re.compile(r"\\k<"), "이름 역참조 \\k<"),
    (re.compile(r"\(\?>"), "원자 그룹 (?>"),
    (re.compile(r"\\Z"), "\\Z (RE2 는 \\z 만)"),
    (re.compile(r"\\[Ah]"), "\\A/\\h (RE2 미지원)"),
]


def re2_problem(pattern: str) -> str | None:
    """Python re 는 받지만 RE2(Prometheus)는 거부하는 문법이면 이유."""
    for rx, why in _RE2_BAD:
        if rx.search(pattern):
            return why
    return None


def regex_ok(pattern: str) -> tuple[bool, str | None]:
    """PromQL/Alertmanager 정규식 검사 → (ok, 문제)."""
    problem = re2_problem(pattern)
    if problem:
        return False, f"RE2 미지원 문법: {problem}"
    try:
        re.compile(pattern)
    except re.error as exc:
        return False, f"정규식 오류: {exc}"
    return True, None


def regex_matches(pattern: str, value: str) -> bool:
    """Prometheus 라벨 정규식 매처 — 전체가 앵커된다."""
    try:
        return re.fullmatch(pattern, value) is not None
    except re.error:
        return False


# --------------------------------------------------------------------------- 토큰

KEYWORDS = {
    "and", "or", "unless", "by", "without", "on", "ignoring", "group_left", "group_right",
    "bool", "offset", "atan2",
}
AGG_OPS = {
    "sum", "avg", "count", "min", "max", "group", "stddev", "stdvar", "topk", "bottomk",
    "count_values", "quantile", "limitk", "limit_ratio",
}
AGG_CASE_INSENSITIVE = True
COMPARISON_OPS = {"==", "!=", "<", "<=", ">", ">="}
SET_OPS = {"and", "or", "unless"}
ARITH_OPS = {"+", "-", "*", "/", "%", "^", "atan2"}

_DUR_TOKEN = re.compile(r"(?:\d+(?:ms|s|m|h|d|w|y))+(?![A-Za-z0-9_])")
_NUM_TOKEN = re.compile(r"0[xX][0-9a-fA-F]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_IDENT = re.compile(r"[A-Za-z_:][A-Za-z0-9_:]*")
_TWO_CHAR = ("==", "!=", "=~", "!~", "<=", ">=")
_ONE_CHAR = set("{}()[],:=<>+-*/%^@")


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    pos: int

    def __repr__(self) -> str:  # pragma: no cover - 디버그용
        return f"{self.kind}({self.value!r})@{self.pos}"


def _decode_string(src: str, start: int, quote: str) -> tuple[str, int]:
    """`start` 는 여는 따옴표 위치. 닫는 따옴표 다음 위치를 돌려준다."""
    out: list[str] = []
    i = start + 1
    n = len(src)
    if quote == "`":
        while i < n and src[i] != "`":
            out.append(src[i])
            i += 1
        if i >= n:
            raise ParseError("unclosed_string", "백틱 문자열이 닫히지 않았다", start)
        return "".join(out), i + 1
    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'", "a": "\a",
              "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
    while i < n:
        ch = src[i]
        if ch == quote:
            return "".join(out), i + 1
        if ch == "\n":
            raise ParseError("unclosed_string", "문자열이 줄바꿈 전에 닫히지 않았다", start)
        if ch == "\\":
            i += 1
            if i >= n:
                raise ParseError("unclosed_string", "문자열 끝의 역슬래시", start)
            esc = src[i]
            if esc in simple:
                out.append(simple[esc])
                i += 1
            elif esc == "x" and i + 2 < n:
                out.append(chr(int(src[i + 1:i + 3], 16)))
                i += 3
            elif esc == "u" and i + 4 < n:
                out.append(chr(int(src[i + 1:i + 5], 16)))
                i += 5
            elif esc == "U" and i + 8 < n:
                out.append(chr(int(src[i + 1:i + 9], 16)))
                i += 9
            else:
                out.append("\\" + esc)
                i += 1
            continue
        out.append(ch)
        i += 1
    raise ParseError("unclosed_string", "문자열이 닫히지 않았다", start)


def tokenize(src: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "#":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if ch in ('"', "'", "`"):
            value, end = _decode_string(src, i, ch)
            tokens.append(Token("STR", value, i))
            i = end
            continue
        # 기간 토큰 — 숫자로 시작해 단위가 붙는다
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            m = _DUR_TOKEN.match(src, i)
            if m:
                tokens.append(Token("DUR", m.group(0), i))
                i = m.end()
                continue
            m = _NUM_TOKEN.match(src, i)
            if m:
                tokens.append(Token("NUM", m.group(0), i))
                i = m.end()
                continue
        if ch == ":" and i + 1 < n and (src[i + 1].isdigit() or src[i + 1] in "]:["):
            tokens.append(Token("COLON", ":", i))
            i += 1
            continue
        m = _IDENT.match(src, i)
        if m:
            tokens.append(Token("IDENT", m.group(0), i))
            i = m.end()
            continue
        two = src[i:i + 2]
        if two in _TWO_CHAR:
            tokens.append(Token("OP", two, i))
            i += 2
            continue
        if ch in _ONE_CHAR:
            kind = {
                "(": "LP", ")": "RP", "{": "LB", "}": "RB", "[": "LBR", "]": "RBR",
                ",": "COMMA", ":": "COLON", "@": "AT",
            }.get(ch, "OP")
            tokens.append(Token(kind, ch, i))
            i += 1
            continue
        raise ParseError("unexpected_char", f"알 수 없는 문자 {ch!r}", i)
    tokens.append(Token("EOF", "", n))
    return tokens


# --------------------------------------------------------------------------- 함수 목록

@dataclass(frozen=True)
class FuncSpec:
    name: str
    min_args: int
    max_args: int
    returns: str          # vector | scalar
    arg_kinds: tuple[str, ...] = ()   # 위치별 기대: vector|matrix|scalar|string|any
    experimental: bool = False

    def arg_kind(self, index: int) -> str:
        if index < len(self.arg_kinds):
            return self.arg_kinds[index]
        return "any"


def _f(name: str, lo: int, hi: int, returns: str = "vector", kinds: tuple[str, ...] = (),
       experimental: bool = False) -> FuncSpec:
    return FuncSpec(name, lo, hi, returns, kinds, experimental)


FUNCTIONS: dict[str, FuncSpec] = {spec.name: spec for spec in [
    # 범위 벡터 → 벡터
    _f("rate", 1, 1, kinds=("matrix",)),
    _f("irate", 1, 1, kinds=("matrix",)),
    _f("increase", 1, 1, kinds=("matrix",)),
    _f("delta", 1, 1, kinds=("matrix",)),
    _f("idelta", 1, 1, kinds=("matrix",)),
    _f("deriv", 1, 1, kinds=("matrix",)),
    _f("changes", 1, 1, kinds=("matrix",)),
    _f("resets", 1, 1, kinds=("matrix",)),
    _f("predict_linear", 2, 2, kinds=("matrix", "scalar")),
    _f("holt_winters", 3, 3, kinds=("matrix", "scalar", "scalar")),
    _f("double_exponential_smoothing", 3, 3, kinds=("matrix", "scalar", "scalar")),
    _f("avg_over_time", 1, 1, kinds=("matrix",)),
    _f("min_over_time", 1, 1, kinds=("matrix",)),
    _f("max_over_time", 1, 1, kinds=("matrix",)),
    _f("sum_over_time", 1, 1, kinds=("matrix",)),
    _f("count_over_time", 1, 1, kinds=("matrix",)),
    _f("stddev_over_time", 1, 1, kinds=("matrix",)),
    _f("stdvar_over_time", 1, 1, kinds=("matrix",)),
    _f("last_over_time", 1, 1, kinds=("matrix",)),
    _f("present_over_time", 1, 1, kinds=("matrix",)),
    _f("mad_over_time", 1, 1, kinds=("matrix",)),
    _f("quantile_over_time", 2, 2, kinds=("scalar", "matrix")),
    _f("absent_over_time", 1, 1, kinds=("matrix",)),
    _f("first_over_time", 1, 1, kinds=("matrix",), experimental=True),
    _f("ts_of_first_over_time", 1, 1, kinds=("matrix",), experimental=True),
    _f("ts_of_last_over_time", 1, 1, kinds=("matrix",), experimental=True),
    _f("ts_of_max_over_time", 1, 1, kinds=("matrix",), experimental=True),
    _f("ts_of_min_over_time", 1, 1, kinds=("matrix",), experimental=True),
    # 히스토그램
    _f("histogram_quantile", 2, 2, kinds=("scalar", "vector")),
    _f("histogram_fraction", 3, 3, kinds=("scalar", "scalar", "vector")),
    _f("histogram_avg", 1, 1, kinds=("vector",)),
    _f("histogram_count", 1, 1, kinds=("vector",)),
    _f("histogram_sum", 1, 1, kinds=("vector",)),
    _f("histogram_stddev", 1, 1, kinds=("vector",)),
    _f("histogram_stdvar", 1, 1, kinds=("vector",)),
    # 존재·벡터 변환
    _f("absent", 1, 1, kinds=("vector",)),
    _f("vector", 1, 1, kinds=("scalar",)),
    _f("scalar", 1, 1, returns="scalar", kinds=("vector",)),
    _f("time", 0, 0, returns="scalar"),
    _f("pi", 0, 0, returns="scalar"),
    _f("timestamp", 1, 1, kinds=("vector",)),
    _f("label_replace", 5, 5, kinds=("vector", "string", "string", "string", "string")),
    _f("label_join", 4, 64, kinds=("vector", "string", "string", "string")),
    _f("info", 1, 2, kinds=("vector", "any")),
    _f("sort", 1, 1, kinds=("vector",)),
    _f("sort_desc", 1, 1, kinds=("vector",)),
    _f("sort_by_label", 2, 64, kinds=("vector", "string")),
    _f("sort_by_label_desc", 2, 64, kinds=("vector", "string")),
    # 수학
    _f("abs", 1, 1, kinds=("vector",)),
    _f("ceil", 1, 1, kinds=("vector",)),
    _f("floor", 1, 1, kinds=("vector",)),
    _f("round", 1, 2, kinds=("vector", "scalar")),
    _f("clamp", 3, 3, kinds=("vector", "scalar", "scalar")),
    _f("clamp_min", 2, 2, kinds=("vector", "scalar")),
    _f("clamp_max", 2, 2, kinds=("vector", "scalar")),
    _f("exp", 1, 1, kinds=("vector",)),
    _f("ln", 1, 1, kinds=("vector",)),
    _f("log2", 1, 1, kinds=("vector",)),
    _f("log10", 1, 1, kinds=("vector",)),
    _f("sqrt", 1, 1, kinds=("vector",)),
    _f("sgn", 1, 1, kinds=("vector",)),
    _f("deg", 1, 1, kinds=("vector",)),
    _f("rad", 1, 1, kinds=("vector",)),
    _f("sin", 1, 1, kinds=("vector",)),
    _f("cos", 1, 1, kinds=("vector",)),
    _f("tan", 1, 1, kinds=("vector",)),
    _f("asin", 1, 1, kinds=("vector",)),
    _f("acos", 1, 1, kinds=("vector",)),
    _f("atan", 1, 1, kinds=("vector",)),
    _f("sinh", 1, 1, kinds=("vector",)),
    _f("cosh", 1, 1, kinds=("vector",)),
    _f("tanh", 1, 1, kinds=("vector",)),
    _f("asinh", 1, 1, kinds=("vector",)),
    _f("acosh", 1, 1, kinds=("vector",)),
    _f("atanh", 1, 1, kinds=("vector",)),
    # 날짜
    _f("day_of_month", 0, 1, kinds=("vector",)),
    _f("day_of_week", 0, 1, kinds=("vector",)),
    _f("day_of_year", 0, 1, kinds=("vector",)),
    _f("days_in_month", 0, 1, kinds=("vector",)),
    _f("hour", 0, 1, kinds=("vector",)),
    _f("minute", 0, 1, kinds=("vector",)),
    _f("month", 0, 1, kinds=("vector",)),
    _f("year", 0, 1, kinds=("vector",)),
]}

# 범위 벡터를 첫 인자로 받는 함수 (창 길이 검사 대상)
RANGE_FUNCS = {name for name, spec in FUNCTIONS.items() if spec.arg_kinds[:1] == ("matrix",)}
# 카운터에만 뜻이 있는 함수
COUNTER_RANGE_FUNCS = {"rate", "irate", "increase"}
# 라벨을 그대로 두는 함수 (출력 라벨 추정용)
LABEL_PRESERVING = set(RANGE_FUNCS) - {"absent_over_time"} | {
    "abs", "ceil", "floor", "round", "clamp", "clamp_min", "clamp_max", "exp", "ln", "log2",
    "log10", "sqrt", "sgn", "deg", "rad", "sin", "cos", "tan", "asin", "acos", "atan", "sinh",
    "cosh", "tanh", "asinh", "acosh", "atanh", "timestamp", "sort", "sort_desc",
    "sort_by_label", "sort_by_label_desc",
}
HISTOGRAM_FUNCS = {"histogram_quantile", "histogram_fraction", "histogram_avg", "histogram_count",
                   "histogram_sum", "histogram_stddev", "histogram_stdvar"}


# --------------------------------------------------------------------------- AST

@dataclass
class Matcher:
    name: str
    op: str
    value: str
    pos: int = 0
    regex_ok: bool = True
    regex_problem: str | None = None

    def matches(self, labels: dict[str, str]) -> bool:
        val = labels.get(self.name, "")
        if self.op == "=":
            return val == self.value
        if self.op == "!=":
            return val != self.value
        if self.op == "=~":
            return regex_matches(self.value, val)
        return not regex_matches(self.value, val)

    def matches_empty(self) -> bool:
        return self.matches({})

    def as_dict(self) -> dict:
        return {"name": self.name, "op": self.op, "value": self.value}


@dataclass
class Node:
    pos: int = field(default=0, kw_only=True)

    def children(self) -> list["Node"]:
        return []


@dataclass
class NumberLit(Node):
    value: float = 0.0


@dataclass
class StringLit(Node):
    value: str = ""


@dataclass
class VectorSelector(Node):
    metric: str | None = None
    matchers: list[Matcher] = field(default_factory=list)
    offset_s: float = 0.0
    at: str | None = None            # "@ 1234" 또는 "@ start()" / "@ end()"
    offset_set: bool = False

    def children(self) -> list[Node]:
        return []

    def label_matchers(self) -> list[Matcher]:
        out = list(self.matchers)
        if self.metric:
            out.append(Matcher("__name__", "=", self.metric, self.pos))
        return out


@dataclass
class MatrixSelector(Node):
    expr: VectorSelector | None = None
    range_s: float = 0.0
    range_text: str = ""
    offset_s: float = 0.0
    at: str | None = None

    def children(self) -> list[Node]:
        return [self.expr] if self.expr else []


@dataclass
class Subquery(Node):
    expr: Node | None = None
    range_s: float = 0.0
    range_text: str = ""
    step_s: float | None = None
    offset_s: float = 0.0
    at: str | None = None

    def children(self) -> list[Node]:
        return [self.expr] if self.expr else []


@dataclass
class Call(Node):
    func: str = ""
    args: list[Node] = field(default_factory=list)

    def children(self) -> list[Node]:
        return list(self.args)


@dataclass
class Aggregate(Node):
    op: str = ""
    args: list[Node] = field(default_factory=list)
    grouping: list[str] | None = None
    without: bool = False

    def children(self) -> list[Node]:
        return list(self.args)


@dataclass
class Binary(Node):
    op: str = ""
    left: Node | None = None
    right: Node | None = None
    bool_mod: bool = False
    matching: str | None = None      # "on" | "ignoring"
    match_labels: list[str] = field(default_factory=list)
    group: str | None = None         # "group_left" | "group_right"
    include_labels: list[str] = field(default_factory=list)

    def children(self) -> list[Node]:
        return [self.left, self.right]  # type: ignore[list-item]


@dataclass
class Unary(Node):
    op: str = "-"
    expr: Node | None = None

    def children(self) -> list[Node]:
        return [self.expr] if self.expr else []


@dataclass
class Paren(Node):
    expr: Node | None = None

    def children(self) -> list[Node]:
        return [self.expr] if self.expr else []


LABEL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def valid_label_name(name: str) -> bool:
    return bool(LABEL_NAME_RE.match(name)) and not name.startswith("__")


def _is_valid_label_any(name: str) -> bool:
    """Prometheus 3 은 따옴표 UTF-8 라벨 이름도 허용한다 — 규칙 검사는 여기서만 형식 확인."""
    return bool(name)


# --------------------------------------------------------------------------- 파서

_BIN_PREC: dict[str, tuple[int, bool]] = {
    # op: (precedence, right_assoc)
    "^": (6, True),
    "*": (5, False), "/": (5, False), "%": (5, False), "atan2": (5, False),
    "+": (4, False), "-": (4, False),
    "==": (3, False), "!=": (3, False), "<": (3, False), "<=": (3, False), ">": (3, False), ">=": (3, False),
    "and": (2, False), "unless": (2, False),
    "or": (1, False),
}


class Parser:
    def __init__(self, src: str):
        self.src = src
        self.tokens = tokenize(src)
        self.i = 0

    # -- 토큰 다루기
    def peek(self, k: int = 0) -> Token:
        j = min(self.i + k, len(self.tokens) - 1)
        return self.tokens[j]

    def next(self) -> Token:
        tok = self.tokens[self.i]
        if tok.kind != "EOF":
            self.i += 1
        return tok

    def at_kind(self, kind: str) -> bool:
        return self.peek().kind == kind

    def at_op(self, *ops: str) -> bool:
        tok = self.peek()
        return (tok.kind == "OP" and tok.value in ops) or (tok.kind == "IDENT" and tok.value in ops)

    def is_kw(self, word: str, k: int = 0) -> bool:
        tok = self.peek(k)
        return tok.kind == "IDENT" and tok.value.lower() == word

    def expect(self, kind: str, what: str, err_kind: str | None = None) -> Token:
        tok = self.peek()
        if tok.kind != kind:
            if tok.kind == "EOF":
                raise ParseError("unexpected_eof", f"{what} 가 오기 전에 식이 끝났다", tok.pos)
            raise ParseError(err_kind or "unexpected_token",
                             f"{what} 가 와야 하는데 {tok.value!r} 가 있다", tok.pos)
        return self.next()

    # -- 진입점
    def parse(self) -> Node:
        if self.at_kind("EOF"):
            raise ParseError("empty_expr", "식이 비어 있다", 0)
        node = self.parse_binary(1)
        if not self.at_kind("EOF"):
            tok = self.peek()
            if tok.kind == "RP":
                raise ParseError("unexpected_token", "짝이 없는 ')'", tok.pos)
            if tok.kind == "RB":
                raise ParseError("unexpected_token", "짝이 없는 '}'", tok.pos)
            if tok.kind == "RBR":
                raise ParseError("unexpected_token", "짝이 없는 ']'", tok.pos)
            raise ParseError("unexpected_token", f"식 뒤에 {tok.value!r} 가 남았다", tok.pos)
        return node

    def parse_binary(self, min_prec: int) -> Node:
        left = self.parse_unary()
        while True:
            tok = self.peek()
            if tok.kind == "OP":
                op = tok.value
            elif tok.kind == "IDENT" and tok.value.lower() in ("and", "or", "unless", "atan2"):
                op = tok.value.lower()
            else:
                break
            if op not in _BIN_PREC:
                break
            prec, right_assoc = _BIN_PREC[op]
            if prec < min_prec:
                break
            op_tok = self.next()
            node = self.parse_binary_modifiers(left, op, op_tok)
            next_min = prec if right_assoc else prec + 1
            node.right = self.parse_binary(next_min)
            left = node
        return left

    def parse_binary_modifiers(self, left: Node, op: str, op_tok: Token) -> Binary:
        node = Binary(op=op, left=left, pos=op_tok.pos)
        if self.is_kw("bool"):
            if op not in COMPARISON_OPS:
                raise ParseError("unexpected_token", "`bool` 은 비교 연산자에만 붙는다", self.peek().pos)
            self.next()
            node.bool_mod = True
        if self.is_kw("on") or self.is_kw("ignoring"):
            node.matching = self.next().value
            node.match_labels = self.parse_label_list()
        if self.is_kw("group_left") or self.is_kw("group_right"):
            node.group = self.next().value
            if self.at_kind("LP"):
                node.include_labels = self.parse_label_list()
        # 타입 검사 (정적으로 알 수 있는 것만)
        ltype = expr_type(left)
        if ltype == "string":
            raise ParseError("unexpected_token", f"{op} 왼쪽이 문자열이다", op_tok.pos)
        if op in SET_OPS:
            if node.matching == "on" and node.match_labels is not None and not node.match_labels:
                pass
        if op in COMPARISON_OPS and self.at_kind("NUM") and False:
            pass
        return node

    def parse_label_list(self) -> list[str]:
        self.expect("LP", "'('")
        labels: list[str] = []
        if self.at_kind("RP"):
            self.next()
            return labels
        while True:
            tok = self.peek()
            if tok.kind in ("IDENT", "STR"):
                name = self.next().value
            else:
                raise ParseError("bad_label", f"라벨 이름이 와야 하는데 {tok.value!r}", tok.pos)
            if tok.kind != "STR" and not valid_label_name(name):
                raise ParseError("bad_label", f"라벨 이름이 될 수 없다: {name!r}", tok.pos)
            if name in labels:
                # Prometheus 는 허용하지만 의미가 없다 — 파서 오류는 아니다 (감사에서 warn)
                pass
            labels.append(name)
            if self.at_kind("COMMA"):
                self.next()
                if self.at_kind("RP"):
                    raise ParseError("unexpected_token", "라벨 목록 끝에 쉼표", self.peek().pos)
                continue
            break
        self.expect("RP", "')'", err_kind="unclosed_paren")
        return labels

    def parse_unary(self) -> Node:
        tok = self.peek()
        if tok.kind == "OP" and tok.value in ("+", "-"):
            self.next()
            inner = self.parse_unary()
            return Unary(op=tok.value, expr=inner, pos=tok.pos)
        return self.parse_power()

    def parse_power(self) -> Node:
        base = self.parse_postfix()
        if self.at_op("^"):
            op_tok = self.next()
            exponent = self.parse_unary()
            node = Binary(op="^", left=base, right=exponent, pos=op_tok.pos)
            return node
        return base

    def parse_postfix(self) -> Node:
        node = self.parse_primary()
        while True:
            if self.at_kind("LBR"):
                open_tok = self.next()
                tok = self.peek()
                if tok.kind != "DUR":
                    raise ParseError("invalid_duration", f"범위 안에 기간이 와야 하는데 {tok.value!r}",
                                     tok.pos)
                dur_text = self.next().value
                try:
                    range_s = parse_duration(dur_text)
                except DurationError as exc:
                    raise ParseError("invalid_duration", str(exc), tok.pos) from exc
                is_subquery = False
                step_s: float | None = None
                if self.at_kind("COLON"):
                    is_subquery = True
                    self.next()
                    if self.at_kind("DUR"):
                        step_tok = self.next()
                        try:
                            step_s = parse_duration(step_tok.value)
                        except DurationError as exc:
                            raise ParseError("invalid_duration", str(exc), step_tok.pos) from exc
                        if step_s <= 0:
                            raise ParseError("invalid_duration", "서브쿼리 step 이 0 이다", step_tok.pos)
                if not self.at_kind("RBR"):
                    tok = self.peek()
                    if tok.kind == "EOF":
                        raise ParseError("unclosed_bracket", "']' 가 닫히지 않았다", open_tok.pos)
                    raise ParseError("unexpected_token", f"']' 가 와야 하는데 {tok.value!r} 가 있다", tok.pos)
                self.next()
                if range_s <= 0:
                    raise ParseError("invalid_duration", f"범위가 0 이다: [{dur_text}]", tok.pos)
                if is_subquery:
                    if isinstance(node, (MatrixSelector, Subquery)):
                        raise ParseError("unexpected_token", "서브쿼리·범위 벡터에 다시 [...] 를 쓸 수 없다",
                                         open_tok.pos)
                    node = Subquery(expr=node, range_s=range_s, range_text=dur_text, step_s=step_s,
                                    pos=open_tok.pos)
                else:
                    if isinstance(node, VectorSelector):
                        if node.offset_set or node.at is not None:
                            pass
                        node = MatrixSelector(expr=node, range_s=range_s, range_text=dur_text,
                                              pos=node.pos)
                    else:
                        raise ParseError("unexpected_token", "범위 [ ] 는 벡터 선택자에만 바로 붙는다 — 서브쿼리는 [기간:step]",
                                         open_tok.pos)
                continue
            if self.is_kw("offset"):
                off_tok = self.next()
                sign = 1.0
                if self.at_op("-"):
                    self.next()
                    sign = -1.0
                elif self.at_op("+"):
                    self.next()
                tok = self.peek()
                if tok.kind != "DUR":
                    raise ParseError("invalid_duration", f"offset 뒤에 기간이 와야 한다 — {tok.value!r}", tok.pos)
                self.next()
                try:
                    off_s = sign * parse_duration(tok.value)
                except DurationError as exc:
                    raise ParseError("invalid_duration", str(exc), tok.pos) from exc
                if isinstance(node, VectorSelector):
                    if node.offset_set:
                        raise ParseError("unexpected_token", "offset 이 두 번 붙었다", off_tok.pos)
                    node.offset_s, node.offset_set = off_s, True
                elif isinstance(node, (Subquery, MatrixSelector)):
                    node.offset_s = off_s
                else:
                    raise ParseError("unexpected_token", "offset 은 벡터 선택자·서브쿼리에만 붙는다", off_tok.pos)
                continue
            if self.at_kind("AT"):
                at_tok = self.next()
                tok = self.peek()
                if tok.kind == "NUM":
                    self.next()
                    at_val = f"@{float(tok.value) if not tok.value.lower().startswith('0x') else int(tok.value, 16)}"
                elif tok.kind == "OP" and tok.value in ("-", "+"):
                    self.next()
                    num = self.expect("NUM", "숫자")
                    at_val = f"@{tok.value}{num.value}"
                elif tok.kind == "IDENT" and tok.value in ("start", "end") and self.peek(1).kind == "LP":
                    fn = self.next().value
                    self.next()  # (
                    self.expect("RP", "')'")
                    at_val = f"@{fn}()"
                else:
                    raise ParseError("unexpected_token", f"@ 뒤에 시각·start()·end() 가 와야 한다 — {tok.value!r}",
                                     tok.pos)
                if isinstance(node, VectorSelector):
                    node.at = at_val
                elif isinstance(node, (Subquery, MatrixSelector)):
                    node.at = at_val
                else:
                    raise ParseError("unexpected_token", "@ 는 벡터 선택자·서브쿼리에만 붙는다", at_tok.pos)
                continue
            break
        return node

    def parse_primary(self) -> Node:
        tok = self.peek()
        if tok.kind == "LP":
            open_tok = self.next()
            if self.at_kind("RP"):
                raise ParseError("unexpected_token", "빈 괄호 '()'", open_tok.pos)
            inner = self.parse_binary(1)
            if not self.at_kind("RP"):
                if self.at_kind("EOF"):
                    raise ParseError("unclosed_paren", "'(' 가 닫히지 않았다", open_tok.pos)
                raise ParseError("unexpected_token", f"')' 가 와야 하는데 {self.peek().value!r} 가 있다",
                                 self.peek().pos)
            self.next()
            return Paren(expr=inner, pos=open_tok.pos)
        if tok.kind == "NUM":
            self.next()
            text = tok.value
            if text.lower().startswith("0x"):
                return NumberLit(value=float(int(text, 16)), pos=tok.pos)
            return NumberLit(value=float(text), pos=tok.pos)
        if tok.kind == "DUR":
            raise ParseError("unexpected_token",
                             f"기간 토큰 {tok.value!r} 은 여기서 값이 아니다 — [5m] 안이나 offset 뒤에만 쓴다", tok.pos)
        if tok.kind == "STR":
            self.next()
            return StringLit(value=tok.value, pos=tok.pos)
        if tok.kind == "LB":
            return self.parse_selector(metric=None)
        if tok.kind == "IDENT":
            word = tok.value
            lower = word.lower()
            if lower in ("inf", "nan"):
                if word in ("Inf", "inf", "INF"):
                    self.next()
                    return NumberLit(value=float("inf"), pos=tok.pos)
                if word in ("NaN", "nan", "NAN"):
                    self.next()
                    return NumberLit(value=float("nan"), pos=tok.pos)
                # `Inf`·`NaN` 소문자 변형은 PromQL 이 대소문자를 가리지 않는다
                self.next()
                return NumberLit(value=float("inf") if lower == "inf" else float("nan"), pos=tok.pos)
            if self.peek(1).kind == "LP" and lower not in AGG_OPS:
                return self.parse_call()
            if lower in AGG_OPS:
                # `sum(...)` 집계인지, 이름이 sum 인 메트릭인지: 다음이 ( 또는 by/without 이면 집계
                nxt = self.peek(1)
                if nxt.kind == "LP" or (nxt.kind == "IDENT" and nxt.value.lower() in ("by", "without")):
                    return self.parse_aggregate()
            self.next()
            metric = word
            if self.at_kind("LB"):
                return self.parse_selector(metric=metric, metric_pos=tok.pos)
            return VectorSelector(metric=metric, pos=tok.pos)
        if tok.kind == "EOF":
            raise ParseError("unexpected_eof", "식이 예상보다 먼저 끝났다", tok.pos)
        raise ParseError("unexpected_token", f"식의 시작이 될 수 없다: {tok.value!r}", tok.pos)

    def parse_call(self) -> Call:
        name_tok = self.next()
        name = name_tok.value
        spec = FUNCTIONS.get(name)
        if spec is None:
            raise ParseError("unknown_function", f"PromQL 에 없는 함수다: {name}()", name_tok.pos)
        open_tok = self.expect("LP", "'('")
        args: list[Node] = []
        if not self.at_kind("RP"):
            while True:
                args.append(self.parse_binary(1))
                if self.at_kind("COMMA"):
                    self.next()
                    continue
                break
        if not self.at_kind("RP"):
            if self.at_kind("EOF"):
                raise ParseError("unclosed_paren", f"{name}() 의 '(' 가 닫히지 않았다", open_tok.pos)
            raise ParseError("unexpected_token", f"')' 가 와야 하는데 {self.peek().value!r} 가 있다",
                             self.peek().pos)
        self.next()
        if len(args) < spec.min_args or len(args) > spec.max_args:
            if spec.min_args == spec.max_args:
                expect = f"{spec.min_args}개"
            else:
                expect = f"{spec.min_args}~{spec.max_args}개"
            raise ParseError("arity", f"{name}() 인자 {expect}가 필요하다 — {len(args)}개", name_tok.pos)
        for index, arg in enumerate(args):
            kind = spec.arg_kind(index)
            self._check_arg_kind(name, index, kind, arg, spec)
        return Call(func=name, args=args, pos=name_tok.pos)

    def _check_arg_kind(self, func: str, index: int, kind: str, arg: Node, spec: FuncSpec) -> None:
        at = expr_type(arg)
        if kind == "any" or at == "unknown":
            return
        if kind == "matrix":
            if at != "matrix":
                raise ParseError("arg_type",
                                 f"{func}() {index + 1}번째 인자는 범위 벡터여야 한다 — x[5m] 처럼 (받은 것: {at})",
                                 arg.pos)
        elif kind == "vector":
            if at != "vector":
                raise ParseError("arg_type", f"{func}() {index + 1}번째 인자는 벡터여야 한다 (받은 것: {at})", arg.pos)
        elif kind == "scalar":
            if at != "scalar":
                raise ParseError("arg_type", f"{func}() {index + 1}번째 인자는 스칼라(숫자)여야 한다 (받은 것: {at})",
                                 arg.pos)
        elif kind == "string":
            if at != "string":
                raise ParseError("arg_type", f"{func}() {index + 1}번째 인자는 문자열이어야 한다 (받은 것: {at})",
                                 arg.pos)
        if func in ("label_replace", "label_join") and kind == "string" and isinstance(arg, StringLit):
            if func == "label_replace" and index == 4:
                self._check_regex_literal(arg.value, arg.pos)
            if func == "label_replace" and index == 1 and not valid_label_name(arg.value):
                raise ParseError("bad_label", f"label_replace 목적 라벨 이름이 될 수 없다: {arg.value!r}", arg.pos)
        if func == "histogram_fraction" and index in (0, 1) and isinstance(arg, NumberLit):
            pass

    def _check_regex_literal(self, pattern: str, pos: int) -> None:
        ok, problem = regex_ok(pattern)
        if not ok:
            raise ParseError("invalid_regex", f"정규식 {pattern!r} — {problem}", pos)

    def parse_aggregate(self) -> Aggregate:
        op_tok = self.next()
        op = op_tok.value.lower()
        grouping: list[str] | None = None
        without = False
        if self.is_kw("by") or self.is_kw("without"):
            kw = self.next().value
            without = kw == "without"
            grouping = self.parse_label_list()
        if not self.at_kind("LP"):
            tok = self.peek()
            if tok.kind == "EOF":
                raise ParseError("unexpected_eof", f"{op} 뒤에 '(' 가 오기 전에 식이 끝났다", tok.pos)
            raise ParseError("unexpected_token", f"{op} 뒤에 '(' 가 와야 하는데 {tok.value!r} 가 있다", tok.pos)
        open_tok = self.next()
        args: list[Node] = []
        if not self.at_kind("RP"):
            while True:
                args.append(self.parse_binary(1))
                if self.at_kind("COMMA"):
                    self.next()
                    continue
                break
        if not self.at_kind("RP"):
            if self.at_kind("EOF"):
                raise ParseError("unclosed_paren", f"{op}( 의 '(' 가 닫히지 않았다", open_tok.pos)
            raise ParseError("unexpected_token", f"')' 가 와야 하는데 {self.peek().value!r} 가 있다",
                             self.peek().pos)
        self.next()
        if grouping is None and (self.is_kw("by") or self.is_kw("without")):
            kw = self.next().value
            without = kw == "without"
            grouping = self.parse_label_list()
        param_ops = {"topk", "bottomk", "quantile", "limitk", "limit_ratio", "count_values"}
        if op in param_ops:
            if len(args) != 2:
                raise ParseError("arity", f"{op}() 인자 2개가 필요하다 — {len(args)}개", op_tok.pos)
            if op == "count_values":
                if not isinstance(args[0], StringLit):
                    raise ParseError("arg_type", "count_values() 첫 인자는 라벨 이름 문자열이어야 한다", args[0].pos)
                if not valid_label_name(args[0].value):
                    raise ParseError("bad_label", f"count_values 라벨 이름이 될 수 없다: {args[0].value!r}", args[0].pos)
            else:
                if expr_type(args[0]) != "scalar":
                    raise ParseError("arg_type", f"{op}() 첫 인자는 스칼라여야 한다 (받은 것: {expr_type(args[0])})",
                                     args[0].pos)
            if expr_type(args[1]) != "vector":
                raise ParseError("arg_type", f"{op}() 마지막 인자는 벡터여야 한다", args[1].pos)
        else:
            if len(args) != 1:
                raise ParseError("arity", f"{op}() 인자 1개가 필요하다 — {len(args)}개", op_tok.pos)
            if expr_type(args[0]) != "vector":
                raise ParseError("arg_type", f"{op}() 인자는 벡터여야 한다 (받은 것: {expr_type(args[0])})",
                                 args[0].pos)
        return Aggregate(op=op.lower(), args=args, grouping=grouping, without=without, pos=op_tok.pos)

    def parse_selector(self, metric: str | None, metric_pos: int | None = None) -> VectorSelector:
        open_tok = self.expect("LB", "'{'", err_kind="unclosed_brace")
        matchers: list[Matcher] = []
        seen_metric: str | None = metric
        if not self.at_kind("RB"):
            while True:
                tok = self.peek()
                if tok.kind == "STR" and (self.peek(1).kind == "COMMA" or self.peek(1).kind == "RB"):
                    # {"metric.name", ...}
                    self.next()
                    if seen_metric is not None:
                        raise ParseError("bad_matcher", "메트릭 이름이 두 번 왔다", tok.pos)
                    seen_metric = tok.value
                else:
                    if tok.kind not in ("IDENT", "STR"):
                        if tok.kind == "EOF":
                            raise ParseError("unclosed_brace", "'{' 가 닫히지 않았다", open_tok.pos)
                        raise ParseError("bad_matcher", f"라벨 매처가 와야 하는데 {tok.value!r}", tok.pos)
                    name_tok = self.next()
                    label = name_tok.value
                    if name_tok.kind != "STR" and not valid_label_name(label) and label != "__name__":
                        raise ParseError("bad_label", f"라벨 이름이 될 수 없다: {label!r}", name_tok.pos)
                    op_tok = self.peek()
                    if op_tok.kind != "OP" or op_tok.value not in ("=", "!=", "=~", "!~"):
                        raise ParseError("bad_matcher",
                                         f"매처 연산자(=, !=, =~, !~)가 와야 하는데 {op_tok.value!r} 가 있다",
                                         op_tok.pos)
                    self.next()
                    val_tok = self.peek()
                    if val_tok.kind != "STR":
                        raise ParseError("bad_matcher",
                                         f"매처 값은 따옴표 문자열이어야 한다 — {val_tok.value!r}", val_tok.pos)
                    self.next()
                    regex_problem = None
                    regex_valid = True
                    if op_tok.value in ("=~", "!~"):
                        regex_valid, regex_problem = regex_ok(val_tok.value)
                        if not regex_valid and regex_problem and regex_problem.startswith("정규식 오류"):
                            raise ParseError("invalid_regex", f"정규식 {val_tok.value!r} — {regex_problem}",
                                             val_tok.pos)
                    matchers.append(Matcher(name=label, op=op_tok.value, value=val_tok.value, pos=name_tok.pos,
                                            regex_ok=regex_valid, regex_problem=regex_problem))
                if self.at_kind("COMMA"):
                    self.next()
                    if self.at_kind("RB"):
                        break
                    continue
                break
        if not self.at_kind("RB"):
            if self.at_kind("EOF"):
                raise ParseError("unclosed_brace", "'{' 가 닫히지 않았다", open_tok.pos)
            raise ParseError("bad_matcher", f"'}}' 가 와야 하는데 {self.peek().value!r} 가 있다", self.peek().pos)
        self.next()
        pos = metric_pos if metric_pos is not None else open_tok.pos
        sel = VectorSelector(metric=seen_metric, matchers=matchers, pos=pos)
        # Prometheus: 선택자는 빈 문자열과 맞지 않는 매처를 적어도 하나 가져야 한다
        if not _selector_has_nonempty_matcher(sel):
            raise ParseError("empty_selector",
                             "선택자의 모든 매처가 빈 값을 맞힌다 — 적어도 하나는 비어 있지 않은 값과 맞아야 한다",
                             open_tok.pos)
        return sel


def _selector_has_nonempty_matcher(sel: VectorSelector) -> bool:
    if sel.metric:
        return True
    return any(not m.matches_empty() for m in sel.matchers)


def _check_static_types(node: Node) -> None:
    """Prometheus 파서가 거부하는 정적 타입 오류 (스칼라 비교 bool 누락, 집합 연산에 스칼라)."""
    for child in node.children():
        _check_static_types(child)
    if isinstance(node, Binary):
        lt, rt = expr_type(node.left), expr_type(node.right)
        if node.op in COMPARISON_OPS and lt == "scalar" and rt == "scalar" and not node.bool_mod:
            raise ParseError("scalar_comparison_no_bool",
                             "comparisons between scalars must use BOOL modifier", node.pos)
        if node.op in SET_OPS and ("scalar" in (lt, rt) or "string" in (lt, rt)):
            raise ParseError("set_op_scalar", f"set operator {node.op!r} not allowed in scalar expression", node.pos)


def parse(src: str) -> Node:
    """PromQL 문자열 → AST. 실패하면 ParseError(kind, message, pos)."""
    node = Parser(src).parse()
    _check_static_types(node)
    return node


# --------------------------------------------------------------------------- 타입·분석 도우미

def expr_type(node: Node) -> str:
    if isinstance(node, NumberLit):
        return "scalar"
    if isinstance(node, StringLit):
        return "string"
    if isinstance(node, VectorSelector):
        return "vector"
    if isinstance(node, (MatrixSelector, Subquery)):
        return "matrix"
    if isinstance(node, Call):
        spec = FUNCTIONS.get(node.func)
        return spec.returns if spec else "unknown"
    if isinstance(node, Aggregate):
        return "vector"
    if isinstance(node, Binary):
        lt, rt = expr_type(node.left), expr_type(node.right)  # type: ignore[arg-type]
        if lt == "unknown" or rt == "unknown":
            return "unknown"
        if lt == "vector" or rt == "vector":
            return "vector"
        if lt == "scalar" and rt == "scalar":
            return "scalar"
        return "unknown"
    if isinstance(node, Unary):
        return expr_type(node.expr)  # type: ignore[arg-type]
    if isinstance(node, Paren):
        return expr_type(node.expr)  # type: ignore[arg-type]
    return "unknown"


def walk(node: Node | None):
    if node is None:
        return
    yield node
    for child in node.children():
        yield from walk(child)


def vector_selectors(node: Node | None) -> list[VectorSelector]:
    return [n for n in walk(node) if isinstance(n, VectorSelector)]


def metrics(node: Node | None) -> set[str]:
    return {sel.metric for sel in vector_selectors(node) if sel.metric}


def calls(node: Node | None) -> list[Call]:
    return [n for n in walk(node) if isinstance(n, Call)]


def aggregates(node: Node | None) -> list[Aggregate]:
    return [n for n in walk(node) if isinstance(n, Aggregate)]


def binaries(node: Node | None) -> list[Binary]:
    return [n for n in walk(node) if isinstance(n, Binary)]


def range_windows(node: Node | None) -> list[tuple[str, float, Node]]:
    """(함수 이름 또는 'subquery', 창 초, 노드) — rate·increase 등의 창과 서브쿼리 창."""
    out: list[tuple[str, float, Node]] = []
    for call in calls(node):
        spec = FUNCTIONS.get(call.func)
        if spec and spec.arg_kinds[:1] == ("matrix",) and call.args:
            arg = call.args[0]
            if isinstance(arg, MatrixSelector):
                out.append((call.func, arg.range_s, arg))
            elif isinstance(arg, Subquery):
                out.append((call.func, arg.range_s, arg))
        elif call.func in ("quantile_over_time",) and len(call.args) >= 2:
            arg = call.args[1]
            if isinstance(arg, (MatrixSelector, Subquery)):
                out.append((call.func, arg.range_s, arg))
    for sub in walk(node):
        if isinstance(sub, Subquery):
            out.append(("subquery", sub.range_s, sub))
    return out


def range_selector_of_call(call: Call) -> MatrixSelector | Subquery | None:
    spec = FUNCTIONS.get(call.func)
    index = 0
    if call.func == "quantile_over_time":
        index = 1
    elif spec and spec.arg_kinds[:1] != ("matrix",):
        return None
    if len(call.args) > index and isinstance(call.args[index], (MatrixSelector, Subquery)):
        return call.args[index]
    return None


def has_top_level_comparison(node: Node) -> bool:
    """알림 식이 '값을 거르는 비교'로 끝나는가 — 최상위 연산 사슬에 비교 연산자가 있는가.

    괄호·이항 연산 트리의 꼭대기에서 비교 연산자를 만나면 True. 집계 안쪽의 비교는 세지 않는다.
    """
    if isinstance(node, Paren):
        return has_top_level_comparison(node.expr)  # type: ignore[arg-type]
    if isinstance(node, Binary):
        if node.op in COMPARISON_OPS:
            return True
        if node.op in SET_OPS:
            return has_top_level_comparison(node.left) or has_top_level_comparison(node.right)  # type: ignore[arg-type]
        # 산술이면 한쪽에 비교가 있어도 값이 다시 숫자가 된다
        return False
    return False


def top_level_aggregate(node: Node) -> Aggregate | None:
    if isinstance(node, Paren):
        return top_level_aggregate(node.expr)  # type: ignore[arg-type]
    if isinstance(node, Binary):
        # 양쪽이 모두 집계면 왼쪽 기준; 한쪽이라도 집계가 아니면 그대로
        return top_level_aggregate(node.left)  # type: ignore[arg-type]
    if isinstance(node, Aggregate):
        return node
    return None


@dataclass
class LabelInfo:
    """식이 어떤 라벨을 남기는지 — 확실한 것만."""
    closed: set[str] | None = None     # 있으면: 이 식의 출력 라벨은 이 집합의 부분집합
    excluded: set[str] = field(default_factory=set)
    present: set[str] = field(default_factory=set)

    def merge(self, other: "LabelInfo") -> "LabelInfo":
        closed = None
        if self.closed is not None and other.closed is not None:
            closed = self.closed & other.closed
        elif self.closed is not None:
            closed = set(self.closed) - other.excluded
            if closed == set(self.closed):
                closed = None
        elif other.closed is not None:
            closed = set(other.closed) - self.excluded
            if closed == set(other.closed):
                closed = None
        return LabelInfo(closed=closed, excluded=self.excluded | other.excluded, present=self.present | other.present)


def label_info(node: Node | None, *, extra: set[str] | None = None) -> LabelInfo:
    """식의 출력 라벨에 대해 확실한 것을 추정한다."""
    extra = extra or set()
    if node is None:
        return LabelInfo()
    if isinstance(node, NumberLit):
        return LabelInfo(closed=set(), excluded=set(), present=set(extra))
    if isinstance(node, StringLit):
        return LabelInfo()
    if isinstance(node, VectorSelector):
        eq = {m.name for m in node.matchers if m.op == "=" and m.value != "" and m.name != "__name__"}
        eq.discard("__name__")
        if node.metric:
            eq.add("__name__")
        return LabelInfo(closed=None, excluded=set(), present=eq | extra)
    if isinstance(node, (MatrixSelector, Subquery)):
        return label_info(node.expr, extra=extra)
    if isinstance(node, Paren):
        return label_info(node.expr, extra=extra)
    if isinstance(node, Unary):
        return label_info(node.expr, extra=extra)
    if isinstance(node, Aggregate):
        info = label_info(node.args[-1] if node.args else None, extra=extra)
        if node.grouping is not None and not node.without:
            closed = set(node.grouping) | extra
            return LabelInfo(closed=closed, excluded=set(), present=closed)
        if node.grouping is not None and node.without:
            excl = set(node.grouping)
            if info.closed is not None:
                return LabelInfo(closed=(info.closed - excl) | extra, excluded=excl,
                                 present=((info.present - excl) | extra))
            return LabelInfo(closed=None, excluded=info.excluded | excl, present=info.present | extra)
        # by/without 없음 → 라벨 전부 사라진다 (alertname 외 없음)
        return LabelInfo(closed=set(extra), excluded=set(), present=set(extra))
    if isinstance(node, Call):
        name = node.func
        if name == "absent":
            arg = node.args[0]
            if isinstance(arg, VectorSelector):
                eq = {m.name for m in arg.matchers if m.op == "=" and m.value != "" and m.name != "__name__"}
                return LabelInfo(closed=eq | extra, excluded=set(), present=eq | extra)
            return LabelInfo(closed=set(extra), excluded=set(), present=set(extra))
        if name in ("absent_over_time", "present_over_time"):
            arg = node.args[0]
            inner = arg.expr if isinstance(arg, MatrixSelector) else None
            if isinstance(inner, VectorSelector):
                eq = {m.name for m in inner.matchers if m.op == "=" and m.value != "" and m.name != "__name__"}
                return LabelInfo(closed=eq | extra, excluded=set(), present=eq | extra)
            return LabelInfo(closed=set(extra), excluded=set(), present=set(extra))
        if name == "vector":
            return LabelInfo(closed=set(extra), excluded=set(), present=set(extra))
        if name == "scalar" or name in ("time", "pi"):
            return LabelInfo()
        if name == "label_replace":
            info = label_info(node.args[0], extra=extra)
            dst = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], StringLit) else None
            if info.closed is not None and dst:
                info = LabelInfo(closed=info.closed | {dst}, excluded=info.excluded - {dst},
                                 present=info.present | {dst})
            return info
        if name == "label_join":
            info = label_info(node.args[0], extra=extra)
            dst = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], StringLit) else None
            if info.closed is not None and dst:
                info = LabelInfo(closed=info.closed | {dst}, excluded=info.excluded - {dst},
                                 present=info.present | {dst})
            return info
        if name in HISTOGRAM_FUNCS:
            info = label_info(node.args[-1], extra=extra)
            excl = info.excluded | {"le"}
            closed = None if info.closed is None else info.closed - {"le"}
            return LabelInfo(closed=closed, excluded=excl, present=info.present - {"le"})
        if name in LABEL_PRESERVING:
            first = node.args[0] if node.args else None
            return label_info(first, extra=extra)
        if name in ("sort", "sort_desc", "sort_by_label", "sort_by_label_desc", "clamp", "clamp_min",
                    "clamp_max", "round", "info"):
            return label_info(node.args[0] if node.args else None, extra=extra)
        return label_info(node.args[0] if node.args else None, extra=extra)
    if isinstance(node, Binary):
        left, right = node.left, node.right
        if node.op in SET_OPS:
            li = label_info(left, extra=extra)
            ri = label_info(right, extra=extra)
            if li.closed is not None and ri.closed is not None:
                return LabelInfo(closed=li.closed | ri.closed, excluded=li.excluded & ri.excluded,
                                 present=li.present | ri.present)
            closed = li.closed if li.closed is not None else None
            return LabelInfo(closed=closed, excluded=li.excluded, present=li.present | extra)
        li = label_info(left, extra=extra)
        ri = label_info(right, extra=extra)
        if node.group == "group_right":
            base = ri
        else:
            base = li
        if node.matching == "on":
            closed = set(node.match_labels) | set(node.include_labels) | extra
            if node.group is None or node.group == "group_left":
                if base.closed is not None:
                    closed &= (base.closed | set(node.include_labels) | extra)
            return LabelInfo(closed=closed, excluded=base.excluded, present=closed)
        if node.matching == "ignoring":
            excl = set(node.match_labels)
            if base.closed is not None:
                return LabelInfo(closed=(base.closed - excl) | set(node.include_labels) | extra,
                                 excluded=base.excluded | excl, present=base.present | extra)
            return LabelInfo(closed=None, excluded=base.excluded | excl,
                             present=(base.present - excl) | extra)
        # 기본 매칭 (1:1, 왼쪽 라벨 유지)
        if base.closed is not None:
            return LabelInfo(closed=base.closed | set(node.include_labels) | extra,
                             excluded=base.excluded, present=base.present | extra)
        return LabelInfo(closed=None, excluded=base.excluded, present=base.present | extra)
    return LabelInfo()


# --------------------------------------------------------------------------- 알림식 판정

def alert_selector_metrics(node: Node | None) -> set[str]:
    return metrics(node)
