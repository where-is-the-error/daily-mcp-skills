"""nginx 설정을 읽는 렉서·파서.

nginx 설정은 JSON 이 아니다. 같은 이름의 지시어가 문맥(context)마다 다른 뜻이고,
따옴표·이스케이프·변수(`$uri`, `${host}`)·`include` 가 섞인다. 여기서는 **문법만**
정확히 읽고, 뜻은 `model` 이 문맥별로 해석한다.

    config, errors = parse_text(text, "nginx.conf")
    config = load("examples/before/nginx.conf")     # include 전개까지

읽지 못한 줄은 버리지 않는다 — `errors` 에 파일·줄·열과 함께 남기고, 가능한 다음
지시어부터 계속 읽는다. 그래야 `nginx -t` 처럼 "어디가 왜 틀렸는지"를 여러 개 보여 줄 수 있다.

한계: nginx 는 `if` 안의 조건을 따로 파싱하지만 여기서는 한 덩어리 단어로 읽는다
(조건의 뜻은 규칙 검사에서 본다). `include` 의 상대 경로는 `prefix`(기본: 설정 파일이
있는 폴더) 기준으로 푼다 — nginx 기본값(`/etc/nginx`)과 다를 수 있다.
"""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass, field
from pathlib import Path

WORD, BLOCK_OPEN, BLOCK_CLOSE, SEMICOLON = "word", "{", "}", ";"

_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "'": "'", "\\": "\\",
            ";": ";", "{": "{", "}": "}", "#": "#", " ": " "}


@dataclass
class Token:
    value: str
    kind: str
    file: str
    line: int
    col: int
    quoted: bool = False
    offset: int = 0
    end: int = 0

    def __str__(self) -> str:  # pragma: no cover - 디버깅용
        return f"{self.value!r}@{self.file}:{self.line}"


@dataclass
class ParseError:
    file: str
    line: int
    col: int
    message: str
    kind: str = "syntax"

    def __str__(self) -> str:
        return f"{self.file}:{self.line}:{self.col}: {self.message}"


@dataclass
class Directive:
    name: str
    args: list[str] = field(default_factory=list)
    block: list["Directive"] | None = None
    file: str = ""
    line: int = 0
    col: int = 0
    order: int = 0

    @property
    def is_block(self) -> bool:
        return self.block is not None

    def first(self, name: str, default: str | None = None) -> str | None:
        for d in self.block or []:
            if d.name == name and d.args:
                return d.args[0]
        return default

    def all(self, name: str) -> list["Directive"]:
        return [d for d in (self.block or []) if d.name == name]

    def text(self) -> str:
        """지시어를 설정 파일에 다시 쓸 수 있는 한 줄로."""
        body = " ".join(_quote(a) for a in self.args)
        return f"{self.name} {body}".strip()

    def where(self) -> str:
        return f"{self.file}:{self.line}"


def _quote(arg: str) -> str:
    if not arg:
        return '""'
    if any(ch in arg for ch in " \t\n;{}#\"'"):
        return '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return arg


def lex(text: str, file: str = "nginx.conf") -> tuple[list[Token], list[ParseError]]:
    tokens: list[Token] = []
    errors: list[ParseError] = []
    i, line, col = 0, 1, 1
    n = len(text)
    if text.startswith("\ufeff"):
        i = 1

    def advance(ch: str) -> None:
        nonlocal line, col
        if ch == "\n":
            line += 1
            col = 1
        else:
            col += 1

    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            advance(ch)
            i += 1
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch in "{};":
            tokens.append(Token(ch, ch, file, line, col, offset=i, end=i + 1))
            advance(ch)
            i += 1
            continue
        start_line, start_col = line, col
        start_i = i
        value: list[str] = []
        quoted = False
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                nxt = text[i + 1]
                value.append(_ESCAPES.get(nxt, "\\" + nxt))
                advance(ch)
                advance(nxt)
                i += 2
                continue
            if ch in " \t\r\n" or ch in ";{}":
                break
            if ch == "#" and not value:
                break
            if ch == "$" and i + 1 < n and text[i + 1] == "{":
                # `${variable}` — 중괄호는 변수의 일부다
                value.append(ch)
                advance(ch)
                i += 1
                while i < n:
                    c = text[i]
                    value.append(c)
                    advance(c)
                    i += 1
                    if c == "}":
                        break
                continue
            if ch in "\"'":
                quoted = True
                quote = ch
                advance(ch)
                i += 1
                closed = False
                while i < n:
                    c = text[i]
                    if c == "\\" and i + 1 < n:
                        nxt = text[i + 1]
                        value.append(_ESCAPES.get(nxt, "\\" + nxt))
                        advance(c)
                        advance(nxt)
                        i += 2
                        continue
                    if c == quote:
                        closed = True
                        advance(c)
                        i += 1
                        break
                    value.append(c)
                    advance(c)
                    i += 1
                if not closed:
                    errors.append(ParseError(file, start_line, start_col, "따옴표가 닫히지 않았습니다"))
                continue
            value.append(ch)
            advance(ch)
            i += 1
        if value or quoted:
            tokens.append(Token("".join(value), WORD, file, start_line, start_col, quoted, start_i, i))
        elif i < n and text[i] == "#":
            while i < n and text[i] != "\n":
                i += 1
    return tokens, errors


