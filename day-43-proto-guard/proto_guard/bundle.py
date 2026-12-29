"""묶음(bundle) — 현재 .proto 들과 선택적 기준선(baseline/)을 읽는다.

	<bundle>/
	  protos/**/*.proto        현재 스키마 (baseline/ 밖의 모든 .proto)
	  baseline/**/*.proto      기준선 (경로를 baseline/ 기준 상대경로로 맞춰 비교)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import ast
from .errors import ParseError
from .lexer import tokenize
from .model import Model, build_model
from .parser import parse

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", "work", ".mypy_cache"}


@dataclass
class Bundle:
    sources: dict[str, str] = field(default_factory=dict)
    nodes: dict[str, ast.FileNode] = field(default_factory=dict)
    errors: dict[str, tuple[str, int, int]] = field(default_factory=dict)
    baseline_sources: dict[str, str] = field(default_factory=dict)
    baseline_nodes: dict[str, ast.FileNode] = field(default_factory=dict)
    baseline_errors: dict[str, tuple[str, int, int]] = field(default_factory=dict)
    source_dir: str | None = None
    model: Model = field(default_factory=Model)
    baseline_model: Model = field(default_factory=Model)
    has_baseline: bool = False
    read_errors: list[tuple[str, str]] = field(default_factory=list)

    def has_anything(self) -> bool:
        return bool(self.sources or self.baseline_sources)


def _iter_proto_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            if name.endswith(".proto"):
                out.append(Path(dirpath) / name)
    return out


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8")


def _parse_into(sources: dict[str, str], nodes: dict[str, ast.FileNode],
                errors: dict[str, tuple[str, int, int]],
                read_errors: list[tuple[str, str]]) -> None:
    for key, text in sources.items():
        try:
            nodes[key] = parse(text, key)
        except ParseError as exc:
            errors[key] = (exc.message, exc.line, exc.col)
            # 토큰만이라도 읽었는지 확인 (BOM/인코딩 오류와 구분)
            try:
                tokenize(text, key)
            except ParseError:
                pass


def build(bundle: Bundle) -> Bundle:
    bundle.nodes.clear()
    bundle.errors.clear()
    bundle.baseline_nodes.clear()
    bundle.baseline_errors.clear()
    _parse_into(bundle.sources, bundle.nodes, bundle.errors, bundle.read_errors)
    _parse_into(bundle.baseline_sources, bundle.baseline_nodes, bundle.baseline_errors,
                bundle.read_errors)
    bundle.model = build_model(bundle.nodes, bundle.errors)
    bundle.baseline_model = build_model(bundle.baseline_nodes, bundle.baseline_errors)
    bundle.has_baseline = bool(bundle.baseline_sources or bundle.baseline_errors)
    return bundle


def load_bundle_dir(path: str | Path) -> Bundle:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"폴더가 아닙니다: {root}")
    bundle = Bundle(source_dir=str(root))
    baseline_root = root / "baseline"
    for file_path in _iter_proto_files(root):
        rel = file_path.relative_to(root).as_posix()
        if rel == "baseline" or rel.startswith("baseline/"):
            continue
        try:
            text = _read_text(file_path)
        except (UnicodeDecodeError, OSError) as exc:
            bundle.read_errors.append((rel, str(exc)))
            continue
        bundle.sources[rel] = text
    if baseline_root.is_dir():
        for file_path in _iter_proto_files(baseline_root):
            rel = file_path.relative_to(baseline_root).as_posix()
            try:
                text = _read_text(file_path)
            except (UnicodeDecodeError, OSError) as exc:
                bundle.read_errors.append(("baseline/" + rel, str(exc)))
                continue
            bundle.baseline_sources[rel] = text
    build(bundle)
    return bundle


def add_source(bundle: Bundle, key: str, text: str, baseline: bool = False) -> None:
    if baseline:
        bundle.baseline_sources[key] = text
    else:
        bundle.sources[key] = text
    build(bundle)


def load_proto_file(bundle: Bundle, path: str | Path, key: str | None = None,
                    baseline: bool = False) -> str:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"파일이 없습니다: {p}")
    text = _read_text(p)
    k = key or p.name
    add_source(bundle, k, text, baseline=baseline)
    return k


def load_baseline_dir(bundle: Bundle, path: str | Path) -> int:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"폴더가 아닙니다: {root}")
    count = 0
    for file_path in _iter_proto_files(root):
        rel = file_path.relative_to(root).as_posix()
        try:
            bundle.baseline_sources[rel] = _read_text(file_path)
        except (UnicodeDecodeError, OSError) as exc:
            bundle.read_errors.append(("baseline/" + rel, str(exc)))
            continue
        count += 1
    build(bundle)
    return count
