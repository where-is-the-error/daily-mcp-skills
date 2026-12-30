"""audit — lint 결과를 점수·판정·통계로 접는다."""

from __future__ import annotations

from dataclasses import dataclass, field

from .finding import Finding
from .lint import lint_bundle
from .rule_defs import AREA_LABEL, AREA_ORDER, BLOCK, HOLD, NOTE, RULES, WARN
from .sbom import Bundle, SbomDoc

VERDICT_LABEL = {"pass": "통과", "warn": "주의", "hold": "보류"}
SEVERITIES = (BLOCK, WARN, NOTE, HOLD)


@dataclass
class AuditResult:
    findings: list[Finding]
    score: int
    verdict: str
    counts: dict[str, int]
    area_counts: dict[str, dict[str, int]]
    rules_hit: int
    stats: dict = field(default_factory=dict)

    def summary_line(self) -> str:
        return (f"점수 {self.score}/100 · 판정 {VERDICT_LABEL[self.verdict]} "
                f"(막음 {self.counts[BLOCK]} · 주의 {self.counts[WARN]} · "
                f"참고 {self.counts[NOTE]} · 확인 {self.counts[HOLD]})")

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "verdict_label": VERDICT_LABEL[self.verdict],
            "counts": dict(self.counts),
            "rules_hit": self.rules_hit,
            "area_counts": self.area_counts,
            "stats": self.stats,
            "findings": [f.to_dict() for f in self.findings],
        }


def score_of(counts: dict[str, int]) -> int:
    raw = 100 - 25 * counts[BLOCK] - 8 * counts[WARN]
    return max(0, min(100, raw))


def verdict_of(counts: dict[str, int]) -> str:
    if counts[BLOCK] > 0 or counts[HOLD] > 0:
        return "hold"
    if counts[WARN] > 0:
        return "warn"
    return "pass"


def _count_components(d: dict) -> int:
    """중첩 components 포함 컴포넌트 수 (metadata.component 는 따로)."""
    total = 0
    stack = list(d.get("components") or []) if isinstance(d.get("components"), list) else []
    while stack:
        c = stack.pop()
        if not isinstance(c, dict):
            continue
        total += 1
        sub = c.get("components")
        if isinstance(sub, list):
            stack.extend(sub)
    return total


def bundle_stats(bundle: Bundle) -> dict:
    stats = {"docs": len(bundle.docs), "cyclonedx": 0, "spdx": 0, "other": 0,
             "components": 0, "dependencies": 0, "edges": 0, "vulnerabilities": 0,
             "packages": 0, "licenses": 0}
    for doc in bundle.all_docs():
        if doc.format == "cyclonedx":
            stats["cyclonedx"] += 1
            d = doc.data or {}
            stats["components"] += _count_components(d)
            deps = d.get("dependencies")
            if isinstance(deps, list):
                stats["dependencies"] += len(deps)
                for e in deps:
                    if isinstance(e, dict) and isinstance(e.get("dependsOn"), list):
                        stats["edges"] += len(e["dependsOn"])
            vulns = d.get("vulnerabilities")
            if isinstance(vulns, list):
                stats["vulnerabilities"] += len(vulns)
        elif doc.format == "spdx":
            stats["spdx"] += 1
            pkgs = (doc.data or {}).get("packages")
            if isinstance(pkgs, list):
                stats["packages"] += len(pkgs)
        else:
            stats["other"] += 1
    return stats


