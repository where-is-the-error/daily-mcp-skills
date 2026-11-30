"""매니페스트의 요구사항 → 스냅샷 안의 실제 버전."""

from __future__ import annotations

from dataclasses import dataclass

from .models import Dependency, PackageMeta
from .versions import (Requirement, latest_stable, parse_requirement, resolve, sort_versions, try_parse)


@dataclass
class Resolution:
    dep: Dependency
    requirement: Requirement
    resolved: str | None = None
    latest: str | None = None
    available: int = 0
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.resolved is not None

    @property
    def outdated_major(self) -> int | None:
        """해석된 버전과 최신 버전의 major 차이. 비교할 수 없으면 None."""
        if not self.resolved or not self.latest:
            return None
        current, newest = try_parse(self.resolved), try_parse(self.latest)
        if current is None or newest is None:
            return None
        return newest.major - current.major


def requirement_for(dep: Dependency) -> Requirement:
    return parse_requirement(dep.spec, dep.ecosystem)


def resolve_version(meta: PackageMeta, requirement: Requirement) -> str | None:
    versions = sort_versions(meta.version_strings())
    if requirement.kind == "exact":
        wanted = requirement.constraints[0][1]
        if wanted in meta.version_strings():
            return wanted
        # ==1.2.3 처럼 다른 표기로 적혔을 수 있다
        for raw in versions:
            if try_parse(raw) == try_parse(wanted):
                return raw
        return None
    if requirement.kind in {"range", "wildcard"}:
        return resolve(versions, requirement)
    if requirement.kind == "tag" and requirement.target == "latest":
        return meta.latest or latest_stable(versions)
    return None


def resolve_dependency(dep: Dependency, metas: dict[str, PackageMeta]) -> Resolution:
    from .models import canonical_name

    requirement = requirement_for(dep)
    meta = metas.get(canonical_name(dep.name, dep.ecosystem))
    if meta is None:
        return Resolution(dep, requirement, reason="스냅샷 없음 — 확인하지 못했습니다")
    versions = sort_versions(meta.version_strings())
    resolved = resolve_version(meta, requirement)
    latest = meta.latest or latest_stable(versions)
    if resolved is None:
        if requirement.kind in {"git", "url", "path", "alias", "unsupported"}:
            reason = f"{requirement.label()} — 버전으로 풀 수 없습니다"
        elif requirement.kind == "exact":
            reason = f"스냅샷에 {requirement.constraints[0][1]} 버전이 없습니다"
        else:
            reason = "범위를 만족하는 버전이 스냅샷에 없습니다"
        return Resolution(dep, requirement, None, latest, len(versions), reason)
    return Resolution(dep, requirement, resolved, latest, len(versions), "해석됨")
