"""sbom-guard 오류."""

from __future__ import annotations


class SbomGuardError(Exception):
    """기본 오류."""


class PurlError(SbomGuardError):
    """Package URL 문법 오류 — kind 로 어느 규칙에 걸리는지 나눈다."""

    def __init__(self, message: str, kind: str = "syntax"):
        super().__init__(message)
        self.message = message
        self.kind = kind  # syntax · encoding · subpath · name · type · qualifier


class LicenseExpressionError(SbomGuardError):
    """SPDX 라이선스 식 오류."""

    def __init__(self, message: str, kind: str = "syntax"):
        super().__init__(message)
        self.message = message
        self.kind = kind
