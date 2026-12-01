"""읽어 둔 자막을 ref 로 들고 있는 아주 작은 저장소 — MCP 세션 안에서만 산다."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Subtitle
from .profiles import Profile


@dataclass
class Entry:
    ref: str
    subtitle: Subtitle
    profile: Profile | None = None
    media_ms: int | None = None
    origin: str = ""


class Store:
    def __init__(self) -> None:
        self._items: dict[str, Entry] = {}
        self._counter = 0

    def put(self, subtitle: Subtitle, *, profile: Profile | None = None, media_ms: int | None = None,
            origin: str = "") -> str:
        self._counter += 1
        ref = f"s{self._counter:04d}"
        self._items[ref] = Entry(ref=ref, subtitle=subtitle, profile=profile, media_ms=media_ms, origin=origin)
        return ref

    def get(self, ref: str) -> Entry:
        if ref not in self._items:
            raise KeyError(f"모르는 ref: {ref} — open_subtitles 로 먼저 읽으세요 (읽어 둔 것: {', '.join(self.refs()) or '없음'})")
        return self._items[ref]

    def refs(self) -> list[str]:
        return list(self._items)

    def clear(self) -> None:
        self._items.clear()
        self._counter = 0
