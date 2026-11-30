"""매니페스트 읽기 — package.json · requirements.txt · pyproject.toml.

읽는 것: 어떤 패키지를, 어떤 범위로, 어느 묶음(runtime/dev/optional/peer)에 두었는지.
읽지 않는 것: lockfile 안의 실제 설치 그래프(형식이 여섯 가지라 여기서는 세지 않는다),
`-r other.txt` 로 이어지는 다른 파일(있다고만 적는다).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import Dependency, Manifest, canonical_ecosystem, canonical_name

try:  # Python 3.11+
    import tomllib  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")
_PY_REQ = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._\-]*)\s*(?:\[(?P<extras>[^\]]*)\])?\s*"
    r"(?P<spec>[^;#]*)?\s*(?:;\s*(?P<marker>.+))?\s*$"
)


class ManifestError(ValueError):
    pass


LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
             "poetry.lock", "uv.lock", "Pipfile.lock", "pdm.lock")


def detect(path: str | Path, text: str | None = None) -> Manifest:
    """파일 이름으로 형식을 정하고 읽는다. text 를 주면 그 내용을 쓴다."""
    target = Path(path) if not isinstance(path, Path) else path
    name = target.name.lower()
    content = text if text is not None else target.read_text(encoding="utf-8")
    if name == "package.json":
        manifest = read_package_json(content, str(path))
    elif name == "pyproject.toml":
        manifest = read_pyproject(content, str(path))
    elif name.endswith(".txt") or name.endswith(".in"):
        manifest = read_requirements(content, str(path))
    else:
        raise ManifestError(f"읽을 줄 모르는 매니페스트: {path}")
    manifest.has_lockfile = _has_lockfile(target, manifest, inline=text is not None)
    return manifest


def _has_lockfile(target: Path, manifest: Manifest, inline: bool) -> bool:
    """같은 폴더의 lock 파일, 또는 모두 정확히 고정된 requirements 는 잠긴 것으로 본다."""
    if inline:
        return False
    folder = target.parent
    if any((folder / name).exists() for name in LOCKFILES):
        return True
    if manifest.ecosystem == "pypi" and manifest.deps:
        from .versions import parse_requirement

        return all(parse_requirement(dep.spec, "pypi").kind == "exact" for dep in manifest.deps)
    return False


# ---------------------------------------------------------------- npm

def read_package_json(text: str, path: str = "package.json") -> Manifest:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ManifestError(f"package.json 이 JSON 이 아닙니다: {exc}") from exc
    if not isinstance(document, dict):
        raise ManifestError("package.json 의 최상위가 객체가 아닙니다")

    manifest = Manifest(ecosystem="npm", path=path,
                        project_name=str(document.get("name") or ""),
                        project_license=str(document.get("license") or ""),
                        private=bool(document.get("private")))
    engines = document.get("engines") or {}
    if isinstance(engines, dict):
        manifest.node_version = str(engines.get("node") or "")

    bundles = (("dependencies", "runtime"), ("devDependencies", "dev"),
               ("optionalDependencies", "optional"), ("peerDependencies", "peer"))
    for key, kind in bundles:
        block = document.get(key) or {}
        if not isinstance(block, dict):
            manifest.notes.append(f"{key} 가 객체가 아닙니다 — 건너뜀")
            continue
        for dep_name, spec in block.items():
            if not isinstance(spec, str):
                spec = str(spec)
            manifest.deps.append(Dependency(name=dep_name, ecosystem="npm", spec=spec.strip(),
                                            kind=kind, source=f"{Path(path).name}#{key}" if False else f"{path}#{key}"))
    if not manifest.deps:
        manifest.notes.append("의존성이 하나도 없습니다")
    return manifest


# ---------------------------------------------------------------- Python

def read_requirements(text: str, path: str = "requirements.txt") -> Manifest:
    manifest = Manifest(ecosystem="pypi", path=path)
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith(("-r ", "--requirement", "-c ", "--constraint", "-e ", "--editable")):
            manifest.notes.append(f"{path}:{number} — 이어지는 파일/편집 모드({line})는 따라가지 않습니다")
            continue
        if line.startswith(("--index-url", "--no-index", "--extra-index-url", "--find-links")):
            manifest.notes.append(f"{path}:{number} — 인덱스 설정({line.split()[0]})는 의존성으로 세지 않습니다")
            continue
        if line.startswith("--"):
            continue
        # 해시·백슬래시 이어쓰기
        hash_match = re.search(r"\s+--hash=\S+", line)
        if hash_match:
            line = line[: hash_match.start()].strip()
        line = line.rstrip("\\").strip()
        marker = ""
        if ";" in line:
            head, marker = line.split(";", 1)
            line = head.strip()
            marker = marker.strip()
        line = re.sub(r"\s+#.*$", "", line).strip()
        if not line:
            continue
        match = _PY_REQ.match(line)
        if not match:
            manifest.notes.append(f"{path}:{number} — 해석하지 못했습니다: {line!r}")
            continue
        extras = tuple(item.strip() for item in (match.group("extras") or "").split(",") if item.strip())
        manifest.deps.append(Dependency(
            name=match.group("name"), ecosystem="pypi",
            spec=(match.group("spec") or "").strip(),
            kind="runtime", extras=extras, marker=marker, line=number,
            source=path,
        ))
    return manifest


def read_pyproject(text: str, path: str = "pyproject.toml") -> Manifest:
    if tomllib is None:  # pragma: no cover
        raise ManifestError("pyproject.toml 을 읽으려면 Python 3.11 이상이 필요합니다")
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ManifestError(f"pyproject.toml 이 TOML 이 아닙니다: {exc}") from exc

    manifest = Manifest(ecosystem="pypi", path=path)
    project = document.get("project") or {}
    if isinstance(project, dict):
        manifest.project_name = str(project.get("name") or "")
        license_value = project.get("license")
        if isinstance(license_value, str):
            manifest.project_license = license_value
        elif isinstance(license_value, dict):
            manifest.project_license = str(license_value.get("text") or license_value.get("file") or "")
        requires_python = str(project.get("requires-python") or "")
        if requires_python:
            manifest.python_version = requires_python
        for spec in project.get("dependencies") or []:
            _add_pep508(manifest, str(spec), "runtime", f"{path}#project.dependencies")
        optional = project.get("optional-dependencies") or {}
        if isinstance(optional, dict):
            for group, specs in optional.items():
                for spec in specs or []:
                    _add_pep508(manifest, str(spec), "optional", f"{path}#optional[{group}]")

    groups = document.get("dependency-groups") or {}
    if isinstance(groups, dict):
        for group, specs in groups.items():
            for spec in specs or []:
                if isinstance(spec, dict):
                    manifest.notes.append(f"{path}#dependency-groups[{group}] — include/inline 은 따라가지 않습니다")
                    continue
                _add_pep508(manifest, str(spec), "group", f"{path}#dependency-groups[{group}]")

    poetry = ((document.get("tool") or {}).get("poetry") or {})
    if isinstance(poetry, dict) and poetry:
        manifest.notes.append("tool.poetry 의존성은 PEP 621 과 겹칠 수 있어 읽지 않습니다")
        deps = poetry.get("dependencies") or {}
        if isinstance(deps, dict):
            for dep_name, spec in deps.items():
                if dep_name.lower() == "python":
                    manifest.python_version = manifest.python_version or str(spec)
                    continue
                text_spec = spec if isinstance(spec, str) else str((spec or {}).get("version") or "")
                manifest.deps.append(Dependency(name=dep_name, ecosystem="pypi", spec=text_spec.strip(),
                                                kind="runtime", source=f"{path}#tool.poetry.dependencies"))
    if not manifest.deps:
        manifest.notes.append("의존성이 하나도 없습니다")
    return manifest


def _add_pep508(manifest: Manifest, spec: str, kind: str, source: str) -> None:
    text = spec.strip()
    if not text:
        return
    marker = ""
    if ";" in text:
        head, marker = text.split(";", 1)
        text = head.strip()
        marker = marker.strip()
    text = re.sub(r"\s+#.*$", "", text).strip()
    match = _PY_REQ.match(text)
    if not match:
        manifest.notes.append(f"{source} — 해석하지 못했습니다: {spec!r}")
        return
    extras = tuple(item.strip() for item in (match.group("extras") or "").split(",") if item.strip())
    manifest.deps.append(Dependency(name=match.group("name"), ecosystem="pypi",
                                    spec=(match.group("spec") or "").strip(), kind=kind,
                                    extras=extras, marker=marker, source=source))


# ---------------------------------------------------------------- 도우미

def duplicate_groups(manifest: Manifest) -> dict[str, list[Dependency]]:
    """같은 패키지가 여러 묶음에 있는 경우 (정규화한 이름 기준)."""
    buckets: dict[str, list[Dependency]] = {}
    for dep in manifest.deps:
        buckets.setdefault(canonical_name(dep.name, dep.ecosystem), []).append(dep)
    return {name: items for name, items in buckets.items() if len(items) > 1}


def is_valid_name(name: str) -> bool:
    return bool(_NAME_RE.match(name))


def normalize_ecosystem(value: str) -> str:
    return canonical_ecosystem(value)
