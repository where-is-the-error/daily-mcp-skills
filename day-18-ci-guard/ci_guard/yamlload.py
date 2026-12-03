"""YAML 읽기 — 워크플로 파일에서 '값'과 '그 값이 있는 줄'을 같이 꺼낸다.

PyYAML 기본 로더를 그대로 쓰지 않는 이유가 셋이다.

  1. YAML 1.1 은 `on:` 을 True 로 읽는다. 워크플로의 트리거 키가 통째로 사라지고,
     그 뒤로는 "트리거를 알 수 없음"이라는 엉뚱한 판정이 나온다.
     (그래서 여기서는 true/false 만 불리언으로 읽고 on/off/yes/no 는 글자로 읽는다.)
  2. 같은 키가 한 파일에 두 번 나오면 조용히 뒤엣것이 이긴다. 권한을 두 번 적어
     앞의 것을 덮어쓰는 사고가 여기서 시작한다 — 그래서 겹친 키를 세어 둔다.
  3. 리포트에 "몇 번째 줄"을 적으려면 값마다 줄 번호가 필요하다.

그래서 SafeLoader 의 노드 트리를 직접 훑어 (a) 값, (b) 키 줄, (c) 값 줄,
(d) 겹친 키, (e) 병합 키·앵커 같은 형식 메모를 한 번에 모은다.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class YamlError(ValueError):
    """워크플로 YAML 로 읽을 수 없을 때 — 이유를 그대로 보고한다."""


TRUE_WORDS = {"true", "True", "TRUE"}
FALSE_WORDS = {"false", "False", "FALSE"}
BOOL_ONLY = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")


class _WorkflowLoader(yaml.SafeLoader):
    """불리언 해석만 좁힌 SafeLoader (on/off/yes/no 를 글자로 남긴다)."""


_WorkflowLoader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_WorkflowLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", BOOL_ONLY, list("tTfF")
)


@dataclass
class Loaded:
    """YAML 한 파일을 값과 줄 번호로 나눠 담은 것."""

    data: Any = None
    lines: dict[str, int] = field(default_factory=dict)      # 값이 시작하는 줄 (1부터)
    key_lines: dict[str, int] = field(default_factory=dict)  # 키가 있는 줄 (1부터)
    dup_keys: list[tuple[str, str, int]] = field(default_factory=list)  # (경로, 키, 줄)
    notes: list[str] = field(default_factory=list)
    documents: int = 0
    merges: int = 0
    aliases: int = 0


def path_key(path: tuple[Any, ...]) -> str:
    """('jobs', 'build', 'steps', 0, 'run') -> 'jobs.build.steps[0].run'"""
    out = ""
    for part in path:
        if isinstance(part, int):
            out += f"[{part}]"
        elif out:
            out += f".{part}"
        else:
            out = str(part)
    return out


def _scalar(node: yaml.ScalarNode) -> Any:
    tag = node.tag
    value = node.value
    if tag == "tag:yaml.org,2002:str" or tag == "":
        return value
    if tag == "tag:yaml.org,2002:null":
        return None
    if tag == "tag:yaml.org,2002:bool":
        return value in TRUE_WORDS
    if tag == "tag:yaml.org,2002:int":
        try:
            return int(value.replace("_", ""), 0)
        except ValueError:
            return value
    if tag == "tag:yaml.org,2002:float":
        try:
            return float(value.replace("_", ""))
        except ValueError:
            return value
    # timestamp·binary 등은 글자 그대로 둔다 — 워크플로에서 날짜는 대개 글자다.
    return value


def _convert(node: yaml.Node, path: tuple[Any, ...], out: Loaded,
             cache: dict[int, Any], active: set[int], record: bool = True) -> Any:
    if node is None:
        return None
    ident = id(node)
    if ident in active:
        out.notes.append(f"{path_key(path)}: 순환 참조(&/*) — 글자로 바꿔 적었습니다")
        return "<순환 참조>"
    if ident in cache:
        out.aliases += 1
        return cache[ident]

    line = node.start_mark.line + 1
    if isinstance(node, yaml.ScalarNode):
        value = _scalar(node)
        if record:
            if node.style == "|" or node.style == ">":
                # 블록 스칼라: 실제 내용은 다음 줄부터 시작한다
                out.lines[path_key(path)] = line + 1
                out.key_lines[path_key(path)] = line
            else:
                out.lines[path_key(path)] = line
                out.key_lines[path_key(path)] = line
        cache[ident] = value
        return value

    if isinstance(node, yaml.SequenceNode):
        if record:
            out.lines[path_key(path)] = line
        active.add(ident)
        result: list[Any] = []
        for index, item in enumerate(node.value):
            result.append(_convert(item, path + (index,), out, cache, active, record))
        active.discard(ident)
        cache[ident] = result
        return result

    if isinstance(node, yaml.MappingNode):
        if record:
            out.lines[path_key(path)] = line
        active.add(ident)
        merged: dict[str, Any] = {}
        direct: dict[str, Any] = {}
        seen_keys: dict[str, int] = {}
        for key_node, value_node in node.value:
            key = _convert(key_node, path + ("<key>",), out, cache, active, record=False)
            if isinstance(key, bool):
                key = "true" if key else "false"
            if key is None:
                key = ""
            key = str(key)
            value = _convert(value_node, path + (key,), out, cache, active, record)
            if key == "<<":
                out.merges += 1
                if isinstance(value, dict):
                    for mk, mv in value.items():
                        merged.setdefault(str(mk), mv)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            for mk, mv in item.items():
                                merged.setdefault(str(mk), mv)
                out.notes.append(f"{path_key(path)}: 병합 키(<<) — 펴서 읽었습니다")
                continue
            if record:
                out.key_lines[path_key(path + (key,))] = key_node.start_mark.line + 1
            if key in seen_keys:
                out.dup_keys.append((path_key(path), key, key_node.start_mark.line + 1))
            seen_keys[key] = key_node.start_mark.line + 1
            direct[key] = value
        active.discard(ident)
        result = {**merged, **direct}
        cache[ident] = result
        return result

    return None


def load_text(text: str) -> Loaded:
    """YAML 글자 하나를 읽어 값·줄·겹친 키를 돌려준다. 실패하면 YamlError."""
    out = Loaded()
    try:
        documents = list(yaml.compose_all(io.StringIO(text), Loader=_WorkflowLoader))
    except yaml.YAMLError as exc:
        raise YamlError(_short_yaml_error(exc)) from exc
    documents = [d for d in documents if d is not None]
    out.documents = len(documents)
    if not documents:
        return out
    if len(documents) > 1:
        out.notes.append(f"문서가 {len(documents)}개 — 첫 문서만 읽었습니다")
    out.data = _convert(documents[0], (), out, {}, set())
    return out


def _short_yaml_error(exc: yaml.YAMLError) -> str:
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
    if mark is not None:
        return f"{problem} (줄 {mark.line + 1}, 칸 {mark.column + 1})"
    return problem


def load_file(path: str | Path) -> tuple[Loaded, str]:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = p.read_text(encoding="utf-8", errors="replace")
    return load_text(text), text
