"""공통 픽스처."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from index_guard.loader import load_site  # noqa: E402
from index_guard.vocab import load_vocab  # noqa: E402

BEFORE = ROOT / "examples" / "before"
AFTER = ROOT / "examples" / "after"
NOW = datetime(2026, 12, 9, 1, 30, tzinfo=timezone.utc)  # 2026-12-09 10:30 KST


@pytest.fixture(scope="session")
def vocab():
    return load_vocab()


@pytest.fixture(scope="session")
def before_site():
    return load_site(BEFORE)


@pytest.fixture(scope="session")
def after_site():
    return load_site(AFTER)


@pytest.fixture
def site_factory(tmp_path):
    """폴더를 그 자리에서 만든다 — {'robots.txt': ..., 'sitemap.xml': ..., 'pages/x.html': ...}."""
    from index_guard.loader import load_site as _load

    def build(files: dict[str, str], host: str | None = "blog.example.com"):
        for rel, text in files.items():
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return _load(tmp_path, host=host)

    build.root = tmp_path
    return build
