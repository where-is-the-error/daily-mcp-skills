"""고치기 — 기계적으로 바꿔도 뜻이 안 바뀌는 것만, 새 파일에만.

여기서 바꾸는 것은 딱 둘이다.
  · 권한을 아예 안 적었으면 맨 위에 `permissions: {contents: read}` 를 넣는다 (권한을 줄이는 변경)
  · `write-all` 을 `contents: read` 로 바꾼다 (권한을 줄이는 변경)

그 밖의 것은 바꾸지 않고 '무엇을 하면 되는지'만 알려 준다. 특히 액션을 SHA 로 고정하는 일은
SHA 를 확인해야 하는데, 이 도구는 네트워크를 쓰지 않는다 — 확인 없이 SHA 를 지어내면
그게 더 위험하다. 그래서 확인 명령만 적어 준다.

원본은 절대 쓰지 않는다. 결과는 새 파일에 쓰고, 쓰기 전에 다시 읽어 잡·단계 수가 같은지 확인한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import refs as refsmod
from . import rules as rulesmod
from .audit import Audit, audit, compare
from .model import Workflow
from .parse import parse_text


class FixError(RuntimeError):
    """고친 결과가 원본과 같은 워크플로가 아닐 때 — 쓰지 않고 멈춘다."""


DEFAULT_PERMISSIONS = "permissions:\n  contents: read\n"
WRITE_ALL = re.compile(r"^(?P<indent>\s*)permissions:\s*write-all\s*$", re.MULTILINE)


@dataclass
class Proposal:
    kind: str
    rule: str
    where: str
    description: str
    automatic: bool = True
    command: str = ""
    before: str = ""
    after: str = ""

    def render(self) -> str:
        head = f"[{'자동' if self.automatic else '수동'}] {self.kind} — {self.description}"
        lines = [head, f"    규칙 {self.rule} · {self.where}"]
        if self.command:
            lines.append(f"    확인: {self.command}")
        return "\n".join(lines)


@dataclass
class FixResult:
    before: Audit
    after: Audit
    out_path: Path
    applied: list[Proposal] = field(default_factory=list)
    skipped: list[Proposal] = field(default_factory=list)

    @property
    def diff(self) -> dict:
        return compare(self.before, self.after)

    def render(self) -> str:
        d = self.diff
        lines = [
            f"{self.before.workflow.filename()} → {self.out_path}",
            f"적용 {len(self.applied)}건 · 건너뜀 {len(self.skipped)}건",
            f"점수 {d['before_score']} → {d['after_score']} · 판정 {d['before_verdict']} → {d['after_verdict']}",
            f"막음 {d['before_counts']['block']} → {d['after_counts']['block']} · "
            f"주의 {d['before_counts']['warn']} → {d['after_counts']['warn']}",
            f"사라진 규칙 {', '.join(d['lost_rules']) or '없음'}",
            f"새로 걸린 규칙 {', '.join(d['new_rules']) or '없음'}",
            "원본은 그대로입니다 — 새 파일에만 썼습니다.",
        ]
        return "\n".join(lines)


def plan(workflow: Workflow) -> list[Proposal]:
    proposals: list[Proposal] = []
    has_permissions = workflow.permissions is not None or any(
        job.permissions is not None for job in workflow.jobs.values())
    if not has_permissions:
        proposals.append(Proposal(
            kind="add-default-permissions",
            rule="permissions-missing",
            where=workflow.filename(),
            description="맨 위에 permissions: {contents: read} 를 넣습니다 (권한을 줄이는 변경)",
            after=DEFAULT_PERMISSIONS,
        ))
    for match in WRITE_ALL.finditer(workflow.text):
        indent = match.group("indent")
        replacement = f"{indent}permissions:\n{indent}  contents: read"
        proposals.append(Proposal(
            kind="drop-write-all",
            rule="permissions-write-all",
            where=f"줄 {workflow.text[:match.start()].count(chr(10)) + 1}",
            description="write-all 을 contents: read 로 바꿉니다 (권한을 줄이는 변경)",
            before=match.group(0),
            after=replacement,
        ))
    seen: set[str] = set()
    for job, step in workflow.steps:
        if not step.uses:
            continue
        ref = refsmod.parse_uses(step.uses)
        if ref.kind != "action" or ref.pinned or ref.name in seen:
            continue
        seen.add(ref.name)
        proposals.append(Proposal(
            kind="pin-action",
            rule="unpinned-tag" if ref.pin == "tag" else "unpinned-branch",
            where=f"잡 {job.id} · 단계 {step.index + 1}",
            description=f"{ref.name}@{ref.ref} 를 40자리 커밋 SHA 로 고정합니다",
            automatic=False,
            command=f"gh api repos/{ref.name}/commits/{ref.ref} --jq .sha",
            before=step.uses,
        ))
    return proposals


def render_plan(proposals: list[Proposal]) -> str:
    if not proposals:
        return "기계적으로 바꿀 것이 없습니다."
    lines = [f"제안 {len(proposals)}건"]
    for proposal in proposals:
        lines.append("")
        lines.append(proposal.render())
        if proposal.before and proposal.after:
            lines.append(f"    - {proposal.before.replace(chr(10), ' / ')}")
            lines.append(f"    + {proposal.after.replace(chr(10), ' / ')}")
    return "\n".join(lines)


def apply_text(workflow: Workflow, proposals: list[Proposal]) -> str:
    text = workflow.text
    for proposal in proposals:
        if not proposal.automatic:
            continue
        if proposal.kind == "add-default-permissions":
            if re.search(r"^permissions:", text, re.MULTILINE):
                continue
            text = "# ci-guard: 최소 권한 기본값 — 필요한 잡에만 더하세요\n" + DEFAULT_PERMISSIONS + text
        elif proposal.kind == "drop-write-all":
            text = text.replace(proposal.before, proposal.after, 1)
    return text


def _same_shape(before: Workflow, after: Workflow) -> bool:
    if set(before.jobs) != set(after.jobs):
        return False
    for job_id, job in before.jobs.items():
        if len(job.steps) != len(after.jobs[job_id].steps):
            return False
    return True


def apply_file(path: str | Path, out_path: str | Path,
               options: rulesmod.Options | None = None,
               only: list[str] | None = None) -> FixResult:
    """새 파일에 적용하고, 다시 읽어 확인한다. 확인이 안 되면 쓰지 않고 FixError."""
    source = Path(path)
    text = source.read_text(encoding="utf-8")
    workflow = parse_text(text, str(source), root=source.parent)
    proposals = plan(workflow)
    if only:
        proposals = [p for p in proposals if p.kind in only]
    applied = [p for p in proposals if p.automatic]
    new_text = apply_text(workflow, proposals)

    if new_text == text:
        raise FixError("바꿀 것이 없습니다 (이미 최소 권한이거나, 자동으로 바꿀 수 없는 것뿐입니다)")

    after_workflow = parse_text(new_text, str(out_path), root=source.parent)
    if after_workflow.parse_error:
        raise FixError(f"고친 결과를 읽을 수 없습니다: {after_workflow.parse_error}")
    if not _same_shape(workflow, after_workflow):
        raise FixError("고친 결과의 잡·단계 구성이 달라졌습니다 — 쓰지 않았습니다")

    before_audit = audit(workflow, options)
    after_audit = audit(parse_text(new_text, str(source), root=source.parent), options)
    if after_audit.score < before_audit.score:
        raise FixError(f"점수가 내려갔습니다({before_audit.score} → {after_audit.score}) — 쓰지 않았습니다")

    target = Path(out_path)
    if target.exists():
        raise FixError(f"{target} 가 이미 있습니다 — 원본을 덮어쓰지 않습니다. 다른 이름을 주세요")
    target.write_text(new_text, encoding="utf-8")
    return FixResult(
        before=before_audit,
        after=audit(parse_text(new_text, str(target), root=source.parent), options),
        out_path=target,
        applied=applied,
        skipped=[p for p in proposals if not p.automatic],
    )
