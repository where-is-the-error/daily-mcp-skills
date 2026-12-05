"""읽은 대상을 ref 로 들고 있는다 — '한 번 열고 여러 번 잰다'."""

from __future__ import annotations

from pathlib import Path

from . import dockerfile as dfmod
from . import ignore as ignoremod
from . import image as imagemod
from .model import Context, Dockerfile, GuardError, Image


class Store:
    def __init__(self) -> None:
        self._items: dict[str, object] = {}
        self._counter = 0

    def put(self, prefix: str, item: object) -> str:
        self._counter += 1
        ref = f"{prefix}-{self._counter}"
        self._items[ref] = item
        return ref

    def get(self, ref: str):
        if ref not in self._items:
            raise KeyError(f"{ref} 를 모릅니다 — open_dockerfile · open_context · open_image 로 먼저 여세요 "
                           f"(지금 연 것: {', '.join(self._items) or '없음'})")
        return self._items[ref]

    def get_dockerfile(self, ref: str) -> Dockerfile:
        item = self.get(ref)
        if not isinstance(item, Dockerfile):
            raise KeyError(f"{ref} 는 Dockerfile 이 아닙니다")
        return item

    def get_context(self, ref: str) -> Context:
        item = self.get(ref)
        if not isinstance(item, Context):
            raise KeyError(f"{ref} 는 빌드 컨텍스트가 아닙니다")
        return item

    def get_image(self, ref: str) -> Image:
        item = self.get(ref)
        if not isinstance(item, Image):
            raise KeyError(f"{ref} 는 이미지가 아닙니다")
        return item

    def open_dockerfile(self, path: str | Path, context: str | Path | None = None) -> tuple[str, Dockerfile]:
        dockerfile = dfmod.parse_file(path)
        if context is not None:
            ctx = ignoremod.scan_context(context)
            dockerfile.context = ctx
            dockerfile.notes.append(f"컨텍스트 {ctx.path} 를 함께 읽었습니다")
        return self.put("df", dockerfile), dockerfile

    def open_context(self, path: str | Path) -> tuple[str, Context]:
        ctx = ignoremod.scan_context(path)
        return self.put("ctx", ctx), ctx

    def open_image(self, path: str | Path) -> tuple[str, Image]:
        img = imagemod.read_image(path)
        return self.put("img", img), img

    def __len__(self) -> int:
        return len(self._items)


def describe(item: object) -> str:
    if isinstance(item, Dockerfile):
        return f"Dockerfile {item.filename()} (스테이지 {len(item.stages)})"
    if isinstance(item, Context):
        return f"컨텍스트 {item.filename()} (파일 {sum(1 for e in item.sent if not e.is_dir)}개)"
    if isinstance(item, Image):
        return f"이미지 {item.filename()} (레이어 {len(item.layers)})"
    raise GuardError("모르는 대상입니다")
