"""점수와 판정 — '몇 개 걸렸나'가 아니라 '무엇이 걸렸나'로 매긴다.

막음(block) 25점 · 주의(warn) 8점 · 참고(info) 2점을 100에서 뺀다.
막음이 하나라도 있으면 판정은 보류다 — 점수가 90이어도 보류다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import rules as rulesmod
from .model import Workflow, WorkflowError
from .parse import parse_file, parse_text

VERDICTS = ("통과", "주의", "보류")


@dataclass
class Audit:
    workflow: Workflow
    findings: list[rulesmod.Finding] = field(default_factory=list)

    @property
    def blocks(self) -> list[rulesmod.Finding]:
        return [f for f in self.findings if f.severity == "block"]

    @property
    def warns(self) -> list[rulesmod.Finding]:
        return [f for f in self.findings if f.severity == "warn"]

    @property
    def infos(self) -> list[rulesmod.Finding]:
        return [f for f in self.findings if f.severity == "info"]

    def counts(self) -> dict[str, int]:
        return {"block": len(self.blocks), "warn": len(self.warns), "info": len(self.infos)}

    @property
    def score(self) -> int:
        if self.workflow.parse_error:
            return 0
        lost = sum(rulesmod.SEVERITY_WEIGHT[f.severity] for f in self.findings)
        return max(0, min(100, 100 - lost))

    @property
    def verdict(self) -> str:
        if self.workflow.parse_error or self.blocks:
            return "보류"
        if self.warns:
            return "주의"
        return "통과"

    @property
    def exit_code(self) -> int:
        return {"통과": 0, "주의": 1, "보류": 2}[self.verdict]

    def triggered(self) -> list[str]:
        seen: list[str] = []
        for finding in self.findings:
            if finding.rule.id not in seen:
                seen.append(finding.rule.id)
        return seen

    def by_domain(self) -> list[tuple[str, int]]:
        tally: dict[str, int] = {}
        for finding in self.findings:
            tally[finding.domain] = tally.get(finding.domain, 0) + 1
        return [(domain, tally[domain]) for domain in rulesmod.DOMAINS if domain in tally]

    def stats(self) -> dict[str, int]:
        """리포트에 쓰는 사실 몇 가지 — 잡·단계·액션 수."""
        steps = [(job, step) for job in self.workflow.jobs.values() for step in job.steps]
        uses = [step for _, step in steps if step.uses]
        runs = [step for _, step in steps if step.run]
        pinned = 0
        for step in uses:
            from .refs import parse_uses
            if parse_uses(step.uses).pinned:
                pinned += 1
        return {
            "jobs": len(self.workflow.jobs),
            "steps": len(steps),
            "uses": len(uses),
            "runs": len(runs),
            "pinned": pinned,
            "secrets": len(self.workflow.secret_refs()),
        }


def audit(workflow: Workflow, options: rulesmod.Options | None = None) -> Audit:
    options = options or rulesmod.Options()
    if options.root is None and workflow.root is not None:
        options.root = workflow.root
    return Audit(workflow=workflow, findings=rulesmod.evaluate(workflow, options))


def audit_text(text: str, path: str = "<memory>", options: rulesmod.Options | None = None) -> Audit:
    return audit(parse_text(text, path), options)


def audit_file(path: str | Path, options: rulesmod.Options | None = None, root: Path | None = None) -> Audit:
    p = Path(path)
    try:
        workflow = parse_file(p, root=root)
    except WorkflowError as exc:
        workflow = Workflow(path=str(p), parse_error=str(exc))
    return audit(workflow, options)


def find_workflows(target: str | Path) -> list[Path]:
    """파일 하나거나 폴더 — 폴더면 .github/workflows 안의 yml/yaml 을 찾는다."""
    p = Path(target)
    if p.is_file():
        return [p]
    if not p.is_dir():
        return []
    preferred = p / ".github" / "workflows"
    base = preferred if preferred.is_dir() else p
    files = [f for f in sorted(base.rglob("*")) if f.is_file() and f.suffix in {".yml", ".yaml"}]
    return files


def scan_paths(targets, options: rulesmod.Options | None = None, root: Path | None = None) -> list[Audit]:
    audits: list[Audit] = []
    for target in targets:
        for path in find_workflows(target):
            audit_root = root if root is not None else _guess_root(path)
            audits.append(audit_file(path, options, root=audit_root))
    return audits


def _guess_root(path: Path) -> Path | None:
    """…/.github/workflows/x.yml 이면 저장소 루트를 찾아 준다."""
    parts = path.resolve().parts
    if ".github" in parts:
        index = parts.index(".github")
        if index >= 1:
            return Path(*parts[:index])
    return path.parent


def compare(before: Audit, after: Audit) -> dict:
    before_ids = set(before.triggered())
    after_ids = set(after.triggered())
    return {
        "before_score": before.score,
        "after_score": after.score,
        "before_verdict": before.verdict,
        "after_verdict": after.verdict,
        "before_counts": before.counts(),
        "after_counts": after.counts(),
        "lost_rules": [rid for rid in before.triggered() if rid not in after_ids],
        "new_rules": [rid for rid in after.triggered() if rid not in before_ids],
        "kept_rules": [rid for rid in before.triggered() if rid in after_ids],
    }
