"""Reading errors — position is kept for every lexer/parser problem."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GraphQLError(Exception):
    """A lex/parse error with a stable code and a 1-based line/column."""

    code: str
    message: str
    line: int = 1
    col: int = 1
    index: int = 0

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"[{self.code}] {self.message} (줄 {self.line}, 열 {self.col})"

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "line": self.line, "col": self.col}


class LexError(GraphQLError):
    """Lexer failure."""


class ParseError(GraphQLError):
    """Parser failure."""
