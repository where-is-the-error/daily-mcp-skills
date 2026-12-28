"""GraphQL lexer (June 2018 / October 2021 grammar, plus 2025 block-string rules).

Reads one source string into tokens with line, column and source offsets.
Commas are insignificant; comments are skipped; block strings are dedented by
the spec's ``BlockStringValue`` algorithm so descriptions compare cleanly.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import LexError

PUNCTUATORS = set("!$&():=@[]{|}")
NAME_START = set("_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
NAME_CONTINUE = NAME_START | set("0123456789")
DIGITS = set("0123456789")
HEX = set("0123456789abcdefABCDEF")
WS = set(" \t\n\r,")

SIMPLE_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


@dataclass
class Token:
    kind: str          # PUNCT · NAME · INT · FLOAT · STRING · EOF
    value: object      # punctuator text · name · int/float · string value
    raw: str
    start: int
    end: int
    line: int
    col: int
    block: bool = False

    def is_punct(self, text: str) -> bool:
        return self.kind == "PUNCT" and self.value == text

    def is_name(self, text: str | None = None) -> bool:
        return self.kind == "NAME" and (text is None or self.value == text)


def leading_ws_count(line: str) -> int:
    count = 0
    for ch in line:
        if ch in (" ", "\t"):
            count += 1
        else:
            break
    return count


def is_blank(line: str) -> bool:
    return all(ch in (" ", "\t") for ch in line)


def block_string_value(raw: str) -> str:
    """The spec's BlockStringValue(rawValue): dedent, then trim blank edges."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    common = None
    for line in lines[1:]:
        length = leading_ws_count(line)
        if length < len(line):
            if common is None or length < common:
                common = length
    if common:
        lines = [lines[0]] + [line[common:] for line in lines[1:]]
    while lines and is_blank(lines[0]):
        lines.pop(0)
    while lines and is_blank(lines[-1]):
        lines.pop()
    return "\n".join(lines)


