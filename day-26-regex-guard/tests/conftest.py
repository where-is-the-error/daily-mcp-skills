"""공통 픽스처 — 실제 예제 묶음과 즉석 패턴."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from regex_guard import audit as auditmod, model  # noqa: E402

EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before"
AFTER = EXAMPLES / "after"


@pytest.fixture(scope="session")
def before_ruleset():
    return model.load(BEFORE)


@pytest.fixture(scope="session")
def after_ruleset():
    return model.load(AFTER)


@pytest.fixture(scope="session")
def before_static(before_ruleset):
    return auditmod.audit(before_ruleset, measure_mode="none")


@pytest.fixture(scope="session")
def after_static(after_ruleset):
    return auditmod.audit(after_ruleset, measure_mode="none")


def unit(pattern: str, where: str = "search", name: str = "t") -> model.PatternUnit:
    return model.PatternUnit(name=name, pattern=pattern, where=where)
