"""읽은 워크플로를 ref 로 들고 있는다 — 사진 도구의 '한 장 열기'와 같은 방식."""

from __future__ import annotations

from pathlib import Path

from .model import Workflow
from .parse import parse_file


class Store:
    def __init__(self) -> None:
        self._items: dict[str, Workflow] = {}
        self._counter = 0

    def put(self, workflow: Workflow) -> str:
        self._counter += 1
        ref = f"wf-{self._counter}"
        self._items[ref] = workflow
        return ref

    def get(self, ref: str) -> Workflow:
        if ref not in self._items:
            raise KeyError(f"{ref} 를 모릅니다 — open_workflow 로 먼저 여세요 "
                           f"(지금 연 것: {', '.join(self._items) or '없음'})")
        return self._items[ref]

    def open(self, path: str | Path, root: Path | None = None) -> tuple[str, Workflow]:
        workflow = parse_file(path, root=root)
        return self.put(workflow), workflow

    def __len__(self) -> int:
        return len(self._items)
