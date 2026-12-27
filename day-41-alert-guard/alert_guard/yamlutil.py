"""YAML 읽기 — 중복 키와 줄 번호를 함께 남긴다.

PyYAML 의 `safe_load` 는 같은 매핑에 같은 키가 두 번 있으면 마지막 값을 조용히 남긴다.
Prometheus·Alertmanager 는 마지막 값을 쓰지만, 규칙 파일에서는 `alert`·`expr` 이 두 번 적혀
앞의 것이 사라지는 사고가 난다. 그래서 중복 키를 따로 모으고, 각 값이 몇 번째 줄에서 시작하는지
경로(`("groups", 0, "rules", 2)`)로 찾을 수 있게 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml


@dataclass
class YamlDoc:
    data: Any = None
    error: str | None = None
    error_line: int | None = None
    duplicate_keys: list[tuple[str, int]] = field(default_factory=list)
    lines: dict[tuple, int] = field(default_factory=dict)
    has_bom: bool = False
    has_tab: int | None = None       # 탭으로 시작하는 첫 줄 (1-기반)
    size: int = 0

    @property
    def ok(self) -> bool:
        return self.error is None

    def line(self, *path, default: int | None = None) -> int | None:
        return self.lines.get(tuple(path), default)


class _Loader(yaml.SafeLoader):
    duplicates: list[tuple[str, int]]


def _construct_mapping(loader: _Loader, node: yaml.MappingNode, deep: bool = False) -> dict:
    loader.flatten_mapping(node)
    mapping: dict = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            hash(key)
        except TypeError:
            key = str(key)
        if key in mapping:
            loader.duplicates.append((str(key), key_node.start_mark.line + 1))
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _collect_lines(node: Any, path: tuple, out: dict[tuple, int]) -> None:
    if node is None:
        return
    out[path] = node.start_mark.line + 1
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            key = key_node.value
            if not isinstance(key, (str, int, float, bool, type(None))):
                key = repr(key)
            _collect_lines(value_node, path + (key,), out)
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            _collect_lines(item, path + (index,), out)


def _find_tab(text: str) -> int | None:
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip(" ")
        if stripped.startswith("\t"):
            return number
    return None


def parse_yaml(text: str) -> YamlDoc:
    doc = YamlDoc(size=len(text.encode("utf-8", errors="replace")))
    if text.startswith("\ufeff"):
        doc.has_bom = True
        text = text[1:]
    doc.has_tab = _find_tab(text)
    if not text.strip():
        doc.error = "빈 파일"
        return doc
    loader = _Loader(text)
    loader.duplicates = []
    try:
        node = loader.get_single_node()
        if node is None:
            doc.error = "빈 문서"
            return doc
        _collect_lines(node, (), doc.lines)
        doc.data = loader.construct_document(node)
        doc.duplicate_keys = list(loader.duplicates)
    except yaml.YAMLError as exc:
        doc.error = _short_yaml_error(exc)
        mark = getattr(exc, "problem_mark", None)
        if mark is not None:
            doc.error_line = mark.line + 1
    finally:
        loader.dispose()
    return doc


def _short_yaml_error(exc: yaml.YAMLError) -> str:
    problem = getattr(exc, "problem", None)
    context = getattr(exc, "context", None)
    mark = getattr(exc, "problem_mark", None)
    parts = []
    if context:
        parts.append(str(context))
    if problem:
        parts.append(str(problem))
    if mark is not None:
        parts.append(f"줄 {mark.line + 1}, 열 {mark.column + 1}")
    return " · ".join(parts) if parts else str(exc).splitlines()[0]
