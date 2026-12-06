"""읽은 대상을 ref 로 들고 있는다 — '한 번 열고 여러 번 잰다'."""

from __future__ import annotations

from pathlib import Path

from . import crontab as crontabmod
from . import workflow as workflowmod
from .model import CronFile, GuardError, Workflow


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
            raise KeyError(f"{ref} 를 모릅니다 — open_crontab · open_workflow · open_expression 으로 먼저 여세요 "
                           f"(지금 연 것: {', '.join(self._items) or '없음'})")
        return self._items[ref]

    def get_crontab(self, ref: str) -> CronFile:
        item = self.get(ref)
        if not isinstance(item, CronFile):
            raise KeyError(f"{ref} 는 crontab 이 아닙니다")
        return item

    def get_workflow(self, ref: str) -> Workflow:
        item = self.get(ref)
        if not isinstance(item, Workflow):
            raise KeyError(f"{ref} 는 워크플로가 아닙니다")
        return item

    def open_crontab(self, path: str | Path, tz: str = "", system: bool | None = None):
        text_path = Path(path)
        if not text_path.exists():
            raise GuardError(f"{path} 가 없습니다")
        text = text_path.read_text(encoding="utf-8", errors="replace")
        cronfile = crontabmod.parse_crontab(text, str(text_path), system=system,
                                            tz=tz or "Asia/Seoul")
        return self.put("tab", cronfile), cronfile

    def open_workflow(self, path: str | Path):
        workflow = workflowmod.read_workflow(path)
        return self.put("wf", workflow), workflow

    def open_expression(self, expression: str, tz: str = "Asia/Seoul"):
        from . import cron as cronmod
        schedule = cronmod.parse_expression(expression, tz=tz)
        return self.put("expr", schedule), schedule

    def __len__(self) -> int:
        return len(self._items)
