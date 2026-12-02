"""읽어 둔 PDF 사실을 ref 로 들고 있는 아주 작은 저장소 — MCP 세션 안에서만 산다.

파일을 다시 읽지 않고 같은 ref 로 여러 보고서를 부르기 위한 것이다.
원본 경로와 사실만 들고 있고, PDF 바이트는 들고 있지 않다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import DocFacts
from .rules import Options


@dataclass
class Entry:
    ref: str
    facts: DocFacts
    origin: str
    options: Options


class Store:
    def __init__(self) -> None:
        self._items: dict[str, Entry] = {}
        self._counter = 0

    def put(self, facts: DocFacts, *, origin: str = "", options: Options | None = None) -> str:
        self._counter += 1
        ref = f"d{self._counter:04d}"
        self._items[ref] = Entry(ref=ref, facts=facts, origin=origin or facts.path,
                                 options=options or Options())
        return ref

    def get(self, ref: str) -> Entry:
        if ref not in self._items:
            raise KeyError(f"모르는 ref: {ref} — open_pdf 로 먼저 읽으세요 "
                           f"(읽어 둔 것: {', '.join(self.refs()) or '없음'})")
        return self._items[ref]

    def refs(self) -> list[str]:
        return list(self._items)

    def clear(self) -> None:
        self._items.clear()
        self._counter = 0
