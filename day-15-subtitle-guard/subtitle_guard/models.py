"""자막 한 편과 큐 하나를 나타내는 값들. 시간은 전부 정수 밀리초."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable, Sequence


@dataclass(frozen=True)
class Cue:
    """큐 하나. `source_index` 는 원본 파일에 적혀 있던 번호(없으면 None)."""

    start: int
    end: int
    lines: tuple[str, ...]
    source_index: int | None = None
    settings: str = ""
    identifier: str = ""
    line_no: int = 0

    @property
    def text(self) -> str:
        return " ".join(line for line in self.lines if line)

    @property
    def duration(self) -> int:
        return self.end - self.start

    @property
    def blank(self) -> bool:
        return not self.text.strip()

    def with_time(self, start: int | None = None, end: int | None = None) -> "Cue":
        return replace(self, start=self.start if start is None else start,
                       end=self.end if end is None else end)

    def with_text(self, text: str | Sequence[str]) -> "Cue":
        lines = (text,) if isinstance(text, str) else tuple(text)
        return replace(self, lines=tuple(lines))


@dataclass(frozen=True)
class ParseWarning:
    """파서가 '짐작한' 것. 고치지 않고 알려만 준다."""

    code: str
    detail: str
    line_no: int = 0


@dataclass(frozen=True)
class Subtitle:
    cues: tuple[Cue, ...]
    format: str = "srt"                 # srt | vtt
    encoding: str = "utf-8"
    encoding_note: str = ""
    newline: str = "\n"
    bom: bool = False
    warnings: tuple[ParseWarning, ...] = ()
    name: str = ""
    # 장면(scene) 경계 — 세로 영상에서 '장면이 바뀌는데 자막이 남아 있는지'를 볼 때 쓴다.
    scenes: tuple["Scene", ...] = ()

    def __len__(self) -> int:
        return len(self.cues)

    @property
    def span(self) -> int:
        if not self.cues:
            return 0
        return max(cue.end for cue in self.cues) - min(cue.start for cue in self.cues)

    @property
    def end_ms(self) -> int:
        return max((cue.end for cue in self.cues), default=0)

    def with_cues(self, cues: Iterable[Cue]) -> "Subtitle":
        return replace(self, cues=tuple(cues))

    def sorted_cues(self) -> tuple[Cue, ...]:
        return tuple(sorted(self.cues, key=lambda cue: (cue.start, cue.end)))


@dataclass(frozen=True)
class Scene:
    """화면이 바뀌는 지점. `text` 는 그 장면에 화면으로 띄운 문구(있으면)."""

    start: int
    end: int
    text: str = ""
    name: str = ""


def to_ts(ms: int, sep: str = ",") -> str:
    """밀리초 → `HH:MM:SS,mmm` (SRT) · `HH:MM:SS.mmm` (VTT)."""
    if ms < 0:
        ms = 0
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"


def format_seconds(ms: int) -> str:
    """`1.24s` 처럼 읽기 쉬운 초 표기."""
    return f"{ms / 1000:.2f}s"


SENTENCE_ENDERS = ".!?…。？！"
