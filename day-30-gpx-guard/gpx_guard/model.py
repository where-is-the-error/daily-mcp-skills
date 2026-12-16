"""공통 모델 — 점, 구간, 파일 하나, 발견 하나, 점수와 판정.

점수는 **막음 10 · 주의 3 · 참고 0** 만큼 뺀다. 참고는 읽을 거리이지 걸린 것이 아니다.
판정은 막음이 하나라도 있으면 `보류`, 주의만 있으면 `주의`, 둘 다 없으면 `통과`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
MARK = {"block": "■", "warn": "▲", "info": "·"}
WEIGHT = {"block": 10, "warn": 3, "info": 0}
VERDICT_BY_WORST = {0: "통과", 1: "주의", 2: "보류"}


@dataclass
class Finding:
    """규칙 하나가 파일 하나에서 걸린 것 하나."""

    rule: str
    subject: str
    message: str
    severity: str = "info"
    evidence: str = ""
    where: str = ""

    def sort_key(self) -> tuple[int, str, str]:
        return (SEVERITY_ORDER.get(self.severity, 3), self.rule, self.subject)


@dataclass
class Point:
    """트랙 위의 점 하나. `seg` 는 파일 안에서 몇 번째 구간인지."""

    lat: float
    lon: float
    ele: float | None = None
    time: datetime | None = None
    seg: int = 0
    index: int = 0
    ext: dict[str, str] = field(default_factory=dict)
    naive_time: bool = False

    @property
    def lonlat(self) -> tuple[float, float]:
        return self.lon, self.lat


@dataclass
class Segment:
    points: list[Point] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.points)


@dataclass
class Track:
    """`<trk>` 하나 — 이름·종류·구간들."""

    segments: list[Segment] = field(default_factory=list)
    name: str = ""
    desc: str = ""
    cmt: str = ""
    type: str = ""
    src: str = ""
    number: str = ""
    extensions: dict[str, str] = field(default_factory=dict)

    @property
    def points(self) -> list[Point]:
        return [p for seg in self.segments for p in seg.points]

    def __len__(self) -> int:
        return sum(len(seg) for seg in self.segments)


@dataclass
class Waypoint:
    lat: float
    lon: float
    name: str = ""
    desc: str = ""
    cmt: str = ""
    sym: str = ""
    type: str = ""
    time: datetime | None = None


@dataclass
class GpxFile:
    """GPX 파일 하나를 읽은 결과. 읽지 못한 것도 여기에 담긴다(통과로 바꾸지 않는다)."""

    path: str
    size: int = 0
    version: str = ""
    creator: str = ""
    encoding: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    tracks: list[Track] = field(default_factory=list)
    routes: list[list[Point]] = field(default_factory=list)
    waypoints: list[Waypoint] = field(default_factory=list)
    extensions: dict[str, str] = field(default_factory=dict)
    doctype: bool = False
    has_bom: bool = False
    parse_error: str = ""
    bad_points: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def points(self) -> list[Point]:
        return [p for track in self.tracks for p in track.points]

    @property
    def segments(self) -> list[Segment]:
        return [seg for track in self.tracks for seg in track.segments]

    @property
    def name(self) -> str:
        from pathlib import Path

        return Path(self.path).name

    def text_fields(self) -> list[tuple[str, str]]:
        """(어디, 값) — 이름·설명·작성자처럼 사람이 쓴 글자 전부."""
        out: list[tuple[str, str]] = []
        for key, value in self.metadata.items():
            if value:
                out.append((f"metadata/{key}", value))
        if self.creator:
            out.append(("gpx@creator", self.creator))
        for ti, track in enumerate(self.tracks):
            for key in ("name", "desc", "cmt", "src", "type"):
                value = getattr(track, key)
                if value:
                    out.append((f"trk[{ti}]/{key}", value))
            for key, value in track.extensions.items():
                out.append((f"trk[{ti}]/extensions/{key}", value))
        for wi, wpt in enumerate(self.waypoints):
            for key in ("name", "desc", "cmt", "sym", "type"):
                value = getattr(wpt, key)
                if value:
                    out.append((f"wpt[{wi}]/{key}", value))
        for key, value in self.extensions.items():
            out.append((f"extensions/{key}", value))
        return out

    def point_extensions(self) -> dict[str, int]:
        """점마다 붙은 확장·정확도 이름과 개수 — 무엇이 들었는지 세는 데 쓴다."""
        out: dict[str, int] = {}
        for point in self.points:
            for key in point.ext:
                out[key] = out.get(key, 0) + 1
        return out

    def all_times(self) -> list[datetime]:
        return [p.time for p in self.points if p.time is not None]

    def all_elevations(self) -> list[float]:
        return [p.ele for p in self.points if p.ele is not None]

    def count_times(self) -> int:
        return sum(1 for p in self.points if p.time is not None)

    def count_elevations(self) -> int:
        return sum(1 for p in self.points if p.ele is not None)


def counts(findings: Iterable[Finding]) -> dict[str, int]:
    out = {"block": 0, "warn": 0, "info": 0}
    for finding in findings:
        out[finding.severity] = out.get(finding.severity, 0) + 1
    return out


def score(findings: Iterable[Finding]) -> int:
    total = sum(WEIGHT.get(f.severity, 0) for f in findings)
    return max(0, 100 - total)


def verdict(findings: Iterable[Finding]) -> str:
    worst = 0
    for finding in findings:
        if finding.severity == "block":
            return "보류"
        if finding.severity == "warn":
            worst = 1
    return VERDICT_BY_WORST[worst]