def summarize(findings: list[Finding], stats: dict | None = None) -> AuditResult:
    counts = {sev: 0 for sev in SEVERITIES}
    area_counts = {area: {sev: 0 for sev in SEVERITIES} for area in AREA_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        area_counts[RULES[f.rule].area][f.severity] += 1
    rules_hit = len({f.rule for f in findings})
    return AuditResult(findings=findings, score=score_of(counts), verdict=verdict_of(counts),
                       counts=counts, area_counts=area_counts, rules_hit=rules_hit,
                       stats=stats or {})


def audit_bundle(bundle: Bundle) -> AuditResult:
    findings = lint_bundle(bundle)
    return summarize(findings, bundle_stats(bundle))


def compare_audits(before: AuditResult, after: AuditResult) -> dict:
    rb = {f.rule for f in before.findings}
    ra = {f.rule for f in after.findings}
    fb = {(f.rule, f.file, f.path, f.target) for f in before.findings}
    fa = {(f.rule, f.file, f.path, f.target) for f in after.findings}
    return {
        "score_before": before.score,
        "score_after": after.score,
        "verdict_before": before.verdict,
        "verdict_after": after.verdict,
        "counts_before": dict(before.counts),
        "counts_after": dict(after.counts),
        "before_rules_hit": before.rules_hit,
        "after_rules_hit": after.rules_hit,
        "resolved_rules": sorted(rb - ra),
        "new_rules": sorted(ra - rb),
        "resolved_rule_count": len(rb - ra),
        "new_rule_count": len(ra - rb),
        "resolved_findings": len(fb - fa),
        "new_findings": len(fa - fb),
        "remaining_rules": sorted(ra),
    }


def doc_summary(doc: SbomDoc) -> dict:
    d = doc.data or {}
    return {"file": doc.file, "format": doc.format, "spec_version": doc.spec_version,
            "components": _count_components(d) if doc.format == "cyclonedx" else 0,
            "packages": len(d.get("packages") or []) if doc.format == "spdx" else 0}


def license_stats(bundle: Bundle) -> dict:
    """번들 전체에서 라이선스 id·갈래를 센다."""
    from .spdx_expr import classify_license, parse_expression
    by_id: dict[str, int] = {}
    by_class: dict[str, int] = {}
    missing = 0
    total = 0
    for doc in bundle.all_docs():
        if doc.is_cyclonedx:
            stack = list((doc.data or {}).get("components") or [])
            while stack:
                c = stack.pop()
                if not isinstance(c, dict):
                    continue
                stack.extend(c.get("components") or [])
                total += 1
                lic = c.get("licenses")
                if not lic:
                    missing += 1
                    continue
                for e in lic if isinstance(lic, list) else []:
                    if not isinstance(e, dict):
                        continue
                    if isinstance(e.get("expression"), str):
                        res = parse_expression(e["expression"])
                        for i in res.ids or ([e["expression"]] if not res.valid else []):
                            by_id[i] = by_id.get(i, 0) + 1
                            cl = classify_license(i)
                            by_class[cl] = by_class.get(cl, 0) + 1
                    elif isinstance(e.get("license"), dict):
                        l = e["license"]
                        key = l.get("id") or l.get("name") or "(없음)"
                        key = str(key)
                        by_id[key] = by_id.get(key, 0) + 1
                        cl = classify_license(key)
                        by_class[cl] = by_class.get(cl, 0) + 1
        elif doc.is_spdx:
            for pkg in (doc.data or {}).get("packages") or []:
                if not isinstance(pkg, dict):
                    continue
                total += 1
                val = pkg.get("licenseConcluded") or pkg.get("licenseDeclared")
                if not val or val in ("NOASSERTION", "NONE"):
                    missing += 1
                    continue
                res = parse_expression(str(val))
                for i in res.ids or ([str(val)] if not res.valid else []):
                    by_id[i] = by_id.get(i, 0) + 1
                    cl = classify_license(i)
                    by_class[cl] = by_class.get(cl, 0) + 1
    return {"total": total, "missing": missing,
            "by_id": dict(sorted(by_id.items(), key=lambda kv: (-kv[1], kv[0]))),
            "by_class": dict(sorted(by_class.items(), key=lambda kv: (-kv[1], kv[0]))),
            "copyleft": sum(v for k, v in by_class.items()
                            if k in ("strong-copyleft", "network-copyleft", "weak-copyleft"))}


def completeness_stats(bundle: Bundle) -> dict:
    """NTIA 최소 요소 비슷하게 — 컴포넌트별 채워짐 비율 (CycloneDX 만)."""
    out: dict = {"components": 0, "version": 0, "identifier": 0, "hash": 0, "license": 0,
                 "supplier": 0, "author": 0, "dependency_listed": 0}
    for doc in bundle.all_docs():
        if not doc.is_cyclonedx:
            continue
        d = doc.data or {}
        refs_in_graph: set[str] = set()
        deps = d.get("dependencies")
        if isinstance(deps, list):
            for e in deps:
                if isinstance(e, dict):
                    if isinstance(e.get("ref"), str):
                        refs_in_graph.add(e["ref"])
                    for t in e.get("dependsOn") or []:
                        if isinstance(t, str):
                            refs_in_graph.add(t)
        stack = list(d.get("components") or [])
        while stack:
            c = stack.pop()
            if not isinstance(c, dict):
                continue
            stack.extend(c.get("components") or [])
            out["components"] += 1
            if c.get("version"):
                out["version"] += 1
            if any(c.get(k) for k in ("purl", "cpe", "swid", "omniborId", "swhid")):
                out["identifier"] += 1
            if c.get("hashes"):
                out["hash"] += 1
            if c.get("licenses"):
                out["license"] += 1
            if c.get("supplier"):
                out["supplier"] += 1
            if c.get("authors") or c.get("author"):
                out["author"] += 1
            ref = c.get("bom-ref")
            if isinstance(ref, str) and ref in refs_in_graph:
                out["dependency_listed"] += 1
    return out

