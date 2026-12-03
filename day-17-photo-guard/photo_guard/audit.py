"""점수와 판정 — 많이 걸렸다가 아니라 '무엇이 걸렸나'로 매긴다."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rules as rulesmod
from .model import Photo

HOLD_RULES = {"unsupported-format", "xmp-unparsed", "exif-unparsed"}


@dataclass
class Audit:
    photo: Photo
    findings: list[rulesmod.Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "통과"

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

    def by_domain(self) -> list[tuple[str, int]]:
        tally: dict[str, int] = {}
        for f in self.findings:
            tally[f.rule.domain] = tally.get(f.rule.domain, 0) + 1
        order = ["위치", "사람", "기기", "시간", "사본", "편집", "형식"]
        return [(d, tally[d]) for d in order if d in tally]

    def triggered(self) -> list[str]:
        seen: list[str] = []
        for f in self.findings:
            if f.rule.id not in seen:
                seen.append(f.rule.id)
        return seen


FREE_RULES = {"no-metadata"}  # '아무것도 없다'는 좋은 소식 — 점수를 깎지 않는다


def audit(photo: Photo, options=None) -> Audit:
    findings = rulesmod.evaluate(photo, options)
    lost = sum(rulesmod.SEVERITY_WEIGHT[f.severity] for f in findings
               if f.rule.id not in FREE_RULES)
    score = max(0, min(100, 100 - lost))
    if photo.fmt in ("HEIC", "TIFF", "UNKNOWN") or any(f.rule.id in HOLD_RULES for f in findings):
        verdict = "보류"
    elif any(f.severity == "block" for f in findings):
        verdict = "보류"
    elif any(f.severity == "warn" for f in findings):
        verdict = "주의"
    else:
        verdict = "통과"
    return Audit(photo=photo, findings=findings, score=score, verdict=verdict)
