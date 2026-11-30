"""자료 모양 — 매니페스트의 의존성, 레지스트리 스냅샷, 발견된 항목."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

ECOSYSTEMS = {"npm": "npm", "pypi": "PyPI"}


def canonical_name(name: str, ecosystem: str) -> str:
    text = (name or "").strip()
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", text).lower()
    return text.lower()


def canonical_ecosystem(value: str) -> str:
    lowered = (value or "").strip().lower()
    if lowered in {"npm", "node", "javascript", "js"}:
        return "npm"
    if lowered in {"pypi", "pip", "python"}:
        return "pypi"
    raise ValueError(f"생태계는 npm 또는 pypi 여야 합니다: {value!r}")


# ---------------------------------------------------------------- 매니페스트

@dataclass
class Dependency:
    name: str
    ecosystem: str
    spec: str
    kind: str = "runtime"          # runtime | dev | optional | peer | group
    source: str = ""               # "package.json#dependencies"
    extras: tuple[str, ...] = ()
    marker: str = ""
    line: int = 0

    @property
    def key(self) -> str:
        return f"{self.ecosystem}:{canonical_name(self.name, self.ecosystem)}"

    def label(self) -> str:
        return f"{self.name}@{self.spec}" if self.spec else self.name


@dataclass
class Manifest:
    ecosystem: str
    path: str = ""
    deps: list[Dependency] = field(default_factory=list)
    project_name: str = ""
    python_version: str = ""
    node_version: str = ""
    project_license: str = ""
    private: bool = False
    notes: list[str] = field(default_factory=list)
    has_lockfile: bool = False

    def runtime(self) -> list[Dependency]:
        return [dep for dep in self.deps if dep.kind == "runtime"]

    def by_kind(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for dep in self.deps:
            counts[dep.kind] = counts.get(dep.kind, 0) + 1
        return counts


# ---------------------------------------------------------------- 스냅샷

@dataclass
class Advisory:
    id: str
    summary: str = ""
    severity: str = "UNKNOWN"        # CRITICAL | HIGH | MODERATE | LOW | UNKNOWN
    aliases: list[str] = field(default_factory=list)
    fixed: str = ""                  # 이 패키지에서 처음 고쳐진 버전
    withdrawn: bool = False
    malware: bool = False
    url: str = ""

    def rank(self) -> int:
        return {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}.get(self.severity.upper(), 0)


@dataclass
class VersionInfo:
    version: str
    published_at: str = ""           # ISO 8601
    deprecated: str = ""             # npm deprecated 메시지 ("" 이면 아님)
    license: str = ""                # 레지스트리가 말하는 라이선스
    licenses_depsdev: list[str] = field(default_factory=list)
    yanked: bool = False
    install_scripts: dict[str, str] = field(default_factory=dict)
    maintainers: int = 0
    dependencies: int = 0
    unpacked_size: int = 0
    requires_python: str = ""
    prerelease: bool = False
    advisory_checked: bool = False   # 이 버전을 OSV 에 실제로 물어봤는가
    advisories: list[Advisory] = field(default_factory=list)

    def published_dt(self) -> datetime | None:
        return parse_time(self.published_at)


@dataclass
class PackageMeta:
    ecosystem: str
    name: str
    fetched_at: str = ""
    sources: list[str] = field(default_factory=list)
    registry_url: str = ""
    latest: str = ""
    repository: str = ""
    versions: list[VersionInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    downloads_last_month: int = 0

    def version(self, value: str) -> VersionInfo | None:
        for item in self.versions:
            if item.version == value:
                return item
        return None

    def version_strings(self) -> list[str]:
        return [item.version for item in self.versions]

    def newest(self) -> VersionInfo | None:
        return self.version(self.latest) if self.latest else (self.versions[-1] if self.versions else None)


def parse_time(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def days_between(earlier: str, later: datetime) -> int | None:
    start = parse_time(earlier)
    if start is None:
        return None
    return int((later - start).total_seconds() // 86400)
