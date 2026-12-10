"""공통 픽스처 — 실제 예제와 즉석 카탈로그."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from i18n_guard.audit import audit  # noqa: E402
from i18n_guard.loader import load_catalog  # noqa: E402

EXAMPLES = ROOT / "examples"
BROKEN = EXAMPLES / "broken"
FIXED = EXAMPLES / "fixed"
GLOSSARY = EXAMPLES / "glossary.json"
BUDGETS = EXAMPLES / "budgets.json"


@pytest.fixture(scope="session")
def broken_catalog():
    return load_catalog(BROKEN, glossary=str(GLOSSARY), budgets=str(BUDGETS))


@pytest.fixture(scope="session")
def fixed_catalog():
    return load_catalog(FIXED, glossary=str(GLOSSARY), budgets=str(BUDGETS))


@pytest.fixture(scope="session")
def broken_audit(broken_catalog):
    return audit(broken_catalog)


@pytest.fixture(scope="session")
def fixed_audit(fixed_catalog):
    return audit(fixed_catalog)


@pytest.fixture
def make_catalog(tmp_path):
    """{'messages/en.json': '...', 'po/ko.po': '...'} → 카탈로그."""
    counter = {"n": 0}

    def build(files: dict[str, str], source: str = "en", subdir: str = ""):
        counter["n"] += 1
        base = tmp_path / (subdir or f"case{counter['n']}")
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, bytes):
                path.write_bytes(text)
            else:
                path.write_text(text, encoding="utf-8")
        return load_catalog(base, source=source)

    return build


@pytest.fixture
def glossary():
    return {
        "terms": [
            {"term": "note", "translations": {"ko": ["노트"], "de": ["Notiz"]},
             "forbidden": {"ko": ["메모"], "de": ["Anmerkung"]}, "severity": "block"},
            {"term": "Mochi", "do_not_translate": True, "severity": "block"},
        ]
    }


def dump(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def po_file(locale: str, entries: list[str], plural_forms: str = "") -> str:
    header = ("msgid \"\"\nmsgstr \"\"\n"
              "\"Project-Id-Version: test\\n\"\n"
              f"\"Language: {locale}\\n\"\n"
              "\"Content-Type: text/plain; charset=UTF-8\\n\"\n")
    if plural_forms:
        header += f"\"Plural-Forms: {plural_forms}\\n\"\n"
    return header + "\n" + "\n".join(entries) + "\n"