def _clean_args(name: str, args: list[str]) -> list[str]:
    """`if ( $a = b )` 의 괄호를 떼어 낸다 — nginx 도 조건만 따로 읽는다."""
    if name == "if" and args:
        args = list(args)
        if args[0].startswith("("):
            args[0] = args[0][1:]
        if args and args[-1].endswith(")"):
            args[-1] = args[-1][:-1]
    return [arg for arg in args if arg != ""] if name == "if" else args


class _Parser:
    def __init__(self, tokens: list[Token], file: str, text: str = ""):
        self.tokens = tokens
        self.file = file
        self.text = text
        self.pos = 0
        self.errors: list[ParseError] = []
        self.order = 0

    def peek(self) -> Token | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def parse(self, in_block: bool = False, opened_at: Token | None = None) -> list[Directive]:
        out: list[Directive] = []
        words: list[Token] = []
        while True:
            token = self.peek()
            if token is None:
                if words:
                    self.errors.append(ParseError(words[0].file, words[0].line, words[0].col,
                                                  f"`{words[0].value}` 지시어가 `;` 로 끝나지 않았습니다"))
                if in_block and opened_at is not None:
                    self.errors.append(ParseError(opened_at.file, opened_at.line, opened_at.col,
                                                  "`{` 가 닫히지 않았습니다"))
                return out
            if token.kind == WORD:
                words.append(token)
                self.pos += 1
                continue
            if token.kind == SEMICOLON:
                self.pos += 1
                if not words:
                    self.errors.append(ParseError(token.file, token.line, token.col, "빈 지시어 `;`"))
                    continue
                self.order += 1
                out.append(Directive(words[0].value, _clean_args(words[0].value, [w.value for w in words[1:]]), None,
                                     words[0].file, words[0].line, words[0].col, self.order))
                words = []
                continue
            if token.kind == BLOCK_OPEN:
                self.pos += 1
                if not words:
                    self.errors.append(ParseError(token.file, token.line, token.col,
                                                  "이름 없는 블록 `{`"))
                    # 회복: 블록을 읽어 버린다
                    self.parse(True, token)
                    continue
                self.order += 1
                name_token = words[0]
                if name_token.value.endswith("_by_lua_block"):
                    # Lua 코드 블록은 nginx 문법이 아니다 — 중괄호 짝만 세고 원문 그대로 담는다
                    depth, close = 1, None
                    while depth > 0 and self.peek() is not None:
                        inner = self.tokens[self.pos]
                        self.pos += 1
                        if inner.kind == BLOCK_OPEN:
                            depth += 1
                        elif inner.kind == BLOCK_CLOSE:
                            depth -= 1
                            if depth == 0:
                                close = inner
                                break
                    raw = self.text[token.end:close.offset] if close is not None else ""
                    out.append(Directive(name_token.value, [w.value for w in words[1:]] + [raw],
                                         [], name_token.file, name_token.line, name_token.col, self.order))
                    words = []
                    continue
                block = self.parse(True, token)
                out.append(Directive(name_token.value, _clean_args(name_token.value, [w.value for w in words[1:]]), block,
                                     name_token.file, name_token.line, name_token.col, self.order))
                words = []
                continue
            if token.kind == BLOCK_CLOSE:
                self.pos += 1
                if words:
                    self.errors.append(ParseError(words[0].file, words[0].line, words[0].col,
                                                  f"`{words[0].value}` 지시어가 `;` 로 끝나지 않았습니다"))
                    words = []
                if in_block:
                    return out
                self.errors.append(ParseError(token.file, token.line, token.col,
                                              "짝이 없는 `}` 입니다"))
                continue


