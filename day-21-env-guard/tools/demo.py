#!/usr/bin/env python3
"""before → after 데모 (README 의 숫자는 이 스크립트 출력에서 가져온다)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from env_guard import report  # noqa: E402
from env_guard.audit import audit, compare  # noqa: E402
from env_guard.project import load_project  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
STORE = EXAMPLES / "store.json"


def main() -> int:
    before = audit(load_project(EXAMPLES / "before", store=STORE, env="production"))
    after = audit(load_project(EXAMPLES / "after", store=STORE, env="production"))
    print(report.render(before, limit=8, show_matrix=False))
    print()
    print(report.render_compare(compare(before, after)))
    print()
    print("after:", report.render(after))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
