"""Redis 8.0.2 사실 표 — 명령 394개(하위 명령 129 포함)와 설정 파라미터 203개.

원본: Redis 8.0.2 서버를 띄워 `COMMAND LIST` · `COMMAND INFO <name>` · `ACL CAT <category>`
· `CONFIG GET *` 로 읽은 공개 사실(명령 이름·카테고리·플래그·키 위치·기본값)만 옮겼습니다.
Redis 코드는 복사하지 않았습니다. 표를 못 읽으면 명령을 판정하지 않고 확인(hold)으로 남깁니다.
"""

from __future__ import annotations

import gzip
import os
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

# Redis 8.0.2 `ACL CAT` 가 돌려준 카테고리 21개
CATEGORIES = (
    "keyspace", "read", "write", "set", "sortedset", "list", "hash", "string",
    "bitmap", "hyperloglog", "geo", "stream", "pubsub", "admin", "fast", "slow",
    "blocking", "dangerous", "connection", "transaction", "scripting",
)

# ACL 규칙 한 줄에 쓸 수 있는 별칭 (Redis ACL: allcommands=nocommands 등)
ALLCOMMANDS_ALIASES = {"+@all", "allcommands"}
NOCOMMANDS_ALIASES = {"-@all", "nocommands"}

DATASET_NOTE = (
    "명령 표는 Redis 8.0.2 (Debian redis-server 8.0.2-3+deb13u3) 의 COMMAND LIST · "
    "COMMAND INFO · ACL CAT, 파라미터 표는 CONFIG GET * 에서 뽑은 사실입니다. "
    "Redis 소스 코드는 포함하지 않았습니다."
)


@dataclass(frozen=True)
class CommandInfo:
    name: str                # 소문자. 하위 명령은 "config|get"
    arity: int
    flags: tuple[str, ...]
    first_key: int
    last_key: int
    step: int
    categories: tuple[str, ...]

    @property
    def is_subcommand(self) -> bool:
        return "|" in self.name

    @property
    def parent(self) -> str:
        return self.name.split("|", 1)[0]

    @property
    def sub(self) -> str | None:
        return self.name.split("|", 1)[1] if "|" in self.name else None

    @property
    def needs_keys(self) -> bool:
        return self.first_key != 0

    @property
    def is_readonly(self) -> bool:
        return "readonly" in self.flags

    @property
    def is_write(self) -> bool:
        return "write" in self.flags

    @property
    def is_pubsub(self) -> bool:
        return "pubsub" in self.flags

    @property
    def is_dangerous(self) -> bool:
        return "dangerous" in self.categories

    @property
    def is_admin(self) -> bool:
        return "admin" in self.categories


class CommandDB:
    def __init__(self, commands: dict[str, CommandInfo], params: dict[str, str], source: str = ""):
        self.commands = commands
        self.params = params
        self.source = source
        self._subcommands: dict[str, list[str]] = {}
        for name in commands:
            if "|" in name:
                parent, sub = name.split("|", 1)
                self._subcommands.setdefault(parent, []).append(sub)
        for subs in self._subcommands.values():
            subs.sort()
        self._all_names = set(commands)

    # ------------------------------------------------------------------ 명령
    def get(self, name: str) -> CommandInfo | None:
        return self.commands.get(name.lower())

    def has(self, name: str) -> bool:
        return name.lower() in self.commands

    def subcommands(self, command: str) -> list[str]:
        return list(self._subcommands.get(command.lower(), []))

    def is_container(self, command: str) -> bool:
        return command.lower() in self._subcommands

    def names(self, include_subcommands: bool = False) -> list[str]:
        return sorted(n for n in self.commands if include_subcommands or "|" not in n)

    def in_category(self, category: str) -> list[str]:
        return sorted(n for n, c in self.commands.items() if category in c.categories)

    def search(self, text: str = "", category: str = "", limit: int = 20) -> list[CommandInfo]:
        category = category.lower().lstrip("@")
        text = text.lower()
        out = []
        for name in sorted(self.commands):
            c = self.commands[name]
            if text and text not in name:
                continue
            if category and category not in c.categories:
                continue
            out.append(c)
        return out[:limit] if limit and limit > 0 else out

    # ------------------------------------------------------------------ 설정
    def param(self, name: str) -> str | None:
        return self.params.get(name.lower())

    def know_param(self, name: str) -> bool:
        return name.lower() in self.params


_DB: CommandDB | None = None


def _open_gz(name: str):
    override = os.environ.get("REDIS_GUARD_DATA_DIR")
    base = Path(override) if override else DATA_DIR
    path = base / name
    if not path.exists():
        return None
    return gzip.open(path, "rt", encoding="utf-8")


def load_db(force: bool = False) -> CommandDB:
    """표를 읽는다. 표가 없으면 빈 DB — 부르는 쪽이 확인(hold)으로 남긴다."""
    global _DB
    if _DB is not None and not force:
        return _DB
    commands: dict[str, CommandInfo] = {}
    params: dict[str, str] = {}
    fh = _open_gz("commands.tsv.gz")
    if fh is not None:
        with fh:
            header = fh.readline().rstrip("\n").split("\t")
            for line in fh:
                line = line.rstrip("\n")
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) < 7:
                    continue
                name, arity, flags, fk, lk, step, cats = parts[:7]
                commands[name.lower()] = CommandInfo(
                    name=name.lower(), arity=int(arity),
                    flags=tuple(f for f in flags.split(",") if f),
                    first_key=int(fk), last_key=int(lk), step=int(step),
                    categories=tuple(c for c in cats.split(",") if c),
                )
    fh = _open_gz("params.tsv.gz")
    if fh is not None:
        with fh:
            fh.readline()
            for line in fh:
                line = line.rstrip("\n")
                if "\t" not in line:
                    continue
                name, default = line.split("\t", 1)
                params[name.lower()] = default
    _DB = CommandDB(commands, params, source=DATASET_NOTE if commands else "")
    return _DB


def reset_db() -> None:
    global _DB
    _DB = None


def categories() -> tuple[str, ...]:
    return CATEGORIES


_ALIASES: dict[str, str] | None = None
_DEPRECATED: set[str] | None = None


def load_aliases() -> dict[str, str]:
    """Redis 8.0.2 config.c 가 받아 주는 옛 지시어 이름 → 정식 이름."""
    global _ALIASES
    if _ALIASES is None:
        out: dict[str, str] = {}
        fh = _open_gz("aliases.tsv.gz")
        if fh is not None:
            with fh:
                fh.readline()
                for line in fh:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) == 2 and parts[0]:
                        out[parts[0]] = parts[1]
        _ALIASES = out
    return _ALIASES


def load_deprecated() -> set[str]:
    """Redis 8 이 아직 읽어 주지만 아무 일도 하지 않는 지시어 이름."""
    global _DEPRECATED
    if _DEPRECATED is None:
        out: set[str] = set()
        fh = _open_gz("deprecated.tsv.gz")
        if fh is not None:
            with fh:
                fh.readline()
                for line in fh:
                    name = line.strip()
                    if name:
                        out.add(name)
        _DEPRECATED = out
    return _DEPRECATED


def reset_tables() -> None:
    global _ALIASES, _DEPRECATED
    _ALIASES = None
    _DEPRECATED = None
