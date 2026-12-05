"""점수·판정 — 걸린 규칙을 세어 하나의 숫자로 만든다.

점수는 '지금 이대로 빌드·배포해도 되는가'의 거친 눈금이다.
막음(block)은 판정을 보류로 만들고, 주의(warn)는 주의로 만든다. 같은 규칙이 여러 번 걸려도
점수에는 세 번까지만 반영한다(한 줄 잘못이 스무 번 반복됐다고 0점이 되지 않게).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rules as rulesmod
from .model import Context, Dockerfile, Finding, Image, SEVERITY_ORDER

WEIGHTS = {"block": 18, "warn": 6, "info": 2}
CAPS = {"block": 3, "warn": 3, "info": 5}
VERDICT_BY_RANK = ["보류", "주의", "통과"]


@dataclass
class Audit:
    kind: str                       # dockerfile | context | image
    name: str
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    facts: dict[str, object] = field(default_factory=dict)
    dockerfile: Dockerfile | None = None
    context: Context | None = None
    image: Image | None = None
    rules_checked: int = 0

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for item in self.findings:
            out[item.severity] += 1
        return out

    def by_area(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for item in self.findings:
            counts[item.rule.area] = counts.get(item.rule.area, 0) + 1
        return sorted(counts.items(), key=lambda pair: -pair[1])

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "block"]

    def score(self) -> int:
        penalty = 0
        seen: dict[str, int] = {}
        for item in sorted(self.findings, key=lambda f: SEVERITY_ORDER[f.severity]):
            rule = item.rule
            used = seen.get(rule.id, 0)
            if used >= CAPS[rule.severity]:
                continue
            seen[rule.id] = used + 1
            penalty += WEIGHTS[rule.severity]
        return max(0, 100 - penalty)

    def verdict(self) -> str:
        counts = self.counts()
        if counts["block"]:
            return "보류"
        if counts["warn"] or self.score() < 90:
            return "주의"
        return "통과"

    def stats(self) -> dict[str, object]:
        return self.facts


def audit_dockerfile(df: Dockerfile, ctx: Context | None = None) -> Audit:
    findings = rulesmod.dockerfile_findings(df, ctx)
    audit = Audit(kind="dockerfile", name=df.filename(), findings=findings,
                  dockerfile=df, context=ctx, rules_checked=len(rulesmod.CATALOG))
    runs = [i for i in df.instructions if i.keyword == "RUN"]
    copies = [i for i in df.instructions if i.keyword in {"COPY", "ADD"}]
    audit.facts = {
        "stages": len(df.stages),
        "instructions": len(df.instructions),
        "runs": len(runs),
        "copies": len(copies),
        "base": ", ".join(s.base for s in df.stages) or "(없음)",
        "final_user": dfmod_effective_user(df),
        "context_files": sum(1 for e in ctx.sent if not e.is_dir) if ctx else None,
        "context_bytes": ctx.sent_bytes if ctx else None,
    }
    audit.notes = list(df.notes)
    return audit


def dfmod_effective_user(df: Dockerfile) -> str:
    from .dockerfile import effective_user
    return effective_user(df) or "(없음=root)"


def audit_context(ctx: Context, df: Dockerfile | None = None) -> Audit:
    findings = rulesmod.context_findings(ctx, df)
    audit = Audit(kind="context", name=ctx.filename(), findings=findings,
                  context=ctx, dockerfile=df, rules_checked=len(rulesmod.CATALOG))
    audit.facts = {
        "entries": len(ctx.entries),
        "sent_files": sum(1 for e in ctx.sent if not e.is_dir),
        "sent_bytes": ctx.sent_bytes,
        "patterns": len(ctx.patterns),
    }
    audit.notes = list(ctx.notes)
    return audit


def audit_image(img: Image) -> Audit:
    findings = rulesmod.image_findings(img)
    audit = Audit(kind="image", name=img.filename(), findings=findings, image=img,
                  rules_checked=len(rulesmod.CATALOG))
    audit.facts = {
        "layers": len(img.layers),
        "size_bytes": img.total_size,
        "files": len(img.final_files()),
        "user": img.user or "(비어 있음=root)",
        "format": img.format,
        "digest": f"{img.digest_matched}/{img.digest_checked}",
    }
    audit.notes = list(img.notes)
    return audit


def audit_any(*, dockerfile: Dockerfile | None = None, context: Context | None = None,
              image: Image | None = None) -> Audit:
    """한 번에 여러 면을 재고 findings 를 합친다 (CLI 의 `check`)."""
    if dockerfile is not None:
        return audit_dockerfile(dockerfile, context)
    if image is not None:
        return audit_image(image)
    if context is not None:
        return audit_context(context)
    raise ValueError("검사할 대상이 없습니다")


@dataclass
class Comparison:
    before: Audit
    after: Audit
    new: list[Finding] = field(default_factory=list)
    gone: list[Finding] = field(default_factory=list)
    kept: list[Finding] = field(default_factory=list)
    lost_facts: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"전 {self.before.score()}/100 {self.before.verdict()} → "
                 f"후 {self.after.score()}/100 {self.after.verdict()}",
                 f"새로 걸린 것 {len(self.new)} · 사라진 것 {len(self.gone)} · 남은 것 {len(self.kept)}"]
        if self.lost_facts:
            lines.append("잃은 것: " + " · ".join(self.lost_facts))
        else:
            lines.append("잃은 것: 0")
        for item in self.new[:10]:
            lines.append(f"  + {item.rule.id} — {item.where}")
        for item in self.gone[:10]:
            lines.append(f"  - {item.rule.id} — {item.where}")
        return "\n".join(lines)


def compare(before: Audit, after: Audit) -> Comparison:
    def key(item: Finding) -> tuple[str, str, str]:
        return (item.rule.id, item.where, item.detail[:60])

    before_keys = {key(f): f for f in before.findings}
    after_keys = {key(f): f for f in after.findings}
    new = [after_keys[k] for k in after_keys if k not in before_keys]
    gone = [before_keys[k] for k in before_keys if k not in after_keys]
    kept = [after_keys[k] for k in after_keys if k in before_keys]
    lost: list[str] = []
    for field_name in ("base", "final_user", "stages"):
        if field_name in before.facts and field_name in after.facts:
            if str(before.facts[field_name]) != str(after.facts[field_name]):
                lost.append(f"{field_name} {before.facts[field_name]} → {after.facts[field_name]}")
    return Comparison(before=before, after=after, new=new, gone=gone, kept=kept,
                      lost_facts=lost)
