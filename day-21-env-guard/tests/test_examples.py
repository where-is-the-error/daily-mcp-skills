"""예제 before → after 가 문서에 적은 그대로인지."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import assert_no_secret_text
from env_guard import report
from env_guard.audit import audit, compare
from env_guard.project import load_project

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
SECRET = "sk_live_51H8xQ2abcdef"


def _audit(name: str):
    return audit(load_project(EXAMPLES / name, store=EXAMPLES / "store.json", env="production"))


def test_before_holds_with_blocks():
    result = _audit("before")
    assert result.verdict == "보류"
    assert result.counts["block"] == 22
    assert result.score < 20


def test_after_is_clean():
    result = _audit("after")
    assert result.verdict == "통과"
    assert result.score == 100
    assert result.findings == []


@pytest.mark.parametrize("rule", [
    "env-dump", "public-prefix-secret", "k8s-stringdata-plaintext", "compose-interpolation-undeclared",
    "required-at-import", "ci-echo-secret", "secret-in-configmap", "example-value-real-secret",
    "env-not-gitignored", "dotenv-duplicate-key",
])
def test_before_contains(rule):
    assert rule in {f.rule for f in _audit("before").findings}


def test_compare_numbers():
    diff = compare(_audit("before"), _audit("after"))
    assert diff["before"]["block"] == 22
    assert diff["after"]["block"] == 0
    assert diff["after"]["verdict"] == "통과"


def test_no_secret_in_any_report():
    result = _audit("before")
    assert_no_secret_text(report.render(result, limit=500), SECRET, "hunter2")
    assert_no_secret_text(report.render_json(result), SECRET, "hunter2")


def test_store_values_refused():
    result = audit(load_project(EXAMPLES / "before", store=EXAMPLES / "store-with-values.json"))
    assert "store-inventory-has-values" in {f.rule for f in result.findings}


def test_flat_layout_is_supported(tmp_path):
    root = tmp_path / "flat"
    root.mkdir()
    (root / ".env.example").write_text("A=1\n")
    result = audit(load_project(root))
    assert result.project.layers[0].kind == "example"
