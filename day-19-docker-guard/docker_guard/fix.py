"""고치기 — 뜻이 바뀌지 않는 것만 기계적으로, 나머지는 사람에게.

자동(뜻이 안 바뀜): apt 의 --no-install-recommends / 목록 지우기, apk --no-cache, pip --no-cache-dir.
새 파일(.dockerignore) 만들기.
사람이(뜻이 바뀔 수 있음): USER 내리기, 비밀을 시크릿 마운트로 옮기기, COPY 범위 좁히기,
CMD 형식 바꾸기, 지운 파일을 같은 레이어로 합치기.

원본은 절대 덮어쓰지 않는다. 새 파일에 쓰고, 다시 읽어 '잃은 것'이 없는지 확인한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import dockerfile as dfmod
from . import ignore as ignoremod
from . import rules as rulesmod
from .audit import Audit, audit_dockerfile, compare
from .model import Context, Dockerfile, GuardError

AUTO_RULES = {"apt-no-recommends", "apt-no-clean", "apk-no-cache", "pip-no-cache"}


@dataclass
class Change:
    rule_id: str
    line: int
    end_line: int
    before: str
    after: str
    auto: bool = True


@dataclass
class FixResult:
    out_path: Path
    changes: list[Change] = field(default_factory=list)
    before: Audit | None = None
    after: Audit | None = None

    def render(self) -> str:
        lines = [f"{self.out_path} 에 썼습니다 — 바꾼 것 {len(self.changes)}개"]
        for change in self.changes:
            lines.append(f"  · {change.rule_id} (줄 {change.line}): {change.before} → {change.after}")
        if self.before and self.after:
            lines.append("")
            lines.append(compare(self.before, self.after).render())
        return "\n".join(lines)


def plan(df: Dockerfile) -> list[Change]:
    """자동으로 바꿀 수 있는 것만 골라 (줄, 전, 후) 로 돌려준다."""
    changes: list[Change] = []
    for inst in df.instructions:
        if inst.keyword != "RUN" or inst.heredoc:
            continue
        raw = inst.raw
        joined = " ".join(raw.splitlines())
        _keyword, _, flat = joined.partition(" ")
        flat = flat.strip()
        new_flat = flat
        changed: list[str] = []
        if re.search(r"apt-get\s+install|apt\s+install", new_flat) and "--no-install-recommends" not in new_flat:
            new_flat = re.sub(r"(apt(?:-get)?\s+install)(\s)", r"\1 --no-install-recommends\2",
                              new_flat, count=1)
            changed.append("apt-no-recommends")
        if re.search(r"apt-get\s+install|apt\s+install", new_flat) and not re.search(
                r"rm\s+-rf?\s+/var/lib/apt/lists", new_flat):
            new_flat = new_flat.rstrip() + " && rm -rf /var/lib/apt/lists/*"
            changed.append("apt-no-clean")
        if re.search(r"apk\s+add", new_flat) and "--no-cache" not in new_flat:
            new_flat = re.sub(r"(apk\s+add)(\s)", r"\1 --no-cache\2", new_flat, count=1)
            changed.append("apk-no-cache")
        if re.search(r"pip3?\s+install", new_flat) and "--no-cache-dir" not in new_flat:
            new_flat = re.sub(r"(pip3?\s+install)(\s)", r"\1 --no-cache-dir\2", new_flat, count=1)
            changed.append("pip-no-cache")
        if changed:
            changes.append(Change(rule_id=",".join(changed), line=inst.line, end_line=inst.end_line,
                                  before=flat, after=new_flat))
    return changes


def manual_suggestions(df: Dockerfile, ctx: Context | None = None) -> list[str]:
    """사람이 판단해야 하는 것 — 왜 자동이 아닌지와 함께."""
    out: list[str] = []
    findings = rulesmod.dockerfile_findings(df, ctx)
    for item in findings:
        if item.rule.auto or item.rule.id in {"copy-dot"}:
            continue
        if item.severity == "info":
            continue
        out.append(f"{item.rule.id} (줄 {item.line or '-'}): {item.rule.fix}")
    return out


def _rewrite(text: str, changes: list[Change]) -> str:
    lines = text.split("\n")
    for change in sorted(changes, key=lambda c: c.line, reverse=True):
        start = change.line - 1
        end = change.end_line - 1
        keyword = lines[start].strip().split(" ")[0] if start < len(lines) else "RUN"
        replacement = [f"{keyword} {change.after}"]
        lines[start:end + 1] = replacement
    return "\n".join(lines)


def apply_file(path: str | Path, out_path: str | Path, only: list[str] | None = None,
               context: Context | None = None) -> FixResult:
    source = Path(path)
    target = Path(out_path)
    if source.resolve() == target.resolve():
        raise GuardError("원본과 같은 경로에는 쓰지 않습니다 — 새 파일 이름을 주세요")
    df = dfmod.parse_file(source)
    changes = plan(df)
    if only:
        changes = [c for c in changes if any(name in c.rule_id for name in only)]
        if not changes:
            raise GuardError(f"자동으로 바꿀 것이 없습니다 (고를 수 있는 것: {', '.join(sorted(AUTO_RULES))})")
    new_text = _rewrite(df.text, changes)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new_text, encoding="utf-8")
    new_df = dfmod.parse_text(new_text, str(target))
    result = FixResult(out_path=target, changes=changes,
                       before=audit_dockerfile(df, context), after=audit_dockerfile(new_df, context))
    lost = _lost(df, new_df)
    if lost:
        raise GuardError("고친 파일이 원본의 뜻을 잃었습니다: " + "; ".join(lost))
    return result


def _lost(before: Dockerfile, after: Dockerfile) -> list[str]:
    lost: list[str] = []
    if len(before.stages) != len(after.stages):
        lost.append(f"스테이지 {len(before.stages)} → {len(after.stages)}")
    if [s.base for s in before.stages] != [s.base for s in after.stages]:
        lost.append("베이스 이미지가 달라졌습니다")
    if len(before.instructions) != len(after.instructions):
        lost.append(f"지시어 {len(before.instructions)} → {len(after.instructions)}")
    for keyword in ("CMD", "ENTRYPOINT"):
        if len(before.of(keyword)) != len(after.of(keyword)):
            lost.append(f"{keyword} 개수가 달라졌습니다")
    before_copy = [(dfmod.copy_dest(i), len(dfmod.copy_sources(i))) for i in before.of("COPY")]
    after_copy = [(dfmod.copy_dest(i), len(dfmod.copy_sources(i))) for i in after.of("COPY")]
    if before_copy != after_copy:
        lost.append("COPY 의 원본·대상이 달라졌습니다")
    return lost


def write_dockerignore(ctx: Context, out_path: str | Path) -> dict[str, object]:
    """지금 컨텍스트에 실제로 걸리는 것만으로 .dockerignore 후보를 만든다."""
    target = Path(out_path)
    if target.exists() and (ctx.ignore_file and Path(ctx.ignore_file).resolve() == target.resolve()):
        raise GuardError("원본 .dockerignore 와 같은 경로입니다 — 새 파일 이름을 주세요")
    patterns = ignoremod.suggest_patterns(ctx)
    header = [
        "# docker-guard 가 만든 후보 — 지금 이 폴더에 실제로 있던 것만 넣었습니다.",
        "# 원본 .dockerignore 가 있으면 지우지 말고 아래 줄을 옮겨 붙이세요.",
        "",
    ]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(header + patterns) + "\n", encoding="utf-8")
    stats = ignoremod.measure_with(ctx, patterns)
    return {"path": str(target), "patterns": patterns, **stats}
