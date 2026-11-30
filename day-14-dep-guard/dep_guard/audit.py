"""여러 의존성을 한 번에 재고, 하나의 판정으로 줄인다 — 그리고 가까운 안전 버전을 찾는다.

점수는 편의다. 판단은 `근거 문장`이 한다: 모든 발견 항목에 그 패키지의 실제 숫자가 들어간다.
판정은 셋뿐이다 — 막음(설치 전에 고칠 것) / 보류(사람이 봐야 함) / 통과.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import rules as rules_module
from . import spdx
from .models import Dependency, Manifest, PackageMeta, VersionInfo, canonical_name
from .resolve import Resolution, resolve_dependency
from .store import Store
from .versions import Requirement, is_prerelease, parse_requirement, try_parse

WEIGHTS = {rules_module.BLOCK: 6, rules_module.WARN: 3, rules_module.INFO: 1}


@dataclass
class Finding:
    rule: str
    severity: str
    chapter: str
    name: str
    version: str
    message: str
    fine_when: str = ""

    def line(self) -> str:
        return f"[{rules_module.SEVERITY_LABEL.get(self.severity, self.severity)}] {self.message}"


@dataclass
class DepReport:
    dep: Dependency
    resolution: Resolution
    findings: list[Finding] = field(default_factory=list)
    evaluated: int = 0
    passed_weight: int = 0
    total_weight: int = 0

    @property
    def score(self) -> int:
        if self.total_weight == 0:
            return 0
        return int(round(100 * self.passed_weight / self.total_weight))

    @property
    def verdict(self) -> str:
        return verdict_of(self.findings)

    def count(self, severity: str) -> int:
        return sum(1 for item in self.findings if item.severity == severity)


@dataclass
class AuditResult:
    manifest: Manifest
    reports: list[DepReport] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    policy: spdx.Policy = field(default_factory=spdx.Policy)
    checked_at: str = ""

    @property
    def findings(self) -> list[Finding]:
        out: list[Finding] = []
        for report in self.reports:
            out.extend(report.findings)
        return out

    @property
    def score(self) -> int:
        total = sum(report.total_weight for report in self.reports)
        if total == 0:
            return 0
        return int(round(100 * sum(report.passed_weight for report in self.reports) / total))

    @property
    def verdict(self) -> str:
        return verdict_of(self.findings)

    def count(self, severity: str) -> int:
        return sum(1 for item in self.findings if item.severity == severity)

    def blocking(self) -> list[Finding]:
        return [item for item in self.findings if item.severity == rules_module.BLOCK]

    def by_dep(self) -> dict[str, DepReport]:
        return {canonical_name(report.dep.name, report.dep.ecosystem): report for report in self.reports}


def verdict_of(findings: list[Finding]) -> str:
    severities = {item.severity for item in findings}
    if rules_module.BLOCK in severities:
        return "막음"
    if rules_module.WARN in severities:
        return "보류"
    return "통과"


def _ctx(dep: Dependency, meta: PackageMeta | None, resolution: Resolution,
         policy: spdx.Policy, today: datetime, manifest: Manifest | None) -> rules_module.Ctx:
    info = meta.version(resolution.resolved) if (meta and resolution.resolved) else None
    latest = meta.newest() if meta else None
    project_python = ""
    if manifest is not None:
        project_python = _project_python(manifest)
    return rules_module.Ctx(
        dep=dep, requirement=resolution.requirement, resolution=resolution, meta=meta,
        info=info, latest=latest, policy=policy, today=today, manifest=manifest,
        project_python=project_python, downloads=(meta.downloads_last_month if meta else 0),
    )


def _project_python(manifest: Manifest) -> str:
    text = (manifest.python_version or "").strip()
    if not text:
        return ""
    import re

    match = re.search(r"(\d+\.\d+)", text)
    return match.group(1) if match else ""


def check_dependency(dep: Dependency, meta: PackageMeta | None, policy: spdx.Policy | None = None,
                     today: datetime | None = None, manifest: Manifest | None = None) -> DepReport:
    policy = policy or spdx.Policy()
    today = today or datetime.now(timezone.utc)
    requirement = parse_requirement(dep.spec, dep.ecosystem)
    requirements = {canonical_name(dep.name, dep.ecosystem): meta} if meta is not None else {}
    resolution = resolve_dependency(dep, requirements) if meta is not None else Resolution(
        dep, requirement, reason="스냅샷 없음 — 확인하지 못했습니다")
    ctx = _ctx(dep, meta, resolution, policy, today, manifest)
    report = DepReport(dep=dep, resolution=resolution)
    for rule, function in rules_module.REGISTRY:
        try:
            message = function(ctx)
        except Exception:  # 규칙 하나가 죽어도 나머지는 계속 잰다
            message = None
        if message is None:
            continue
        report.evaluated += 1
        weight = WEIGHTS[rule.severity]
        report.total_weight += weight
        if message == "":
            report.passed_weight += weight
            continue
        report.findings.append(Finding(rule.id, rule.severity, rule.chapter, dep.name,
                                       resolution.resolved or dep.spec, message, rule.fine_when))
    return report


def audit(manifest: Manifest, store: Store, policy: spdx.Policy | None = None,
          today: datetime | None = None) -> AuditResult:
    policy = policy or spdx.Policy(project_license=manifest.project_license or "MIT")
    today = today or datetime.now(timezone.utc)
    result = AuditResult(manifest=manifest, policy=policy,
                         checked_at=today.replace(microsecond=0).isoformat())
    metas: dict[str, PackageMeta] = {}
    for dep in manifest.deps:
        key = canonical_name(dep.name, dep.ecosystem)
        if key in metas:
            continue
        meta = store.load(dep.ecosystem, dep.name)
        if meta is not None:
            metas[key] = meta
        else:
            result.missing.append(dep.name)
    for dep in manifest.deps:
        meta = metas.get(canonical_name(dep.name, dep.ecosystem))
        result.reports.append(check_dependency(dep, meta, policy, today, manifest))
    seen: list[str] = []
    for name in result.missing:
        if name not in seen:
            seen.append(name)
    result.missing = seen
    _dedupe_project_rules(result)
    return result


PROJECT_LEVEL_RULES = {"missing-lockfile"}


def _dedupe_project_rules(result: AuditResult) -> None:
    """매니페스트 전체에 한 번이면 되는 규칙은 첫 의존성에만 남긴다."""
    kept: set[str] = set()
    for report in result.reports:
        pruned: list[Finding] = []
        for finding in report.findings:
            if finding.rule in PROJECT_LEVEL_RULES:
                if finding.rule in kept:
                    report.total_weight -= WEIGHTS[finding.severity]
                    report.passed_weight += WEIGHTS[finding.severity]
                    continue
                kept.add(finding.rule)
            pruned.append(finding)
        report.findings = pruned


# ---------------------------------------------------------------- 다음 버전

@dataclass
class UpgradeStep:
    version: str
    same_major: bool
    published_at: str
    advisories: int
    license: str
    notes: list[str] = field(default_factory=list)


def _safe_version(info: VersionInfo, policy: spdx.Policy) -> tuple[bool, list[str]]:
    notes: list[str] = []
    ok = True
    if info.yanked:
        notes.append("yanked")
        ok = False
    if info.prerelease:
        notes.append("사전판")
        ok = False
    if not info.advisory_checked:
        notes.append("취약점 미확인")
        ok = False
    if info.deprecated:
        notes.append("deprecated")
        ok = False
    open_items = [item for item in info.advisories if not item.withdrawn and not item.fixed]
    if open_items:
        notes.append(f"고칠 수 없는 조언 {len(open_items)}건")
        ok = False
    fixed_items = [item for item in info.advisories if not item.withdrawn and item.fixed]
    if fixed_items:
        notes.append(f"조언 {len(fixed_items)}건")
        ok = False
    text = info.license or " AND ".join(info.licenses_depsdev)
    if text:
        verdict = spdx.evaluate(text, policy)
        if verdict.status == "block":
            notes.append(f"라이선스 {verdict.spdx}")
            ok = False
    return ok, notes


def fix_hints(meta: PackageMeta, current: str) -> list[tuple[str, bool]]:
    """지금 버전에 걸린 조언들이 말하는 '고친 버전' 중 현재보다 위의 것 — (버전, 스냅샷에 있음)."""
    info = meta.version(current)
    if info is None:
        return []
    base = try_parse(current)
    if base is None:
        return []
    found: dict[str, bool] = {}
    for advisory in info.advisories:
        if not advisory.fixed or advisory.withdrawn:
            continue
        fixed = try_parse(advisory.fixed)
        if fixed is None or fixed <= base:
            continue
        present = meta.version(advisory.fixed) is not None
        found[advisory.fixed] = found.get(advisory.fixed, present) or present
    return sorted(found.items(), key=lambda pair: try_parse(pair[0]))  # type: ignore[arg-type]


def upgrade_path(meta: PackageMeta, current: str, policy: spdx.Policy | None = None,
                 limit: int = 3) -> tuple[list[UpgradeStep], list[UpgradeStep]]:
    """(같은 major 안의 안전 버전, major 를 넘는 안전 버전) — 가까운 순."""
    policy = policy or spdx.Policy()
    base = try_parse(current)
    same: list[UpgradeStep] = []
    major: list[UpgradeStep] = []
    for info in meta.versions:
        version = try_parse(info.version)
        if version is None or base is None:
            continue
        if version <= base:
            continue
        ok, notes = _safe_version(info, policy)
        if not ok:
            continue
        step = UpgradeStep(version=info.version, same_major=(version.major == base.major),
                           published_at=info.published_at, advisories=len(info.advisories),
                           license=info.license, notes=notes)
        (same if step.same_major else major).append(step)
    same.sort(key=lambda step: try_parse(step.version))  # type: ignore[arg-type]
    major.sort(key=lambda step: try_parse(step.version))  # type: ignore[arg-type]
    return same[:limit], major[:limit]
