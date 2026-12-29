"""proto-guard 오류."""

from __future__ import annotations


class ProtoGuardError(Exception):
    """기본 오류."""


class ParseError(ProtoGuardError):
    def __init__(self, message: str, line: int = 1, col: int = 1, file: str = ""):
        super().__init__(f"{file}:{line}:{col}: {message}" if file else f"{line}:{col}: {message}")
        self.message = message
        self.line = line
        self.col = col
        self.file = file
