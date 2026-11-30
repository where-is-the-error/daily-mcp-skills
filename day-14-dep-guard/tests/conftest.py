"""테스트 도우미 — 스냅샷과 매니페스트를 손으로 만들고, 규칙 하나만 걸러 본다."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from dep_guard import spdx
from dep_guard.audit import check_dependency
from dep_guard.models import (Advisory, Dependency, Manifest, PackageMeta, VersionInfo)
from dep_guard.store import Store

TODAY = datetime(2026, 11, 30, tzinfo=timezone.utc)


def ver(version: str, *, published: str = "2025-01-01T00:00:00Z", license: str = "MIT",
        deprecated: str = "", yanked: bool = False, scripts: dict | None = None,
        maintainers: int = 3, dependencies: int = 2, size: int = 100_000,
        requires_python: str = "", prerelease: bool = False,
        advisories: list[Advisory] | None = None, checked: bool = True,
        depsdev: list[str] | None = None) -> VersionInfo:
    return VersionInfo(
        version=version,
        published_at=published,
        deprecated=deprecated,
        license=license,
        licenses_depsdev=list(depsdev or []),
        yanked=yanked,
        install_scripts=dict(scripts or {}),
        maintainers=maintainers,
        dependencies=dependencies,
        unpacked_size=size,
        requires_python=requires_python,
        prerelease=prerelease,
        advisory_checked=checked,
        advisories=list(advisories or []),
    )


def adv(ident: str = "GHSA-aaaa-bbbb-cccc", severity: str = "HIGH", fixed: str = "",
        summary: str = "테스트 조언", malware: bool = False, withdrawn: bool = False) -> Advisory:
    return Advisory(id=ident, summary=summary, severity=severity, fixed=fixed,
                    malware=malware, withdrawn=withdrawn)


def pkg(name: str = "widget", ecosystem: str = "npm", versions: list[VersionInfo] | None = None,
        *, latest: str = "", repository: str = "https://github.com/example/widget",
        downloads: int = 50_000, notes: list[str] | None = None) -> PackageMeta:
    items = versions or [ver("1.0.0")]
    return PackageMeta(
        ecosystem=ecosystem,
        name=name,
        fetched_at="2026-11-29T00:00:00Z",
        sources=["registry"],
        latest=latest or items[-1].version,
        repository=repository,
        versions=items,
        downloads_last_month=downloads,
        notes=list(notes or []),
    )


def dep(name: str = "widget", spec: str = "", ecosystem: str = "npm",
        kind: str = "runtime", extras: tuple[str, ...] = (), marker: str = "") -> Dependency:
    spec = spec or ("^1.0.0" if ecosystem == "npm" else "==1.0.0")
    return Dependency(name=name, ecosystem=ecosystem, spec=spec, kind=kind,
                      source="(test)", extras=extras, marker=marker)


def manifest(deps: list[Dependency] | None = None, ecosystem: str = "npm", *,
             path: str = "package.json", lock: bool = False, python_version: str = "",
             project_license: str = "MIT") -> Manifest:
    return Manifest(ecosystem=ecosystem, path=path, deps=list(deps or []),
                    has_lockfile=lock, python_version=python_version,
                    project_license=project_license)


def finding_ids(rule_id: str, dependency: Dependency, meta: PackageMeta | None,
                **kwargs) -> list[str]:
    report = check_dependency(dependency, meta, today=kwargs.pop("today", TODAY), **kwargs)
    return [item.message for item in report.findings if item.rule == rule_id]


def hit(rule_id: str, dependency: Dependency, meta: PackageMeta | None, **kwargs) -> bool:
    return bool(finding_ids(rule_id, dependency, meta, **kwargs))


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "packages")


@pytest.fixture
def save(store):
    def _save(meta: PackageMeta) -> PackageMeta:
        store.save(meta)
        return meta

    return _save


@pytest.fixture
def policy() -> spdx.Policy:
    return spdx.Policy()
