"""테스트 공용 설정 — tests/testkit.py 를 import 경로에 둔다."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for folder in (ROOT, TESTS):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import testkit  # noqa: E402


@pytest.fixture(scope="session")
def kit():
    return testkit
