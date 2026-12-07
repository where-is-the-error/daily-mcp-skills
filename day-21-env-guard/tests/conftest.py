"""테스트 도우미.

여기 나오는 키·토큰은 전부 지어낸 것이다 (접두사 뒤는 x, 호스트는 example.com).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from env_guard import keys as K
from env_guard.audit import audit
from env_guard.dotenv import parse_dotenv
from env_guard.project import load_project

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def build(tmp_path: Path, files: dict[str, str], git: bool = False) -> Path:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    if git:
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def run(tmp_path: Path, files: dict[str, str], store: dict | None = None,
        env: str | None = None, git: bool = False):
    root = build(tmp_path, files, git=git)
    store_path = None
    if store is not None:
        store_path = tmp_path / "store.json"
        store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
    return audit(load_project(root, store=store_path, env=env))


def hits(result) -> set[str]:
    return {f.rule for f in result.findings}


def findings(result, rule: str):
    return [f for f in result.findings if f.rule == rule]


def env(text: str, path: str = ".env.example", kind: str | None = None):
    return parse_dotenv(text, path, kind)


@pytest.fixture
def example_before():
    return audit(load_project(EXAMPLES / "before", store=EXAMPLES / "store.json", env="production"))


@pytest.fixture
def example_after():
    return audit(load_project(EXAMPLES / "after", store=EXAMPLES / "store.json", env="production"))


def assert_no_secret_text(text: str, *secrets: str) -> None:
    for s in secrets:
        assert s not in text, f"비밀이 보고서에 나왔습니다: {s}"