class Lexer:
    def __init__(self, source: str):
        self.source = source
        self.length = len(source)
        self.index = 0
        self.line = 1
        self.col = 1

    # -- position helpers ---------------------------------------------------
    def _advance(self, count: int = 1) -> str:
        chunk = self.source[self.index:self.index + count]
        for ch in chunk:
            if ch == "\n":
                self.line += 1
                self.col = 1
            else:
                self.col += 1
        self.index += count
        return chunk

    def _error(self, code: str, message: str, index: int | None = None,
               line: int | None = None, col: int | None = None) -> LexError:
        return LexError(code=code, message=message,
                        line=self.line if line is None else line,
                        col=self.col if col is None else col,
                        index=self.index if index is None else index)

    def _skip_ignored(self) -> None:
        while self.index < self.length:
            ch = self.source[self.index]
            if ch == "\ufeff":
                self._advance(1)
                continue
            if ch in WS or ch == "\t":
                self._advance(1)
                continue
            if ch == "#":
                while self.index < self.length and self.source[self.index] not in ("\n", "\r"):
                    self._advance(1)
                continue
            break

    # -- main loop ----------------------------------------------------------
    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        while True:
            self._skip_ignored()
            if self.index >= self.length:
                tokens.append(Token("EOF", "", "", self.index, self.index, self.line, self.col))
                return tokens
            tokens.append(self._next_token())

    def _next_token(self) -> Token:
        start = self.index
        line, col = self.line, self.col
        ch = self.source[self.index]

        if ch == ".":
            if self.source[self.index:self.index + 3] == "...":
                self._advance(3)
                return Token("PUNCT", "...", "...", start, self.index, line, col)
            raise self._error("invalid_character", "'.' 는 '...' 로만 나옵니다", start, line, col)

        if ch in PUNCTUATORS:
            self._advance(1)
            return Token("PUNCT", ch, ch, start, self.index, line, col)

        if ch == '"':
            return self._read_string(start, line, col)

        if ch == "-" or ch in DIGITS:
            return self._read_number(start, line, col)

        if ch in NAME_START:
            return self._read_name(start, line, col)

        raise self._error("invalid_character", f"허용되지 않는 문자: {ch!r}", start, line, col)

    def _read_name(self, start: int, line: int, col: int) -> Token:
        self._advance(1)
        while self.index < self.length and self.source[self.index] in NAME_CONTINUE:
            self._advance(1)
        raw = self.source[start:self.index]
        return Token("NAME", raw, raw, start, self.index, line, col)

    def _read_number(self, start: int, line: int, col: int) -> Token:
        is_float = False
        if self.source[self.index] == "-":
            self._advance(1)
            if self.index >= self.length or self.source[self.index] not in DIGITS:
                raise self._error("invalid_number", "'-' 뒤에는 숫자가 와야 합니다", start, line, col)
        if self.source[self.index] == "0":
            self._advance(1)
            if self.index < self.length and self.source[self.index] in DIGITS:
                raise self._error("invalid_number", "숫자는 0 으로 시작할 수 없습니다 (01 금지)", start, line, col)
        else:
            while self.index < self.length and self.source[self.index] in DIGITS:
                self._advance(1)
        if self.index < self.length and self.source[self.index] == ".":
            is_float = True
            self._advance(1)
            if self.index >= self.length or self.source[self.index] not in DIGITS:
                raise self._error("invalid_number", "소수점 뒤에는 숫자가 와야 합니다", start, line, col)
            while self.index < self.length and self.source[self.index] in DIGITS:
                self._advance(1)
        if self.index < self.length and self.source[self.index] in ("e", "E"):
            is_float = True
            self._advance(1)
            if self.index < self.length and self.source[self.index] in ("+", "-"):
                self._advance(1)
            if self.index >= self.length or self.source[self.index] not in DIGITS:
                raise self._error("invalid_number", "지수 뒤에는 숫자가 와야 합니다", start, line, col)
            while self.index < self.length and self.source[self.index] in DIGITS:
                self._advance(1)
        if self.index < self.length:
            nxt = self.source[self.index]
            if nxt == "." or nxt in DIGITS or nxt in NAME_START:
                raise self._error("invalid_number", f"숫자 바로 뒤에 {nxt!r} 가 올 수 없습니다", start, line, col)
        raw = self.source[start:self.index]
        try:
            value = float(raw) if is_float else int(raw)
        except ValueError:  # pragma: no cover - guarded above
            raise self._error("invalid_number", f"숫자를 읽지 못했습니다: {raw}", start, line, col)
        return Token("FLOAT" if is_float else "INT", value, raw, start, self.index, line, col)

    def _read_string(self, start: int, line: int, col: int) -> Token:
        if self.source[self.index:self.index + 3] == '"""':
            return self._read_block_string(start, line, col)
        self._advance(1)  # opening quote
        chars: list[str] = []
        while True:
            if self.index >= self.length:
                raise self._error("unterminated_string", "문자열이 닫히지 않았습니다", start, line, col)
            ch = self.source[self.index]
            if ch == "\n" or ch == "\r":
                raise self._error("unterminated_string", "문자열 안에 줄바꿈이 있습니다", start, line, col)
            if ch == '"':
                self._advance(1)
                break
            if ch == "\\":
                chars.append(self._read_escape(start, line, col))
                continue
            if ord(ch) < 0x20 and ch != "\t":
                raise self._error("invalid_character", f"문자열에 제어 문자 0x{ord(ch):02x}", start, line, col)
            chars.append(self._advance(1))
        raw = self.source[start:self.index]
        return Token("STRING", "".join(chars), raw, start, self.index, line, col)

    def _read_escape(self, str_start: int, str_line: int, str_col: int) -> str:
        esc_line, esc_col = self.line, self.col
        self._advance(1)  # backslash
        if self.index >= self.length:
            raise self._error("unterminated_string", "이스케이프가 문자열 밖에서 끝났습니다", str_start, str_line, str_col)
        ch = self.source[self.index]
        if ch in SIMPLE_ESCAPES:
            self._advance(1)
            return SIMPLE_ESCAPES[ch]
        if ch == "u":
            self._advance(1)
            if self.index < self.length and self.source[self.index] == "{":
                self._advance(1)
                digits = ""
                while self.index < self.length and self.source[self.index] in HEX:
                    digits += self._advance(1)
                if self.index >= self.length or self.source[self.index] != "}" or not (1 <= len(digits) <= 6):
                    raise self._error("invalid_escape", "\\u{...} 이스케이프가 잘못되었습니다", self.index, esc_line, esc_col)
                self._advance(1)
                codepoint = int(digits, 16)
                if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                    raise self._error("invalid_escape", f"잘못된 유니코드 코드 포인트: {codepoint:x}", self.index, esc_line, esc_col)
                return chr(codepoint)
            digits = self.source[self.index:self.index + 4]
            if len(digits) != 4 or any(c not in HEX for c in digits):
                raise self._error("invalid_escape", "\\u 에는 16진수 4자리가 와야 합니다", self.index, esc_line, esc_col)
            self._advance(4)
            code = int(digits, 16)
            if 0xD800 <= code <= 0xDBFF:
                # surrogate pair: expect a following \uXXXX low surrogate
                if self.source[self.index:self.index + 2] == "\\u":
                    low_digits = self.source[self.index + 2:self.index + 6]
                    if len(low_digits) == 4 and all(c in HEX for c in low_digits):
                        low = int(low_digits, 16)
                        if 0xDC00 <= low <= 0xDFFF:
                            self._advance(6)
                            combined = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                            return chr(combined)
                raise self._error("invalid_escape", "짝 없는 상위 서로게이트입니다", self.index, esc_line, esc_col)
            if 0xDC00 <= code <= 0xDFFF:
                raise self._error("invalid_escape", "짝 없는 하위 서로게이트입니다", self.index, esc_line, esc_col)
            return chr(code)
        raise self._error("invalid_escape", f"모르는 이스케이프: \\{ch}", self.index, esc_line, esc_col)

    def _read_block_string(self, start: int, line: int, col: int) -> Token:
        self._advance(3)
        chunks: list[str] = []
        while True:
            if self.index >= self.length:
                raise self._error("unterminated_block_string", '""" 문자열이 닫히지 않았습니다', start, line, col)
            if self.source[self.index:self.index + 4] == '\\"""':
                chunks.append('"""')
                self._advance(4)
                continue
            if self.source[self.index:self.index + 3] == '"""':
                self._advance(3)
                break
            ch = self.source[self.index]
            if ord(ch) < 0x20 and ch not in ("\t", "\n", "\r"):
                raise self._error("invalid_character", f"블록 문자열에 제어 문자 0x{ord(ch):02x}", self.index, self.line, self.col)
            chunks.append(self._advance(1))
        raw = self.source[start:self.index]
        return Token("STRING", block_string_value("".join(chunks)), raw, start, self.index, line, col, block=True)


def tokenize(source: str) -> list[Token]:
    return Lexer(source).tokenize()
