"""공통 픽스처 — 실제 예제와 즉석 매니페스트."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k8s_guard.audit import audit, compare  # noqa: E402
from k8s_guard.loader import load_bundle  # noqa: E402

EXAMPLES = ROOT / "examples"
BEFORE = EXAMPLES / "before"
AFTER = EXAMPLES / "after"


@pytest.fixture(scope="session")
def before_bundle():
    return load_bundle(BEFORE)


@pytest.fixture(scope="session")
def after_bundle():
    return load_bundle(AFTER)


@pytest.fixture(scope="session")
def before_audit(before_bundle):
    return audit(before_bundle)


@pytest.fixture(scope="session")
def after_audit(after_bundle):
    return audit(after_bundle)


@pytest.fixture
def make_bundle(tmp_path):
    """{'app.yaml': '...'} → Bundle. 파일 이름 순서가 곧 문서 순서다."""
    counter = {"n": 0}

    def build(files: dict[str, str] | str, subdir: str = ""):
        counter["n"] += 1
        base = tmp_path / (subdir or f"case{counter['n']}")
        if isinstance(files, str):
            files = {"app.yaml": files}
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, bytes):
                path.write_bytes(text)
            else:
                path.write_text(text, encoding="utf-8")
        return load_bundle(base)

    return build


@pytest.fixture
def audit_of(make_bundle):
    def run(files, subdir: str = ""):
        return audit(make_bundle(files, subdir))
    return run


@pytest.fixture
def rules_of(audit_of):
    def run(files):
        return {finding.rule for finding in audit_of(files).findings}
    return run


@pytest.fixture
def compare_of(make_bundle):
    def run(before: dict[str, str], after: dict[str, str]):
        return compare(make_bundle(before, "before"), make_bundle(after, "after"))
    return run


DEPLOY_HEAD = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  namespace: app
spec:
  replicas: 1
  selector:
    matchLabels:
      app: web
  template:
    metadata:
      labels:
        app: web
    spec:
"""


def deployment(containers: str, extra: str = "", replicas: int = 1,
               selector: str = "app: web", labels: str = "app: web",
               strategy: str = "", name: str = "web") -> str:
    """테스트용 Deployment 한 개. containers/extra 는 YAML 조각(8칸 들여쓰기 기준)."""
    strategy_block = f"  strategy:\n{strategy}" if strategy else ""
    lines = [f"apiVersion: apps/v1",
             f"kind: Deployment",
             f"metadata:",
             f"  name: {name}",
             f"  namespace: app",
             f"spec:",
             f"  replicas: {replicas}"]
    if strategy_block:
        lines.append(strategy_block)
    lines += [f"  selector:",
              f"    matchLabels:",
              f"      {selector}",
              f"  template:",
              f"    metadata:",
              f"      labels:",
              f"        {labels}",
              f"    spec:"]
    if extra:
        lines.append(extra)
    lines.append("      containers:")
    lines.append(containers)
    return "\n".join(lines) + "\n"
