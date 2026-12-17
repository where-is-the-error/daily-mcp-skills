"""점수·판정 — 규칙을 세어 하나의 문장으로 만든다.

* **막음**(block) 하나에 25점, **주의**(warn) 하나에 8점을 뺀다. **참고**(note)는 빼지 않는다 —
  알고 있으면 되는 것이지, 고칠 것이 아니기 때문이다.
* 판정은 셋: **막음이 있으면 '보류'**(올리지 않는다) · 주의만 있으면 '주의' · 없으면 '통과'.
* 점수는 고칠 수 있는 것만 반영한다. 폰트 파일을 바꾸지 않고는 못 고치는 항목도 있으므로,
  점수가 낮다고 해서 CSS 만 고치면 된다는 뜻은 아니다 — `fix_plan` 이 그 구분을 말한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rules as rules_mod
from .rules import AREA_LABEL, Finding, SEVERITY_LABEL
from .site import Site

POINTS = {"block": 25, "warn": 8, "note": 0}
VERDICT_LABEL = {"hold": "보류", "warn": "주의", "pass": "통과"}


@dataclass
class Audit:
    site: Site
    findings: list[Finding] = field(default_factory=list)

    @property
    def score(self) -> int:
        lost = sum(POINTS[finding.severity] for finding in self.findings)
        return max(0, min(100, 100 - lost))

    @property
    def counts(self) -> dict[str, int]:
        return rules_mod.severity_counts(self.findings)

    @property
    def verdict(self) -> str:
        if self.counts["block"]:
            return "hold"
        if self.counts["warn"]:
            return "warn"
        return "pass"

    @property
    def verdict_label(self) -> str:
        return VERDICT_LABEL[self.verdict]

    def of_area(self) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for area in AREA_LABEL:
            items = [finding for finding in self.findings if finding.area == area]
            if items:
                out[area] = items
        return out

    def rules_hit(self) -> list[str]:
        seen = []
        for finding in self.findings:
            if finding.rule not in seen:
                seen.append(finding.rule)
        return seen

    def headlines(self, per_area: int = 3) -> list[str]:
        lines = []
        for area, items in self.of_area().items():
            lines.append(f"{AREA_LABEL[area].split(' — ')[0]} {len(items)}건")
        return lines

    def coverage(self) -> float:
        family = self.site.primary_family()
        return self.site.coverage(family).ratio if family else 0.0

    def summary(self) -> dict:
        family = self.site.primary_family()
        coverage = self.site.coverage(family) if family else None
        faces = [binding for binding in self.site.bindings if binding.loaded]
        return {
            "path": self.site.css.path,
            "families": self.site.families(),
            "primary": family,
            "faces": len(self.site.bindings),
            "loaded": len(faces),
            "chars": coverage.total if coverage else 0,
            "covered": len(coverage.covered) if coverage else 0,
            "coverage_ratio": coverage.ratio if coverage else 0.0,
            "missing": len(coverage.missing) if coverage else 0,
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts,
            "bytes": sum(binding.face.size_bytes for binding in faces if binding.face),
        }

    def compare(self, other_audit: "Audit") -> dict:
        before = set(self.rules_hit())
        after = set(other_audit.rules_hit())
        return {
            "before_score": self.score,
            "after_score": other_audit.score,
            "before_verdict": self.verdict,
            "after_verdict": other_audit.verdict,
            "fixed": sorted(before - after),
            "remaining": sorted(after),
            "appeared": sorted(after - before),
        }


def audit_site(site: Site) -> Audit:
    return Audit(site=site, findings=rules_mod.evaluate(site))


def severity_words(counts: dict[str, int]) -> str:
    return " · ".join(f"{SEVERITY_LABEL[key]} {counts[key]}" for key in ("block", "warn", "note"))
