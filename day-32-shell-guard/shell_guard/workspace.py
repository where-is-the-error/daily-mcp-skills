"""한 번 열어 둔 스크립트를 세션에 담아 두는 곳.

경로는 `SHELL_GUARD_DIR` 안으로 제한할 수 있다. 파일은 **읽기만** 하고, 고친
결과는 `write_fixed_script` 가 새 파일로 쓴다.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import report
from .audit import Audit, audit
from .fix import Comparison, FixResult, compare, fix


class Workspace:
    def __init__(self) -> None:
        self.source: str = ""
        self.path: str = ""
        self.values: dict[str, str] = {}
        self._audit: Audit | None = None
        self._fix: FixResult | None = None
        self.other: Audit | None = None

    # ------------------------------------------------------------ 열기
    def open_text(self, source: str, path: str = "") -> Audit:
        self.source = source
        self.path = path
        self._audit = None
        self._fix = None
        return self.audit

    def open_file(self, path: str) -> Audit:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        return self.open_text(text, path)

    @property
    def audit(self) -> Audit:
        if self._audit is None:
            if not self.source:
                raise ValueError("먼저 스크립트를 엽니다 (open_script)")
            self._audit = audit(self.source, self.path, self.values)
        return self._audit

    # ------------------------------------------------------------ 값
    def set_values(self, values: dict[str, str]) -> None:
        self.values = dict(values)
        self._audit = None

    def set_values_json(self, text: str) -> None:
        if not text.strip():
            self.values = {}
        else:
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("값은 {이름: 값} 형태의 JSON 이어야 합니다")
            self.values = {str(k): str(v) for k, v in parsed.items()}
        self._audit = None

    # ------------------------------------------------------------ 보기
    def summary(self) -> str:
        return report.summary(self.audit)

    def argv(self) -> str:
        return report.argv_report(self.audit, self.values)

    def findings(self, areas: list[str] | None = None, limit: int = 6) -> str:
        return report.findings(self.audit, areas, limit)

    # ------------------------------------------------------------ 고치기
    @property
    def prepared(self) -> FixResult:
        if self._fix is None:
            self._fix = fix(self.source, self.path, self.values)
        return self._fix

    def write_fixed(self, output: str) -> Path:
        result = self.prepared
        target = Path(output).expanduser().resolve()
        if self.path:
            original = Path(self.path).expanduser().resolve()
            if target == original:
                raise ValueError("원본을 덮어쓰지 않습니다 — 다른 이름을 주세요")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(result.fixed, encoding="utf-8")
        target.chmod(0o755)
        return target

    def compare_with(self, path: str) -> Comparison:
        other_source = Path(path).read_text(encoding="utf-8", errors="replace")
        other = audit(other_source, path, self.values)
        self.other = other
        rewritten = [change.before for change in self.prepared.changes] if self._fix else []
        return compare(self.audit, other, self.source, other_source, rewritten)
