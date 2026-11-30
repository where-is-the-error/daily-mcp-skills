"""스냅샷 저장소 — 레지스트리에서 받은 사실을 파일 하나로 붙잡아 둔다.

왜 스냅샷인가: 같은 매니페스트를 두 번 재면 같은 답이 나와야 한다. 레지스트리는
그 사이에도 바뀌고, OSV 는 조언을 더한다. 그래서 **받은 시각을 적어 두고** 그 사실로만 잰다.

    data/packages/npm/express.json
    data/packages/pypi/urllib3.json

`python -m dep_guard.fetch npm express` 가 이 파일을 만든다 (네트워크 사용).
MCP 서버와 CLI 는 이 파일만 읽는다 — 검사 중에 네트워크로 나가지 않는다.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict
from pathlib import Path

from .models import Advisory, PackageMeta, VersionInfo, canonical_ecosystem, canonical_name

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "data" / "packages"


def _safe(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    return cleaned.strip("._") or "package"


class Store:
    def __init__(self, root: str | Path | None = None):
        value = root or os.environ.get("DEP_GUARD_DATA") or DEFAULT_ROOT
        self.root = Path(value)

    # -------------------------------------------------- 경로
    def dir_for(self, ecosystem: str) -> Path:
        return self.root / canonical_ecosystem(ecosystem)

    def path_for(self, ecosystem: str, name: str) -> Path:
        eco = canonical_ecosystem(ecosystem)
        return self.dir_for(eco) / (canonical_name(name, eco) + ".json")

    # -------------------------------------------------- 읽기/쓰기
    def exists(self, ecosystem: str, name: str) -> bool:
        return self.path_for(ecosystem, name).exists()

    def load(self, ecosystem: str, name: str) -> PackageMeta | None:
        path = self.path_for(ecosystem, name)
        if not path.exists():
            return None
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        return from_dict(document)

    def save(self, meta: PackageMeta) -> Path:
        path = self.path_for(meta.ecosystem, meta.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(to_dict(meta), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return path

    def names(self, ecosystem: str) -> list[str]:
        folder = self.dir_for(ecosystem)
        if not folder.exists():
            return []
        return sorted(path.stem for path in folder.glob("*.json"))

    def stats(self) -> dict[str, int]:
        return {eco: len(self.names(eco)) for eco in ("npm", "pypi")}

    def missing(self, ecosystem: str, names: list[str]) -> list[str]:
        return [name for name in names if not self.exists(ecosystem, name)]


STORE = Store()


# ---------------------------------------------------------------- 직렬화

def to_dict(meta: PackageMeta) -> dict:
    document = {
        "ecosystem": meta.ecosystem,
        "name": meta.name,
        "fetched_at": meta.fetched_at,
        "sources": list(meta.sources),
        "registry_url": meta.registry_url,
        "latest": meta.latest,
        "repository": meta.repository,
        "downloads_last_month": meta.downloads_last_month,
        "notes": list(meta.notes),
        "versions": [],
    }
    for item in meta.versions:
        document["versions"].append({
            "version": item.version,
            "published_at": item.published_at,
            "deprecated": item.deprecated,
            "license": item.license,
            "licenses_depsdev": list(item.licenses_depsdev),
            "yanked": item.yanked,
            "install_scripts": dict(item.install_scripts),
            "maintainers": item.maintainers,
            "dependencies": item.dependencies,
            "unpacked_size": item.unpacked_size,
            "requires_python": item.requires_python,
            "prerelease": item.prerelease,
            "advisory_checked": item.advisory_checked,
            "advisories": [asdict(advisory) for advisory in item.advisories],
        })
    return document


def from_dict(document: dict) -> PackageMeta:
    meta = PackageMeta(
        ecosystem=document.get("ecosystem", "npm"),
        name=document.get("name", ""),
        fetched_at=document.get("fetched_at", ""),
        sources=list(document.get("sources") or []),
        registry_url=document.get("registry_url", ""),
        latest=document.get("latest", ""),
        repository=document.get("repository", ""),
        downloads_last_month=int(document.get("downloads_last_month") or 0),
        notes=list(document.get("notes") or []),
    )
    for item in document.get("versions") or []:
        advisories = [Advisory(**advisory) for advisory in item.get("advisories") or []]
        meta.versions.append(VersionInfo(
            version=str(item.get("version", "")),
            published_at=item.get("published_at", ""),
            deprecated=item.get("deprecated", "") or "",
            license=item.get("license", "") or "",
            licenses_depsdev=list(item.get("licenses_depsdev") or []),
            yanked=bool(item.get("yanked")),
            install_scripts=dict(item.get("install_scripts") or {}),
            maintainers=int(item.get("maintainers") or 0),
            dependencies=int(item.get("dependencies") or 0),
            unpacked_size=int(item.get("unpacked_size") or 0),
            requires_python=item.get("requires_python", "") or "",
            prerelease=bool(item.get("prerelease")),
            advisory_checked=bool(item.get("advisory_checked")),
            advisories=advisories,
        ))
    return meta
