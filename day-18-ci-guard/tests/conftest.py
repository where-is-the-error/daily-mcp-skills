"""테스트 도우미 — 워크플로 글자 하나로 Audit 까지.

여기 있는 YAML 은 전부 테스트용으로 지어낸 것이다. 실제 저장소·실제 토큰이 아니다
(토큰 모양도 가짜다: ghp_ 뒤는 x 다).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from ci_guard import rules as rulesmod  # noqa: E402
from ci_guard.audit import Audit, audit, audit_text  # noqa: E402
from ci_guard.model import Workflow  # noqa: E402
from ci_guard.parse import parse_text  # noqa: E402


def workflow(text: str, path: str = "test.yml", root: Path | None = None) -> Workflow:
    return parse_text(text, path, root=root)


def result(text: str, path: str = "test.yml", root: Path | None = None,
           **options) -> Audit:
    wf = workflow(text, path, root)
    return audit(wf, rulesmod.Options(**options))


def ids(audit: Audit) -> set[str]:
    return {finding.rule.id for finding in audit.findings}


def severities(audit: Audit, rule_id: str) -> list[str]:
    return [f.severity for f in audit.findings if f.rule.id == rule_id]


def finding(audit: Audit, rule_id: str):
    for item in audit.findings:
        if item.rule.id == rule_id:
            return item
    raise AssertionError(f"{rule_id} 가 걸리지 않았습니다: {sorted(ids(audit))}")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """저장소 흉내 — .github/workflows 와 action.yml 하나."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    action = tmp_path / "tools" / "hello"
    action.mkdir(parents=True)
    (action / "action.yml").write_text("name: hello\nruns:\n  using: composite\n  steps: []\n")
    return tmp_path
