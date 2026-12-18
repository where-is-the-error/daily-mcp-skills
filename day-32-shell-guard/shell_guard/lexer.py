"""POSIX 셸 토크나이저.

스크립트를 **단어와 연산자**로 쪼개고, 단어 안에서 어디가 인용됐고 어디가 확장인지를
남긴다. 이 구분이 없으면 `rm -rf "$DIR"` 과 `rm -rf $DIR` 이 같은 줄로 보이고,
`'*'` 와 `*` 이 같은 글자로 보인다. 정규식으로는 그 둘을 가릴 수 없다.

읽는 것: 작은따옴표 · 큰따옴표 · `$'...'` · 역따옴표 · `$name` · `${name:-x}` · `$(...)`
· `$((...))` · `\\` 이스케이프 · 줄 이음(`\\`+줄바꿈) · 주석 · 히어독(`<<EOF`).
읽지 않는 것(본문을 명령으로 보지 않음): 히어독 본문.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 인용 상태 — 단어 안의 한 조각이 어떤 따옴표 안에 있었는지
NONE = "none"        # 인용 없음: 쪼개지고, 글롭되고, 빈 값이면 사라진다
SINGLE = "single"    # '...' : 글자 그대로
DOUBLE = "double"    # "..." : 쪼개지지 않음(단 $@ 는 예외), 글롭 없음
ANSI = "ansi"        # $'...' : C 이스케이프를 푼 글자
ESCAPE = "escape"    # \\x : 글자 그대로, 글롭 없음

SPECIAL_PARAMS = set("@*#?-$!0123456789")

OPERATORS = (
    ";;&", "&>>", "<<<", "<<-", ";;", ";&", "&&", "||", "|&", ">>", ">&", "<&",
    "<>", ">|", "&>", "<<", ";", "&", "|", "(", ")", "<", ">",
)


@dataclass
class Expansion:
    kind: str            # param | cmdsub | arith | backtick
    text: str            # 원문 그대로 ($var, ${v:-x}, $(...), `...`)
    quoted: str
    line: int
    name: str = ""       # param 이면 변수 이름
    op: str = ""         # ${v:-x} 의 :- 같은 연산자
    inner: str = ""      # cmdsub 이면 안쪽 원문

    @property
    def protected(self) -> bool:
        """따옴표 안인가. POSIX 는 인용 밖 확장 결과를 **전부** 필드로 나눈다.

        `${v:-x}`·`${v#p}`·`${v:?}` 도 마찬가지다 — `:?` 는 빈 값을 막을 뿐,
        결과를 한 인자로 묶지는 않는다. 그래서 '쪼개지지 않는다'는 인용과
        산술(`$(( ))` — 숫자)뿐이다.
        """
        if self.kind == "arith":
            return True
        return self.quoted in (DOUBLE, ANSI, SINGLE)

    @property
    def splittable(self) -> bool:
        """값이 공백을 담으면 인자가 늘어날 수 있는가."""
        return not self.protected


@dataclass
class Part:
    text: str
    quoted: str

    @property
    def is_glob(self) -> bool:
        # 큰따옴표 안의 * 와 ? 는 글자다. 인용 밖과 $'...' 밖에서만 글롭이다.
        return self.quoted == NONE and any(c in self.text for c in "*?[")


@dataclass
class Word:
    pieces: list = field(default_factory=list)   # Part | Expansion (순서 보존)
    raw: str = ""
    line: int = 1
    col: int = 0

    @property
    def parts(self) -> list[Part]:
        return [p for p in self.pieces if isinstance(p, Part)]

    @property
    def exps(self) -> list[Expansion]:
        return [p for p in self.pieces if isinstance(p, Expansion)]

    @property
    def text(self) -> str:
        return "".join(p.text for p in self.pieces)

    @property
    def is_literal(self) -> bool:
        return not self.exps

    @property
    def literal(self) -> str | None:
        return self.text if not self.exps else None

    @property
    def has_glob(self) -> bool:
        return any(p.is_glob for p in self.parts)

    @property
    def glob_risk(self) -> bool:
        """인용 밖 확장은 값이 * 를 담으면 글롭된다 — 값에 따라 달라진다."""
        if self.has_glob:
            return False
        return any(e.splittable for e in self.exps)

    @property
    def unquoted_exps(self) -> list[Expansion]:
        return [e for e in self.exps if e.splittable]

    @property
    def empty_possible(self) -> bool:
        """따옴표 밖 확장 하나로만 이루어져, 빈 값이면 인자가 통째로 사라지는가."""
        if not self.exps:
            return False
        if any(p.text for p in self.parts):
            return False
        return any(e.splittable for e in self.exps)

    def __str__(self) -> str:  # pragma: no cover - 디버그용
        return self.raw or self.text


@dataclass
class Redirect:
    op: str
    fd: str
    target: Word
    line: int


@dataclass
class Token:
    kind: str            # word | op | newline | heredoc
    value: str = ""
    word: Word | None = None
    line: int = 1
    col: int = 0
    body: str = ""       # heredoc 본문
    quoted_delim: bool = False


class LexError(ValueError):
    pass


class _Scanner:
    def __init__(self, src: str):
        self.src = src
        self.n = len(src)
        self.i = 0
        self.line = 1
        self.col = 0
        self.tokens: list[Token] = []
        self.pending: list[tuple[str, bool, bool]] = []   # (delim, strip_tabs, quoted)

    # ---------------------------------------------------------------- 위치
    def _bump(self, count: int = 1) -> str:
        out = self.src[self.i:self.i + count]
        for ch in out:
            if ch == "\n":
                self.line += 1
                self.col = 0
            else:
                self.col += 1
        self.i += count
        return out

    def _peek(self, at: int = 0) -> str:
        j = self.i + at
        return self.src[j] if j < self.n else ""

    # ---------------------------------------------------------------- 본체
    def run(self) -> list[Token]:
        while self.i < self.n:
            ch = self._peek()
            if ch in " \t":
                self._bump()
                continue
            if ch == "\\" and self._peek(1) == "\n":
                self._bump(2)
                continue
            if ch == "\n":
                line, col = self.line, self.col
                self._bump()
                self.tokens.append(Token("newline", "\n", line=line, col=col))
                self._read_heredocs()
                continue
            if ch == "#":
                while self.i < self.n and self._peek() != "\n":
                    self._bump()
                continue
            if ch in "<>" and self._peek(1) == "(":
                self.tokens.append(self._read_word())
                continue
            op = self._match_operator()
            if op is not None:
                line, col = self.line, self.col
                self._bump(len(op))
                self.tokens.append(Token("op", op, line=line, col=col))
                if op in ("<<", "<<-"):
                    self._queue_heredoc(op == "<<-")
                continue
            self.tokens.append(self._read_word())
        return self.tokens

    def _match_operator(self) -> str | None:
        for op in OPERATORS:
            if self.src.startswith(op, self.i):
                return op
        return None

    def _queue_heredoc(self, strip_tabs: bool) -> None:
        while self.i < self.n and self._peek() in " \t":
            self._bump()
        if self.i >= self.n:
            return
        token = self._read_word()
        self.tokens.append(token)
        delim = token.word.text if token.word else token.value
        quoted = any(p.quoted != NONE for p in (token.word.parts if token.word else []))
        self.pending.append((delim, strip_tabs, quoted))

    def _read_heredocs(self) -> None:
        if not self.pending:
            return
        queue = self.pending
        self.pending = []
        for delim, strip_tabs, quoted in queue:
            body: list[str] = []
            while self.i < self.n:
                end = self.src.find("\n", self.i)
                if end < 0:
                    end = self.n
                raw_line = self.src[self.i:end]
                check = raw_line.lstrip("\t") if strip_tabs else raw_line
                if check.rstrip("\r") == delim:
                    self._bump(end - self.i)
                    if self.i < self.n:
                        self._bump()
                    break
                body.append(raw_line)
                self._bump(end - self.i)
                if self.i < self.n:
                    self._bump()
            self.tokens.append(Token("heredoc", delim,
                                     body="\n".join(body) + ("\n" if body else ""),
                                     line=self.line, quoted_delim=quoted))

    # ---------------------------------------------------------------- 단어
    def _read_word(self) -> Token:
        line, col = self.line, self.col
        start = self.i
        word = Word(line=line, col=col)
        buf: list[str] = []
        buf_quote: str | None = None

        def flush() -> None:
            nonlocal buf_quote
            if buf:
                word.pieces.append(Part("".join(buf), buf_quote or NONE))
                buf.clear()
            buf_quote = None

        def push_literal(text: str, quoted: str) -> None:
            nonlocal buf_quote
            if buf and buf_quote != quoted:
                flush()
            if not buf:
                buf_quote = quoted
            buf.append(text)

        def add_exp(exp: Expansion) -> None:
            flush()
            word.pieces.append(exp)

        while self.i < self.n:
            ch = self._peek()
            if ch in " \t\n":
                break
            if ch in "<>" and self._peek(1) == "(":
                start = self.i
                self._bump(2)
                inner = self._scan_balanced("(", ")")
                add_exp(Expansion("procsub", self.src[start:self.i], NONE, line, inner=inner))
                continue
            if self._match_operator() is not None:
                break
            if ch == "\\":
                if self._peek(1) == "\n":
                    self._bump(2)
                    continue
                self._bump()
                nxt = self._peek()
                if nxt:
                    self._bump()
                    push_literal(nxt, ESCAPE)
                continue
            if ch == "'":
                self._bump()
                body = []
                while self.i < self.n and self._peek() != "'":
                    body.append(self._bump())
                if self.i >= self.n:
                    raise LexError(f"{line}:{col} 닫히지 않은 작은따옴표")
                self._bump()
                push_literal("".join(body), SINGLE)
                continue
            if ch == '"':
                self._bump()
                self._read_double(word, push_literal, add_exp)
                continue
            if ch == "`":
                add_exp(self._read_backtick())
                continue
            if ch == "$":
                if self._read_dollar(word, push_literal, add_exp, flush):
                    continue
            push_literal(ch, NONE)
            self._bump()

        flush()
        word.raw = self.src[start:self.i]
        return Token("word", word.raw, word=word, line=line, col=col)

    def _read_double(self, word: Word, push_literal, add_exp) -> None:
        while self.i < self.n:
            ch = self._peek()
            if ch == '"':
                self._bump()
                return
            if ch == "\\":
                nxt = self._peek(1)
                if nxt in ("$", "`", '"', "\\"):
                    self._bump(2)
                    push_literal(nxt, DOUBLE)
                    continue
                if nxt == "\n":
                    self._bump(2)
                    continue
                push_literal("\\", DOUBLE)
                self._bump()
                continue
            if ch == "`":
                add_exp(self._read_backtick(quoted=DOUBLE))
                continue
            if ch == "$":
                if self._read_dollar(word, push_literal, add_exp, add_exp, forced=DOUBLE):
                    continue
            push_literal(ch, DOUBLE)
            self._bump()
        raise LexError(f"{self.line}:{self.col} 닫히지 않은 큰따옴표")

    def _read_backtick(self, quoted: str = NONE) -> Expansion:
        line = self.line
        self._bump()
        body = []
        while self.i < self.n and self._peek() != "`":
            if self._peek() == "\\" and self._peek(1) in ("`", "\\", "$"):
                self._bump()
                body.append(self._bump())
                continue
            body.append(self._bump())
        if self.i < self.n:
            self._bump()
        inner = "".join(body)
        return Expansion("backtick", "`" + inner + "`", quoted, line, inner=inner)

    def _read_dollar(self, word: Word, push_literal, add_exp, flush, forced: str | None = None) -> bool:
        """`$` 로 시작하는 것을 읽는다. 읽었으면 True."""
        line = self.line
        nxt = self._peek(1)
        if nxt == "":
            return False
        if nxt == "(":
            start = self.i
            self._bump(2)
            if self._peek() == "(":
                self._bump()
                inner = self._scan_balanced("(", ")")
                add_exp(Expansion("arith", self.src[start:self.i], forced or NONE, line, inner=inner))
                return True
            inner = self._scan_balanced("(", ")")
            add_exp(Expansion("cmdsub", self.src[start:self.i], forced or NONE, line, inner=inner))
            return True
        if nxt == "{":
            start = self.i
            self._bump(2)
            inner = self._scan_braced()
            name, op = _split_param(inner)
            add_exp(Expansion("param", self.src[start:self.i], forced or NONE, line, name=name, op=op))
            return True
        if nxt == "'" and forced is None:
            self._bump(2)
            body = []
            while self.i < self.n and self._peek() != "'":
                if self._peek() == "\\" and self._peek(1):
                    self._bump()
                    body.append(self._unescape_ansi(self._bump()))
                    continue
                body.append(self._bump())
            if self.i < self.n:
                self._bump()
            push_literal("".join(body), ANSI)
            return True
        if nxt == '"' and forced is None:
            self._bump()
            self._read_double(word, push_literal, add_exp)
            return True
        if nxt == "[":
            start = self.i
            self._bump(2)
            inner = self._scan_bracketed()
            add_exp(Expansion("arith", self.src[start:self.i], forced or NONE, line, inner=inner))
            return True
        if nxt in SPECIAL_PARAMS:
            start = self.i
            self._bump(2)
            add_exp(Expansion("param", self.src[start:self.i], forced or NONE, line, name=nxt))
            return True
        if nxt.isalpha() or nxt == "_":
            start = self.i
            self._bump()
            name = []
            while self.i < self.n and (self._peek().isalnum() or self._peek() == "_"):
                name.append(self._bump())
            add_exp(Expansion("param", self.src[start:self.i], forced or NONE, line,
                              name="".join(name)))
            return True
        return False

    @staticmethod
    def _unescape_ansi(ch: str) -> str:
        return {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", "'": "'"}.get(ch, "\\" + ch)

    def _scan_balanced(self, open_ch: str, close_ch: str) -> str:
        depth = 1
        body = []
        while self.i < self.n:
            ch = self._peek()
            if ch == "\\" and self._peek(1):
                self._bump()
                body.append(self._bump())
                continue
            if ch == "'":
                self._bump()
                body.append("'")
                while self.i < self.n and self._peek() != "'":
                    body.append(self._bump())
                if self.i < self.n:
                    self._bump()
                    body.append("'")
                continue
            if ch == '"':
                self._bump()
                body.append('"')
                while self.i < self.n and self._peek() != '"':
                    if self._peek() == "\\" and self._peek(1):
                        self._bump()
                        body.append(self._bump())
                        continue
                    body.append(self._bump())
                if self.i < self.n:
                    self._bump()
                    body.append('"')
                continue
            if ch == open_ch:
                depth += 1
                body.append(self._bump())
                continue
            if ch == close_ch:
                depth -= 1
                if depth == 0:
                    self._bump()
                    return "".join(body)
                body.append(self._bump())
                continue
            body.append(self._bump())
        raise LexError(f"{self.line}:{self.col} 닫히지 않은 {open_ch}...{close_ch}")

    def _scan_braced(self) -> str:
        depth = 1
        body = []
        while self.i < self.n:
            ch = self._peek()
            if ch == "\\" and self._peek(1):
                self._bump()
                body.append(self._bump())
                continue
            if ch == "'":
                self._bump()
                body.append("'")
                while self.i < self.n and self._peek() != "'":
                    body.append(self._bump())
                if self.i < self.n:
                    self._bump()
                    body.append("'")
                continue
            if ch == "{":
                depth += 1
                body.append(self._bump())
                continue
            if ch == "}":
                depth -= 1
                if depth == 0:
                    self._bump()
                    return "".join(body)
                body.append(self._bump())
                continue
            body.append(self._bump())
        raise LexError(f"{self.line}:{self.col} 닫히지 않은 ${{")

    def _scan_bracketed(self) -> str:
        body = []
        while self.i < self.n and self._peek() != "]":
            body.append(self._bump())
        if self.i < self.n:
            self._bump()
        return "".join(body)


def _split_param(inner: str) -> tuple[str, str]:
    """`${name:-default}` → ("name", ":-"). 이름이 없으면 ("", "")."""
    if not inner:
        return "", ""
    if inner[0] == "#" and len(inner) > 1:
        rest = inner[1:]
        for mark in (":-", ":=", ":?", ":+", "-", "=", "?", "+", "%", "#"):
            if mark in rest:
                return re.sub(r"\[[^\]]*\]$", "", rest.split(mark)[0]), "length"
        return re.sub(r"\[[^\]]*\]$", "", rest), "length"
    inner_name = re.sub(r"\[[^\]]*\]$", "", inner.split(":")[0].split("-")[0]) if inner else ""
    for index, ch in enumerate(inner):
        if ch in ":-=+?%#/^,":
            pair = inner[index:index + 2]
            if pair in (":-", ":=", ":+", ":?", "##", "%%", "//", "^^", ",,", "/#", "/%"):
                name = inner[:index]
                return re.sub(r"\[[^\]]*\]$", "", name), pair
            name = inner[:index]
            return re.sub(r"\[[^\]]*\]$", "", name), ch
    return inner_name, ""


def tokenize(src: str) -> list[Token]:
    return _Scanner(src).run()


def words_only(tokens: list[Token]) -> list[Word]:
    return [t.word for t in tokens if t.kind == "word" and t.word is not None]
