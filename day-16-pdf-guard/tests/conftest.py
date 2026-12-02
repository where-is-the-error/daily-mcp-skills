"""테스트 도우미 — 예제 PDF 경로와, 글자 하나하나로 PageFacts 를 만드는 도구."""

from __future__ import annotations

from pathlib import Path

import pytest

from pdf_guard.model import Char, PageFacts

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"

LEAK = EXAMPLES / "contract-leak.pdf"
CLEAN = EXAMPLES / "contract-clean.pdf"
REPORT = EXAMPLES / "report-clean.pdf"
SCAN = EXAMPLES / "scan-only.pdf"
PLANTED = EXAMPLES / "planted-12.pdf"


@pytest.fixture(scope="session")
def examples() -> Path:
    return EXAMPLES


def line_facts(text: str, *, page: int = 1, size: float = 10.0, color: int = 0,
               top: float = 100.0) -> PageFacts:
    """한 줄짜리 PageFacts — 글자마다 6pt 폭의 상자를 준다 (정규식 시험용)."""
    chars = [
        Char(page, ch, (72 + index * 6, top, 78 + index * 6, top + size), size, color, "F0", 1)
        for index, ch in enumerate(text)
    ]
    return PageFacts(page, 595.28, 841.89, 0, chars)


def blank_facts() -> PageFacts:
    return PageFacts(1, 595.28, 841.89, 0)
