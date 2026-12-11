"""읽기 — YAML/JSON 매니페스트를 문서 단위로 펼친다. 파일은 고치지 않는다.

- 여러 문서(`---`), `kind: List`/`items` 를 각각의 리소스로 편다.
- Helm/Jinja 템플릿(`{{ ... }}`)은 렌더하지 않고 건너뛴다(판정하지 않는다고 적는다).
- 같은 문서 안에서 같은 키가 두 번 나오면 기록한다 — PyYAML 은 조용히 마지막 값을 쓴다.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from .model import Bundle, Doc, FileInfo

SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", "venv", "__pycache__", ".pytest_cache",
             "charts"}
YAML_SUFFIXES = {".yaml", ".yml", ".json"}
MAX_BYTES = 8 * 1024 * 1024


def _make_loader(sink: list[str]):
    class DupLoader(yaml.SafeLoader):
        pass

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                None, None, "매핑이어야 합니다", node.start_mark)
        self.flatten_mapping(node)
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark,
                    "해시할 수 없는 키", key_node.start_mark)
            if key in mapping:
                sink.append(str(key))
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping

    DupLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)
    # PyYAML 의 SafeLoader 는 '=' 값(tag:yaml.org,2002:value)을 모른다. 실제 매니페스트에 나온다.
    DupLoader.add_constructor("tag:yaml.org,2002:value",
                              lambda loader, node: loader.construct_scalar(node))
    return DupLoader


def looks_templated(text: str) -> bool:
    return "{{" in text or "{%" in text or "{{-" in text


def iter_files(root: Path) -> tuple[list[Path], list[str]]:
    """(매니페스트 후보, 건너뛴 폴더/이유)."""
    skipped: list[str] = []
    if root.is_file():
        if root.stat().st_size > MAX_BYTES:
            skipped.append(f"{root.name} — {root.stat().st_size / 1048576:.1f}MB 초과")
            return [], skipped
        return [root], skipped
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        parts = set(path.relative_to(root).parts[:-1])
        if parts & SKIP_DIRS:
            continue
        if path.suffix.lower() not in YAML_SUFFIXES:
            continue
        if path.stat().st_size > MAX_BYTES:
            skipped.append(f"{path.relative_to(root)} — {MAX_BYTES // 1048576}MB 초과")
            continue
        files.append(path)
    for name in sorted(SKIP_DIRS):
        candidate = root / name
        if candidate.is_dir():
            skipped.append(f"{name}/ — 라이브러리·캐시 폴더")
    return files, skipped


def _as_docs(payload, rel: str, order: int) -> list[Doc]:
    """`kind: List` · `items` 묶음도 각각의 문서로 편다."""
    if not isinstance(payload, dict):
        return [Doc(order=order, rel=rel, error="문서가 매핑이 아님")]
    if payload.get("kind") == "List" and isinstance(payload.get("items"), list):
        docs: list[Doc] = []
        for item in payload["items"]:
            docs.extend(_as_docs(item, rel, order + len(docs)))
        return docs
    meta = payload.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    labels = meta.get("labels") or {}
    annotations = meta.get("annotations") or {}
    return [Doc(
        order=order,
        rel=rel,
        body=payload,
        api_version=str(payload.get("apiVersion") or ""),
        kind=str(payload.get("kind") or ""),
        name=str(meta.get("name") or ""),
        namespace=str(meta.get("namespace") or ""),
        labels=dict(labels) if isinstance(labels, dict) else {},
        annotations=dict(annotations) if isinstance(annotations, dict) else {},
    )]


def load_bundle(path: str | Path) -> Bundle:
    root = Path(path).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(str(root))
    bundle = Bundle(root=root)
    files, skipped = iter_files(root)
    bundle.notes.extend(skipped)

    order = 0
    for file in files:
        rel = file.name if root.is_file() else str(file.relative_to(root))
        info = FileInfo(rel=rel, bytes=file.stat().st_size)
        bundle.files.append(info)
        try:
            text = file.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            info.error = f"UTF-8 이 아님: {exc}"
            bundle.notes.append(f"{rel} — {info.error}")
            continue
        if looks_templated(text):
            info.templated = True
            bundle.notes.append(f"{rel} — 템플릿({{{{ }}}})이라 렌더 없이 건너뜀")
            continue
        if file.suffix.lower() == ".json":
            try:
                payloads = [json.loads(text)] if text.strip() else []
                dups: list[str] = []
            except json.JSONDecodeError as exc:
                info.error = f"JSON 파싱 실패: {exc.msg} (줄 {exc.lineno})"
                bundle.notes.append(f"{rel} — {info.error}")
                continue
        else:
            dups = []
            try:
                payloads = list(yaml.load_all(text, Loader=_make_loader(dups)))
            except yaml.YAMLError as exc:
                info.error = _short_yaml_error(exc)
                bundle.notes.append(f"{rel} — {info.error}")
                continue
        info.duplicate_keys = sorted(set(dups))
        for payload in payloads:
            if payload is None:
                continue
            docs = _as_docs(payload, rel, order)
            order += len(docs)
            bundle.docs.extend(docs)
            info.documents += len(docs)
        if info.documents == 0:
            info.error = "문서 없음"
            bundle.notes.append(f"{rel} — {info.error}")
    if not bundle.docs and not any(info.error or info.templated for info in bundle.files):
        raise ValueError(f"{root} 에서 매니페스트 문서를 찾지 못했습니다")
    return bundle


def _short_yaml_error(exc: yaml.YAMLError) -> str:
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", str(exc))
    if mark is not None:
        return f"YAML 파싱 실패: {problem} (줄 {mark.line + 1}, 열 {mark.column + 1})"
    return f"YAML 파싱 실패: {problem}"
