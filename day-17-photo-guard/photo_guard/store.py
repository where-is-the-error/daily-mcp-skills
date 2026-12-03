"""읽어 둔 사진 사실을 ref 로 들고 있는 작은 저장소 — MCP 세션 안에서만 산다.

바이트를 들고 있어서 큰 사진은 메모리를 쓴다. 그래서 ref 는 넣은 순서대로 세고,
`clear` 로 비울 수 있게 둔다. 원본 경로는 남기지만 원본 파일은 건드리지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import Photo


@dataclass
class Entry:
    ref: str
    photo: Photo
    origin: str


class Store:
    def __init__(self) -> None:
        self._items: dict[str, Entry] = {}
        self._counter = 0

    def put(self, photo: Photo, *, origin: str = "") -> str:
        self._counter += 1
        ref = f"p{self._counter:04d}"
        self._items[ref] = Entry(ref=ref, photo=photo, origin=origin or photo.path)
        return ref

    def get(self, ref: str) -> Entry:
        if ref not in self._items:
            raise KeyError(f"모르는 ref: {ref} — open_photo 로 먼저 읽으세요 "
                           f"(읽어 둔 것: {', '.join(self.refs()) or '없음'})")
        return self._items[ref]

    def refs(self) -> list[str]:
        return list(self._items)

    def clear(self) -> None:
        self._items.clear()
        self._counter = 0
