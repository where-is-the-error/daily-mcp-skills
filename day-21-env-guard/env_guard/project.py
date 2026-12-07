"""env-guard 프로젝트 읽기 — 폴더 하나를 주면 층을 전부 세운다."""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import code, settings
from .dotenv import parse_dotenv
from .model import (
    CONFIGMAP, EXAMPLE, LOCAL, SECRET, STORE, WORKLOAD, Layer, Project,
)
from .store import parse_store

DOTENV_PREFIX = ".env"
COMPOSE_NAMES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
STORE_NAMES = ("env-guard.store.json", "secret-inventory.json", "secrets.inventory.json")


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _dotenv_kind(name: str) -> str:
    lowered = name.lower()
    if any(t in lowered for t in (".example", ".sample", ".template", ".dist", ".defaults")):
        return EXAMPLE
    return LOCAL


def load_project(target: str | Path, store: str | Path | None = None, env: str | None = None) -> Project:
    p = Path(target)
    if not p.exists():
        raise FileNotFoundError(str(target))
    if p.is_file():
        return load_files([p], store=store, env=env)
    root = p
    files = [f for f in sorted(root.rglob("*")) if f.is_file() and not any(
        part in code.SKIP_DIRS for part in f.relative_to(root).parts)]
    proj = Project(root=str(root))
    proj.files = [_rel(f, root) for f in files]
    _ingest(proj, root, files)
    if store:
        _add_store(proj, Path(store))
    else:
        for name in STORE_NAMES:
            candidate = root / name
            if candidate.is_file():
                _add_store(proj, candidate)
                break
    if env:
        proj.git["target_env"] = env
    _git_info(proj, root)
    return proj


def load_files(paths: list[Path], store: str | Path | None = None, env: str | None = None) -> Project:
    root = paths[0].resolve().parent if paths else Path(".")
    proj = Project(root=str(root))
    proj.files = [p.name for p in paths]
    _ingest(proj, root, paths)
    if store:
        _add_store(proj, Path(store))
    if env:
        proj.git["target_env"] = env
    return proj


def _ingest(proj: Project, root: Path, files: list[Path]) -> None:
    for path in files:
        name = path.name
        lowered = name.lower()
        rel = _rel(path, root)
        if lowered.startswith(DOTENV_PREFIX) and path.is_file():
            try:
                with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                    text = fh.read()
            except OSError:
                continue
            proj.layers.append(parse_dotenv(text, rel, _dotenv_kind(name), name=name))
            continue
        if lowered in COMPOSE_NAMES or (lowered.startswith(("docker-compose", "compose.")) and lowered.endswith((".yml", ".yaml"))):
            text = _read(path)
            if text is None:
                continue
            layer, usages = settings.parse_compose(text, rel)
            proj.layers.append(layer)
            proj.usages.extend(usages)
            continue
        if lowered.startswith("dockerfile") or lowered.endswith(".dockerfile"):
            text = _read(path)
            if text is not None:
                proj.layers.append(settings.parse_dockerfile(text, rel))
            continue
        if path.suffix.lower() in (".yml", ".yaml"):
            text = _read(path)
            if text is None:
                continue
            is_workflow = ".github/workflows" in rel.replace("\\", "/")
            if is_workflow:
                layer, notes = settings.parse_workflow(text, rel)
                proj.layers.append(layer)
                proj.code_notes.extend(notes)
            elif _looks_k8s(text):
                layers, refs, usages = settings.parse_k8s(text, rel)
                proj.layers.extend(layers)
                proj.refs.extend(refs)
                proj.usages.extend(usages)
            continue
        if lowered == ".gitignore":
            proj.git["gitignore"] = settings.parse_gitignore(_read(path) or "")
            continue
        lang = code.language_of(path)
        if lang:
            usages, notes = code.scan_source(path, rel)
            proj.usages.extend(usages)
            proj.code_notes.extend(notes)


def _looks_k8s(text: str) -> bool:
    for token in ("kind: ConfigMap", "kind: Secret", "kind: Deployment", "kind: StatefulSet",
                  "kind: DaemonSet", "kind: CronJob", "kind: Job", "kind: Pod"):
        if token in text:
            return True
    return False


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > code.MAX_BYTES:
            return None
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            return fh.read()
    except OSError:
        return None


def _add_store(proj: Project, path: Path) -> None:
    text = _read(path)
    if text is None:
        return
    layer = parse_store(text, str(path))
    proj.layers.append(layer)


def _git_info(proj: Project, root: Path) -> None:
    if not (root / ".git").exists():
        return
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"],
                             capture_output=True, text=True, timeout=15, check=False)
        if out.returncode == 0:
            proj.git["tracked"] = [x for x in out.stdout.split("\x00") if x]
    except (OSError, subprocess.SubprocessError):
        pass


def counts(proj: Project) -> dict:
    kinds = {}
    for layer in proj.layers:
        kinds[layer.kind] = kinds.get(layer.kind, 0) + len(layer.entries)
    return {"layers": len(proj.layers), "entries": kinds, "usages": len(proj.usages),
            "refs": len(proj.refs), "code_notes": len(proj.code_notes)}
