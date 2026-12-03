"""ci-guard — 워크플로를 올리기 전에, 이 워크플로가 무엇을 할 수 있는지 잰다.

공개된 두 자료에서 설계만 가져왔다(코드는 복사하지 않았다).
  · github/awesome-copilot 의 GitHub Actions CI/CD 지침 (MIT)
  · zizmorcore/zizmor 의 감사 규칙 목록 (MIT)
자세한 출처·라이선스·무엇을 가져왔는지는 README.md 에 적혀 있다.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .model import Job, Step, Workflow, WorkflowError  # noqa: E402,F401
from .audit import Audit, audit, scan_paths  # noqa: E402,F401

__all__ = ["Job", "Step", "Workflow", "WorkflowError", "Audit", "audit", "scan_paths", "__version__"]
