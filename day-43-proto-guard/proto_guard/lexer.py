"""프로토 .proto 렉서 — 주석·문자열·숫자를 토큰으로 나눈다.

외부 파서를 쓰지 않는다. 토큰마다 줄·열과 원문 오프셋을 남겨 두어,
나중에 줄 번호로 지적하고 자동 수정도 원문을 직접 고칠 수 있게 한다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import ParseError

SYMBOLS = set("{}[]()<>=,;.:+-/")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"',
           "a": "\a", "b": "\b", "f": "\f", "v": "\v", "?": "?", "0": "\0"}


@dataclass
class Token:
    kind: str      # "ident" | "int" | "float" | "string" | "sym" | "eof"
    value: object
    line: int
    col: int
    start: int
    end: int
    raw: str = ""

    def is_sym(self, value: str) -> bool:
        return self.kind == "sym" and self.value == value

    def is_ident(self, value: str | None = None) -> bool:
        return self.kind == "ident" and (value is None or self.value == value)


@dataclass
class Comment:
    text: str
    line: int
    end_line: int


def _decode_string(raw_body: str, line: int, col: int) -> str:
    out: list[str] = []
    i = 0
    n = len(raw_body)
    while i < n:
        ch = raw_body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            raise ParseError("문자열 이스케이프가 끝나지 않음", line, col)
        esc = raw_body[i]
        if esc in ESCAPES:
            out.append(ESCAPES[esc])
            i += 1
        elif esc == "x" and i + 2 < n:
            try:
                out.append(chr(int(raw_body[i + 1:i + 3], 16)))
            except ValueError:
                raise ParseError(f"잘못된 \\x 이스케이프: {raw_body[i:i + 3]!r}", line, col)
            i += 3
        elif esc in "01234567":
            j = i
            while j < n and j < i + 3 and raw_body[j] in "01234567":
                j += 1
            out.append(chr(int(raw_body[i:j], 8)))
            i = j
        elif esc == "u" and i + 4 < n:
            try:
                out.append(chr(int(raw_body[i + 1:i + 5], 16)))
            except ValueError:
                raise ParseError("잘못된 \\u 이스케이프", line, col)
            i += 5
        elif esc == "U" and i + 8 < n:
            try:
                out.append(chr(int(raw_body[i + 1:i + 9], 16)))
            except ValueError:
                raise ParseError("잘못된 \\U 이스케이프", line, col)
            i += 9
        else:
            out.append(esc)
            i += 1
    return "".join(out)


def tokenize(source: str, file: str = "") -> tuple[list[Token], list[Comment]]:
    tokens: list[Token] = []
    comments: list[Comment] = []
    i = 0
    n = len(source)
    line = 1
    col = 1

    def advance(count: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(count):
            if i < n and source[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = source[i]
        if ch in " \t\r\n\f\v":
            advance()
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            start_line, start_col, start_i = line, col, i
            j = source.find("\n", i)
            if j == -1:
                j = n
            text = source[i + 2:j]
            comments.append(Comment(text.strip(), start_line, start_line))
            advance(j - i)
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col, start_i = line, col, i
            j = source.find("*/", i + 2)
            if j == -1:
                raise ParseError("닫히지 않은 /* 주석", file=file, line=line, col=col)
            body = source[i + 2:j]
            end_line = start_line + body.count("\n")
            lines = [ln.strip().lstrip("*").strip() for ln in body.splitlines()]
            comments.append(Comment(" ".join(x for x in lines if x).strip(), start_line, end_line))
            advance(j + 2 - i)
            continue
        if ch in "'\"":
            quote = ch
            start_line, start_col, start_i = line, col, i
            advance()
            body_chars: list[str] = []
            while True:
                if i >= n or source[i] == "\n":
                    raise ParseError("닫히지 않은 문자열", file=file, line=start_line, col=start_col)
                c = source[i]
                if c == "\\":
                    body_chars.append(c)
                    advance()
                    if i < n:
                        body_chars.append(source[i])
                        advance()
                    continue
                if c == quote:
                    advance()
                    break
                body_chars.append(c)
                advance()
            raw = source[start_i:i]
            decoded = _decode_string("".join(body_chars), start_line, start_col)
            tokens.append(Token("string", decoded, start_line, start_col, start_i, i, raw))
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            start_line, start_col, start_i = line, col, i
            if ch == "0" and i + 1 < n and source[i + 1] in "xX":
                advance(2)
                while i < n and source[i] in "0123456789abcdefABCDEF":
                    advance()
                raw = source[start_i:i]
                if len(raw) <= 2:
                    raise ParseError("잘못된 16진수", file=file, line=start_line, col=start_col)
                tokens.append(Token("int", int(raw, 16), start_line, start_col, start_i, i, raw))
                continue
            is_float = False
            while i < n and source[i].isdigit():
                advance()
            if i < n and source[i] == ".":
                is_float = True
                advance()
                while i < n and source[i].isdigit():
                    advance()
            if i < n and source[i] in "eE":
                is_float = True
                advance()
                if i < n and source[i] in "+-":
                    advance()
                if i >= n or not source[i].isdigit():
                    raise ParseError("잘못된 지수 표기", file=file, line=start_line, col=start_col)
                while i < n and source[i].isdigit():
                    advance()
            raw = source[start_i:i]
            if is_float:
                tokens.append(Token("float", float(raw), start_line, start_col, start_i, i, raw))
            else:
                # 0 으로 시작하고 8진 숫자만 있으면 8진 (protobuf 정수 문법)
                if len(raw) > 1 and raw[0] == "0" and all(c in "01234567" for c in raw):
                    tokens.append(Token("int", int(raw, 8), start_line, start_col, start_i, i, raw))
                else:
                    tokens.append(Token("int", int(raw, 10), start_line, start_col, start_i, i, raw))
            continue
        if ch.isalpha() or ch == "_":
            start_line, start_col, start_i = line, col, i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                advance()
            raw = source[start_i:i]
            tokens.append(Token("ident", raw, start_line, start_col, start_i, i, raw))
            continue
        if ch in SYMBOLS:
            tokens.append(Token("sym", ch, line, col, i, i + 1, ch))
            advance()
            continue
        raise ParseError(f"알 수 없는 문자 {ch!r}", file=file, line=line, col=col)

    tokens.append(Token("eof", None, line, col, n, n, ""))
    return tokens, comments


def leading_comment(comments: list[Comment], line: int) -> str:
    """선언 줄 바로 위에서 끝나는 주석 블록을 찾는다 (빈 줄이 있으면 없음)."""
    best = None
    for comment in comments:
        if comment.end_line == line - 1:
            best = comment
    return best.text if best else ""
