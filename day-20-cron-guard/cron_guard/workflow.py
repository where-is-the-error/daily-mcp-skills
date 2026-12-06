"""GitHub Actions 워크플로에서 `on.schedule` 의 cron 만 꺼낸다.

YAML 을 읽되, cron 이 몇 번째 줄에 있는지는 따로 센다 (오류를 그 줄로 돌려주려고).
PyYAML 은 YAML 1.1 이라 `on:` 키를 `True` 로 읽는다 — 두 경우를 모두 받는다.

GitHub Actions 의 schedule 은 **항상 UTC** 이고, 가장 짧은 간격은 **5분**이다.
워크플로가 60일 동안 저장소 활동이 없으면 schedule 이 꺼진다는 것도 사실이지만,
그건 저장소 활동을 우리가 모르므로 '참고'로만 알린다.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from . import cron as cronmod
from .model import GuardError, Issue, Workflow, WorkflowCron


def _on_value(data: dict):
    if "on" in data:
        return data["on"]
    if True in data:  # PyYAML: on → True
        return data[True]
    return None


def _events(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, dict):
        return [str(key) for key in value]
    return []


def _cron_lines(text: str) -> list[int]:
    lines = []
    for number, line in enumerate(text.split("\n"), start=1):
        if line.strip().startswith("- cron:") or line.strip().startswith("cron:"):
            lines.append(number)
    return lines


def _concurrency(data: dict) -> str:
    value = data.get("concurrency")
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("group", ""))
    return ""


def parse_workflow(text: str, path: str = "workflow.yml") -> Workflow:
    workflow = Workflow(path=path)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        workflow.issues.append(Issue("yaml-error", f"YAML 을 읽지 못했습니다: {str(exc)[:120]}"))
        return workflow
    if not isinstance(data, dict):
        workflow.issues.append(Issue("yaml-shape", "워크플로가 매핑이 아닙니다"))
        return workflow

    workflow.name = str(data.get("name") or Path(path).stem)
    on_value = _on_value(data)
    workflow.events = _events(on_value)
    workflow.has_concurrency = bool(_concurrency(data))
    jobs = data.get("jobs")
    if isinstance(jobs, dict):
        workflow.jobs = [str(key) for key in jobs]
        for job in jobs.values():
            if isinstance(job, dict) and "timeout-minutes" not in job:
                workflow.jobs_without_timeout += 1

    schedule = None
    if isinstance(on_value, dict):
        schedule = on_value.get("schedule")
    if schedule is None:
        workflow.issues.append(Issue("no-schedule", "`on.schedule` 이 없습니다 — schedule 이벤트가 없습니다"))
        return workflow
    if not isinstance(schedule, list):
        workflow.issues.append(Issue("schedule-shape", "`on.schedule` 이 목록이 아닙니다"))
        return workflow
    if not schedule:
        workflow.issues.append(Issue("empty-schedule", "`on.schedule` 이 비어 있습니다"))
        return workflow

    lines = _cron_lines(text)
    for index, item in enumerate(schedule):
        line = lines[index] if index < len(lines) else 0
        if not isinstance(item, dict) or "cron" not in item:
            workflow.issues.append(Issue("schedule-item", "`schedule` 항목에 `cron:` 이 없습니다", "cron",
                                        str(item)[:60], line))
            continue
        expression = str(item["cron"]).strip()
        workflow.crons.append(WorkflowCron(
            expression=expression, job="", job_name=workflow.name,
            concurrency=_concurrency(data), line=line))
        parsed = cronmod.parse_expression(expression, tz="UTC")
        for issue in parsed.issues:
            issue.line = line
            workflow.issues.append(issue)
    return workflow


def read_workflow(path: str | Path) -> Workflow:
    target = Path(path)
    if not target.exists():
        raise GuardError(f"{path} 가 없습니다")
    return parse_workflow(target.read_text(encoding="utf-8", errors="replace"), str(target))


def looks_like_workflow(path: str | Path) -> bool:
    target = Path(path)
    if target.suffix.lower() in {".yml", ".yaml"}:
        try:
            head = target.read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            return False
        return ("schedule:" in head or "cron:" in head) and ("jobs:" in head or "on:" in head)
    return False
