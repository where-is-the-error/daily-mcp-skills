"""테스트 도우미 — 자막을 손으로 만들 때 쓰는 최소 도구."""

from __future__ import annotations

from pathlib import Path

import pytest

from subtitle_guard.models import Cue, Scene, Subtitle


def cue(start: int, end: int, *lines: str, index: int | None = None) -> Cue:
    return Cue(start=start, end=end, lines=tuple(lines), source_index=index)


def sub(*cues: Cue, scenes: tuple[Scene, ...] = (), fmt: str = "srt",
        encoding: str = "utf-8") -> Subtitle:
    return Subtitle(cues=tuple(cues), format=fmt, encoding=encoding, scenes=scenes)


def srt(*blocks: tuple[int, int, str]) -> str:
    out = []
    for number, (start, end, text) in enumerate(blocks, start=1):
        out.append(f"{number}\n{ms_ts(start)} --> {ms_ts(end)}\n{text}")
    return "\n\n".join(out) + "\n"


def ms_ts(ms: int) -> str:
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


@pytest.fixture
def tmp_srt(tmp_path: Path):
    def _write(text: str, name: str = "a.srt") -> Path:
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return path
    return _write
