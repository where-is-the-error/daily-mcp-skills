"""워크플로 한 파일의 사실 — 트리거·권한·잡·단계를 한 자리에 모은다.

여기서는 판정하지 않는다. '무엇이 적혀 있는지'만 모으고, 판정은 rules.py 가,
점수는 audit.py 가, 고치기는 fix.py 가 맡는다. 그래서 이 파일은 입력을 읽기만 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class WorkflowError(ValueError):
    """워크플로로 읽을 수 없을 때 — 이유를 그대로 보고한다."""


PR_TRIGGERS = {"pull_request", "pull_request_target", "pull_request_review",
               "pull_request_review_comment"}
UNTRUSTED_TRIGGERS = {"pull_request", "pull_request_target", "issue_comment",
                      "issues", "workflow_run", "repository_dispatch",
                      "pull_request_review", "pull_request_review_comment",
                      "discussion", "discussion_comment"}


@dataclass
class Step:
    index: int
    name: str = ""
    uses: str = ""
    run: str = ""
    with_: dict[str, Any] = field(default_factory=dict)
    env: dict[str, Any] = field(default_factory=dict)
    id: str = ""
    if_: str = ""
    shell: str = ""
    working_directory: str = ""
    continue_on_error: bool = False
    line: int = 0
    run_line: int = 0

    @property
    def label(self) -> str:
        return self.name or self.uses or (self.run.strip().splitlines() or [""])[0][:40] or f"steps[{self.index}]"


@dataclass
class Job:
    id: str
    name: str = ""
    runs_on: list[str] = field(default_factory=list)
    permissions: dict[str, str] | str | None = None
    steps: list[Step] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    env: dict[str, Any] = field(default_factory=dict)
    if_: str = ""
    secrets: Any = None          # 재사용 워크플로 호출의 secrets: (inherit 포함)
    uses: str = ""               # 재사용 워크플로 호출이면 .github/workflows/…@ref
    with_: dict[str, Any] = field(default_factory=dict)
    timeout_minutes: int | None = None
    strategy: dict[str, Any] = field(default_factory=dict)
    concurrency: Any = None
    line: int = 0
    uses_line: int = 0

    @property
    def is_call(self) -> bool:
        """재사용 워크플로를 부르는 잡인가 (steps 대신 uses)."""
        return bool(self.uses)


@dataclass
class Workflow:
    path: str
    text: str = ""
    name: str = ""
    triggers: dict[str, Any] = field(default_factory=dict)
    permissions: dict[str, str] | str | None = None
    env: dict[str, Any] = field(default_factory=dict)
    concurrency: Any = None
    defaults: dict[str, Any] = field(default_factory=dict)
    jobs: dict[str, Job] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    dup_keys: list[tuple[str, str, int]] = field(default_factory=list)
    lines: dict[str, int] = field(default_factory=dict)
    key_lines: dict[str, int] = field(default_factory=dict)
    documents: int = 1
    parse_error: str = ""
    root: Path | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    # ── 읽기 편한 파생값 ─────────────────────────────────────────────
    @property
    def events(self) -> set[str]:
        return set(self.triggers)

    @property
    def has_untrusted_trigger(self) -> bool:
        return bool(self.events & UNTRUSTED_TRIGGERS)

    @property
    def has_pr_trigger(self) -> bool:
        return bool(self.events & PR_TRIGGERS)

    @property
    def steps(self) -> list[tuple[Job, Step]]:
        return [(job, step) for job in self.jobs.values() for step in job.steps]

    def filename(self) -> str:
        return Path(self.path).name or self.path

    def trigger_label(self) -> str:
        if not self.triggers:
            return "트리거 없음"
        names = list(self.triggers)
        return ", ".join(names[:4]) + (" 외" if len(names) > 4 else "")

    def scope_permissions(self) -> dict[str, str]:
        """워크플로 수준에서 실제로 적용되는 권한 (문자열이면 펴서)."""
        if isinstance(self.permissions, dict):
            return {str(k): str(v) for k, v in self.permissions.items()}
        return {}

    def effective_permissions(self, job: Job) -> dict[str, str] | str | None:
        return job.permissions if job.permissions is not None else self.permissions

    def all_strings(self):
        """잡·단계·트리거에 적힌 모든 글자 값 — (경로, 글자) 쌍."""
        def walk(value, path: str):
            if isinstance(value, str):
                yield path, value
            elif isinstance(value, dict):
                for k, v in value.items():
                    yield from walk(v, f"{path}.{k}" if path else str(k))
            elif isinstance(value, list):
                for i, v in enumerate(value):
                    yield from walk(v, f"{path}[{i}]")

        yield from walk(self.triggers, "on")
        yield from walk(self.env, "env")
        for job in self.jobs.values():
            base = f"jobs.{job.id}"
            yield from walk(job.env, f"{base}.env")
            yield from walk(job.with_, f"{base}.with")
            yield from walk(job.secrets, f"{base}.secrets")
            for step in job.steps:
                stem = f"{base}.steps[{step.index}]"
                yield from walk(step.env, f"{stem}.env")
                yield from walk(step.with_, f"{stem}.with")
                if step.run:
                    yield f"{stem}.run", step.run
                if step.if_:
                    yield f"{stem}.if", step.if_

    def secret_refs(self) -> list[tuple[str, str]]:
        """`secrets.NAME` 이 적힌 곳 — (경로, 이름)."""
        found: list[tuple[str, str]] = []
        pattern = re.compile(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)")
        for path, text in self.all_strings():
            for match in pattern.finditer(text):
                found.append((path, match.group(1)))
        return found

    def line_of(self, key: str, default: int = 1) -> int:
        return self.key_lines.get(key) or self.lines.get(key) or default
