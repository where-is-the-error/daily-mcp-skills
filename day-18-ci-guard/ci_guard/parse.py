"""YAML 값 → 워크플로 구조.

여기서 하는 일은 '펴기'뿐이다. 트리거를 사전으로, 잡을 Job 으로, 단계를 Step 으로.
이상한 값(문자열이어야 하는 자리에 사전)을 만나면 고치지 않고 note 에 적는다 —
조용히 고치면 리포트가 원본과 달라진다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import yamlload
from .model import Job, Step, Workflow, WorkflowError

KNOWN_EVENTS = {
    "branch_protection_rule", "check_run", "check_suite", "create", "delete",
    "deployment", "deployment_status", "discussion", "discussion_comment",
    "fork", "gollum", "issue_comment", "issues", "label", "merge_group",
    "milestone", "page_build", "project", "project_card", "project_column",
    "public", "pull_request", "pull_request_comment", "pull_request_review",
    "pull_request_review_comment", "pull_request_target", "push",
    "registry_package", "release", "repository_dispatch", "schedule", "status",
    "watch", "workflow_call", "workflow_dispatch", "workflow_run",
}


def _as_mapping(value: Any, where: str, notes: list[str]) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    notes.append(f"{where} 가 사전이 아니라 {type(value).__name__} — 빈 값으로 읽었습니다")
    return {}


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(v) for v in value if v is not None]
    if isinstance(value, dict):
        # runs-on: {group: ..., labels: [...]}
        labels = value.get("labels")
        group = value.get("group")
        out: list[str] = []
        if group:
            out.append(f"group:{group}")
        if isinstance(labels, list):
            out.extend(str(v) for v in labels)
        elif labels:
            out.append(str(labels))
        return out
    return [str(value)]


def normalize_triggers(value: Any, notes: list[str]) -> dict[str, Any]:
    """on: 의 네 가지 모양(글자·목록·사전·비어 있음)을 모두 사전으로 편다."""
    if value is None:
        notes.append("on: 이 비어 있습니다 — 트리거가 없으면 이 워크플로는 돌지 않습니다")
        return {}
    if isinstance(value, str):
        return {value: {}}
    if isinstance(value, list):
        return {str(item): {} for item in value}
    if isinstance(value, dict):
        return {str(k): ({} if v is None else v) for k, v in value.items()}
    notes.append(f"on: 을 {type(value).__name__} 로 읽었습니다 — 트리거를 알 수 없습니다")
    return {}


def parse_text(text: str, path: str = "<memory>", root: Path | None = None) -> Workflow:
    """워크플로 글자 하나를 Workflow 로. 읽을 수 없으면 parse_error 가 채워진다."""
    workflow = Workflow(path=path, text=text, root=root)
    try:
        loaded = yamlload.load_text(text)
    except yamlload.YamlError as exc:
        workflow.parse_error = str(exc)
        return workflow

    workflow.notes = list(loaded.notes)
    workflow.dup_keys = list(loaded.dup_keys)
    workflow.lines = loaded.lines
    workflow.key_lines = loaded.key_lines
    workflow.documents = loaded.documents
    data = loaded.data
    if data is None:
        workflow.parse_error = "빈 파일입니다"
        return workflow
    if not isinstance(data, dict):
        workflow.parse_error = f"최상위가 사전이 아니라 {type(data).__name__} 입니다"
        return workflow

    workflow.name = str(data.get("name") or "")
    workflow.triggers = normalize_triggers(data.get("on"), workflow.notes)
    if "on" not in data and ("true" in data or True in data):
        # YAML 1.1 로더로 읽은 파일을 그대로 받았을 때를 위한 구제
        workflow.triggers = normalize_triggers(
            data.get("true", data.get(True)), workflow.notes)
        workflow.notes.append("on: 이 불리언 키로 읽혀 'true' 에서 트리거를 꺼냈습니다")
    workflow.permissions = data.get("permissions")
    workflow.env = _as_mapping(data.get("env"), "env", workflow.notes)
    workflow.concurrency = data.get("concurrency")
    workflow.defaults = _as_mapping(data.get("defaults"), "defaults", workflow.notes)
    workflow.extras["top_keys"] = [str(key) for key in data]

    raw_jobs = data.get("jobs")
    if raw_jobs is None:
        workflow.notes.append("jobs: 가 없습니다")
    elif not isinstance(raw_jobs, dict):
        workflow.parse_error = "jobs: 가 사전이 아닙니다"
        return workflow

    for job_id, raw in (raw_jobs or {}).items():
        if not isinstance(raw, dict):
            workflow.notes.append(f"jobs.{job_id} 가 사전이 아닙니다 — 건너뛰었습니다")
            continue
        job = _parse_job(str(job_id), raw, workflow)
        workflow.jobs[str(job_id)] = job
    return workflow


def _parse_job(job_id: str, raw: dict[str, Any], workflow: Workflow) -> Job:
    base = f"jobs.{job_id}"
    job = Job(id=job_id)
    job.name = str(raw.get("name") or "")
    job.runs_on = _as_str_list(raw.get("runs-on"))
    job.permissions = raw.get("permissions")
    job.needs = _as_str_list(raw.get("needs"))
    job.env = _as_mapping(raw.get("env"), f"{base}.env", workflow.notes)
    job.if_ = str(raw.get("if") or "")
    job.secrets = raw.get("secrets")
    job.uses = str(raw.get("uses") or "")
    job.with_ = _as_mapping(raw.get("with"), f"{base}.with", workflow.notes)
    job.strategy = _as_mapping(raw.get("strategy"), f"{base}.strategy", workflow.notes)
    job.concurrency = raw.get("concurrency")
    timeout = raw.get("timeout-minutes")
    if isinstance(timeout, int):
        job.timeout_minutes = timeout
    job.line = workflow.line_of(base)
    job.uses_line = workflow.line_of(f"{base}.uses", job.line)

    raw_steps = raw.get("steps")
    if raw_steps is None:
        if not job.uses:
            workflow.notes.append(f"{base}: steps 도 uses 도 없습니다")
        return job
    if not isinstance(raw_steps, list):
        workflow.notes.append(f"{base}.steps 가 목록이 아닙니다 — 건너뛰었습니다")
        return job
    for index, raw_step in enumerate(raw_steps):
        if not isinstance(raw_step, dict):
            workflow.notes.append(f"{base}.steps[{index}] 가 사전이 아닙니다 — 건너뛰었습니다")
            continue
        job.steps.append(_parse_step(index, raw_step, f"{base}.steps[{index}]", workflow))
    return job


def _parse_step(index: int, raw: dict[str, Any], base: str, workflow: Workflow) -> Step:
    step = Step(index=index)
    step.name = str(raw.get("name") or "")
    step.uses = str(raw.get("uses") or "")
    step.id = str(raw.get("id") or "")
    step.if_ = str(raw.get("if") or "")
    step.shell = str(raw.get("shell") or "")
    step.working_directory = str(raw.get("working-directory") or "")
    step.continue_on_error = _as_bool(raw.get("continue-on-error"))
    step.with_ = _as_mapping(raw.get("with"), f"{base}.with", workflow.notes)
    step.env = _as_mapping(raw.get("env"), f"{base}.env", workflow.notes)
    run = raw.get("run")
    if run is not None:
        step.run = str(run)
    step.line = workflow.line_of(base)
    step.run_line = workflow.lines.get(f"{base}.run", step.line)
    if not step.uses and not step.run:
        workflow.notes.append(f"{base}: uses 도 run 도 없습니다")
    return step


def parse_file(path: str | Path, root: Path | None = None) -> Workflow:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise WorkflowError(f"{p}: {exc}") from exc
    return parse_text(text, str(p), root=root if root is not None else p.parent)


def load(path: str | Path, root: Path | None = None) -> Workflow:
    return parse_file(path, root)
