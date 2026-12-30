"""JSON 읽기 — 같은 객체의 중복 키를 찾는다.

`json.loads(object_pairs_hook=...)` 로 dict 를 만들 때 이미 있는 키가 또 나오면
그 키를 JObj.dups 에 적어 둔다. 뒤 값이 앞 값을 조용히 덮어쓰는 JSON 의 함정을
문서 위치 경로와 함께 보고하려는 것이다.
"""

from __future__ import annotations

import json


class JObj(dict):
    __slots__ = ("dups",)

    def __init__(self):
        super().__init__()
        self.dups: list[str] = []


def _pairs_hook(pairs):
    obj = JObj()
    for k, v in pairs:
        if k in obj:
            obj.dups.append(k)
        obj[k] = v
    return obj


def loads(text: str):
    """JSON 문자열 → (값, 중복 키 목록 [(경로, 키)]).

    중복 키 경로는 `components[2]` 처럼 객체를 가리킨다.
    """
    value = json.loads(text, object_pairs_hook=_pairs_hook)
    dups: list[tuple[str, str]] = []

    def walk(node, path: str):
        if isinstance(node, JObj):
            for key in node.dups:
                dups.append((path or "$", key))
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(value, "")
    return value, dups


def json_type_name(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__
