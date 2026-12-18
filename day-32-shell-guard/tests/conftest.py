"""테스트 공용 도구."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shell_guard.audit import audit, audit_file  # noqa: E402
from shell_guard.fix import fix  # noqa: E402
from shell_guard.parser import parse  # noqa: E402


@pytest.fixture()
def script():
    def build(source: str, values: dict[str, str] | None = None):
        return audit(source, values=values)
    return build


@pytest.fixture()
def parsed():
    return parse


@pytest.fixture()
def fixed():
    return fix


def hits(source: str, values: dict[str, str] | None = None) -> list[str]:
    return audit(source, values=values).rules_hit


def lines_of(source: str, rule: str) -> list[int]:
    return [finding.line for finding in audit(source).by_rule(rule)]