def parse_text(text: str, file: str = "nginx.conf") -> tuple[list[Directive], list[ParseError]]:
    tokens, errors = lex(text, file)
    parser = _Parser(tokens, file, text)
    tree = parser.parse()
    return tree, errors + parser.errors


@dataclass
class Include:
    pattern: str
    source: str
    line: int
    files: list[str] = field(default_factory=list)
    missing: bool = False


@dataclass
class ConfigFile:
    path: str
    text: str = ""
    directives: list[Directive] = field(default_factory=list)
    error: str = ""


@dataclass
class Loaded:
    """`load()` 의 결과 — 설정 트리와 읽은 파일·include·오류."""

    root: str
    prefix: str
    directives: list[Directive]
    files: list[ConfigFile] = field(default_factory=list)
    includes: list[Include] = field(default_factory=list)
    errors: list[ParseError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def paths(self) -> list[str]:
        return [f.path for f in self.files]

    def all_directives(self) -> list[Directive]:
        """include 로 펼쳐진 것까지 전부 — 중첩 블록 포함."""
        out: list[Directive] = []

        def walk(items: list[Directive]) -> None:
            for d in items:
                out.append(d)
                if d.block is not None:
                    walk(d.block)

        walk(self.directives)
        return out


def _read(path: Path) -> tuple[str, str]:
    try:
        return path.read_text(encoding="utf-8"), ""
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="latin-1"), ""
        except OSError as exc:  # pragma: no cover
            return "", str(exc)
    except OSError as exc:
        return "", str(exc)


def _expand(directives: list[Directive], prefix: Path, loaded: Loaded,
            stack: tuple[str, ...], depth: int) -> list[Directive]:
    if depth > 32:
        loaded.errors.append(ParseError(loaded.root, 0, 0, "include 깊이가 32를 넘습니다", "include"))
        return directives
    out: list[Directive] = []
    for d in directives:
        if d.name == "include" and d.block is None:
            if not d.args:
                loaded.errors.append(ParseError(d.file, d.line, d.col, "`include` 에 경로가 없습니다", "include"))
                continue
            pattern = d.args[0]
            base = Path(pattern)
            full = base if base.is_absolute() else prefix / base
            matches = sorted(glob.glob(str(full), recursive=False))
            record = Include(pattern, d.file, d.line, [], not matches)
            if not matches:
                record.missing = True
                loaded.includes.append(record)
                loaded.errors.append(ParseError(d.file, d.line, d.col,
                                                f"include 파일이 없습니다: {full}", "include"))
                continue
            expanded: list[Directive] = []
            for match in matches:
                path = Path(match)
                resolved = str(path.resolve())
                record.files.append(resolved)
                if resolved in stack:
                    loaded.errors.append(ParseError(d.file, d.line, d.col,
                                                    f"include 순환: {resolved}", "include"))
                    continue
                text, error = _read(path)
                if error:
                    loaded.errors.append(ParseError(d.file, d.line, d.col,
                                                    f"include 파일을 읽지 못했습니다: {error}", "include"))
                    continue
                tree, errors = parse_text(text, str(path))
                loaded.errors.extend(errors)
                loaded.files.append(ConfigFile(str(path), text, tree))
                expanded.extend(_expand(tree, prefix, loaded, stack + (resolved,), depth + 1))
            loaded.includes.append(record)
            out.extend(expanded)
            continue
        if d.block is not None:
            d.block = _expand(d.block, prefix, loaded, stack, depth)
        out.append(d)
    return out


def load(path: str | os.PathLike[str], prefix: str | os.PathLike[str] | None = None,
         follow_includes: bool = True) -> Loaded:
    root = Path(path)
    if not root.exists():
        raise FileNotFoundError(str(root))
    text, error = _read(root)
    tree, errors = parse_text(text, str(root))
    resolved_root = str(root.resolve())
    base = Path(prefix).resolve() if prefix else root.resolve().parent
    loaded = Loaded(str(root), str(base), [], [ConfigFile(str(root), text, tree, error)], [], list(errors))
    if error:
        loaded.errors.append(ParseError(str(root), 0, 0, f"설정 파일을 읽지 못했습니다: {error}"))
        return loaded
    if follow_includes:
        loaded.directives = _expand(tree, base, loaded, (resolved_root,), 0)
    else:
        loaded.directives = tree
    return loaded
