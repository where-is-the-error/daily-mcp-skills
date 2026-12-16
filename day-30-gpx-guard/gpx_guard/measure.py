"""측정 — 거리·시간·속도·고도. 단위와 규칙을 숨기지 않는다.

숨기지 않는 것(이 값들이 규칙 판정의 근거가 되기 때문):
- 거리는 **수평** 대권 거리(m). 3D 거리는 고도가 양 끝에 다 있을 때만 따로 센다.
- '움직인 시간'은 **연속한 두 점의 간격이 60초 이하이고 속도가 0.5 m/s 이상**인 구간의 합.
  간격이 60초를 넘으면 멈춘 것으로 본다(신호 끊김도 멈춤으로 센다 — 더 보수적).
- 고도 상승은 **3 m 문턱**(기본)을 넘는 변화만 더한다. GPS 고도의 잔떨림을 오르내림으로
  세지 않기 위해서다. 문턱을 바꾸면 그 값을 결과에 적는다.
- 시각이 없는 파일은 시간·속도를 **계산하지 않는다**(0 으로 채우지 않는다).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from . import geo
from .model import GpxFile, Point

MOVING_GAP_S = 60.0
MOVING_SPEED = 0.5
ELE_THRESHOLD_M = 3.0


@dataclass
class Pair:
    """이웃한 두 점 사이 — 이 도구의 모든 품질 판정이 여기서 나온다."""

    a: Point
    b: Point
    distance: float
    seconds: float | None  # b.time - a.time. 시각이 없으면 None
    speed: float | None  # m/s
    climb: float | None  # b.ele - a.ele
    seg: int

    @property
    def where(self) -> str:
        return f"seg{self.seg} #{self.a.index}→#{self.b.index}"


def pairs(points: list[Point]) -> list[Pair]:
    """같은 구간 안에서만 이웃을 잇는다 — 구간이 끊기면 거리도 끊긴다."""
    out: list[Pair] = []
    for left, right in zip(points, points[1:]):
        if left.seg != right.seg:
            continue
        distance = geo.haversine(left.lat, left.lon, right.lat, right.lon)
        seconds = None
        speed = None
        if left.time is not None and right.time is not None:
            seconds = (right.time - left.time).total_seconds()
            if seconds > 0:
                speed = distance / seconds
            elif seconds == 0:
                speed = None
        climb = None
        if left.ele is not None and right.ele is not None:
            climb = right.ele - left.ele
        out.append(Pair(left, right, distance, seconds, speed, climb, left.seg))
    return out


@dataclass
class Measurement:
    points: int = 0
    segments: int = 0
    distance: float = 0.0
    distance_3d: float | None = None
    start: Point | None = None
    end: Point | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    elapsed: float | None = None
    moving_time: float | None = None
    paused_time: float | None = None
    avg_speed: float | None = None
    moving_avg_speed: float | None = None
    max_speed: float | None = None
    max_speed_where: str = ""
    climb: float | None = None
    descent: float | None = None
    climb_raw: float | None = None
    min_ele: float | None = None
    max_ele: float | None = None
    ele_threshold: float = ELE_THRESHOLD_M
    time_coverage: float = 0.0
    ele_coverage: float = 0.0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        out = {
            "points": self.points,
            "segments": self.segments,
            "distance_m": round(self.distance, 1),
            "distance_3d_m": round(self.distance_3d, 1) if self.distance_3d is not None else None,
            "elapsed_s": round(self.elapsed, 1) if self.elapsed is not None else None,
            "moving_s": round(self.moving_time, 1) if self.moving_time is not None else None,
            "paused_s": round(self.paused_time, 1) if self.paused_time is not None else None,
            "avg_speed_mps": round(self.avg_speed, 2) if self.avg_speed is not None else None,
            "moving_avg_speed_mps": (round(self.moving_avg_speed, 2)
                                     if self.moving_avg_speed is not None else None),
            "max_speed_mps": round(self.max_speed, 2) if self.max_speed is not None else None,
            "climb_m": round(self.climb, 1) if self.climb is not None else None,
            "descent_m": round(self.descent, 1) if self.descent is not None else None,
            "ele_threshold_m": self.ele_threshold,
            "time_coverage": round(self.time_coverage, 3),
            "ele_coverage": round(self.ele_coverage, 3),
            "notes": list(self.notes),
        }
        return out


def measure(gpx: GpxFile) -> Measurement:
    points = gpx.points
    out = Measurement(points=len(points), segments=len(gpx.segments))
    if not points:
        out.notes.append("점이 없습니다")
        return out
    out.start, out.end = points[0], points[-1]
    totals = pairs(points)
    out.distance = sum(p.distance for p in totals)

    if all(p.a.ele is not None and p.b.ele is not None for p in totals):
        out.distance_3d = sum(
            geo.distance_3d(p.a.lat, p.a.lon, p.a.ele, p.b.lat, p.b.lon, p.b.ele)
            for p in totals)

    times = gpx.all_times()
    out.time_coverage = len(times) / len(points)
    out.ele_coverage = len(gpx.all_elevations()) / len(points)

    timed = [p for p in totals if p.seconds is not None and p.seconds >= 0]
    if timed:
        # 구간별로 시간을 더한다 — 구간 사이의 빈 시간은 세지 않는다.
        elapsed = 0.0
        for seg_index in {p.seg for p in timed}:
            seg_times = [p for p in timed if p.seg == seg_index]
            if seg_times:
                elapsed += (seg_times[-1].b.time - seg_times[0].a.time).total_seconds()
        out.elapsed = elapsed
        moving = 0.0
        moving_distance = 0.0
        for pair in timed:
            if pair.seconds <= 0:
                continue
            if pair.seconds <= MOVING_GAP_S and (pair.speed or 0) >= MOVING_SPEED:
                moving += pair.seconds
                moving_distance += pair.distance
        out.moving_time = moving
        out.paused_time = max(0.0, elapsed - moving)
        if elapsed > 0:
            out.avg_speed = out.distance / elapsed
        if moving > 0:
            out.moving_avg_speed = moving_distance / moving
        fastest = max((p for p in timed if p.speed is not None), key=lambda p: p.speed, default=None)
        if fastest is not None and fastest.speed is not None:
            out.max_speed = fastest.speed
            out.max_speed_where = fastest.where
    else:
        out.notes.append("시각이 없어 시간·속도를 계산하지 않았습니다")

    elevations = gpx.all_elevations()
    if elevations:
        out.min_ele, out.max_ele = min(elevations), max(elevations)
        climb = descent = 0.0
        raw = 0.0
        anchor = None
        for point in points:
            if point.ele is None:
                continue
            if anchor is None:
                anchor = point.ele
                continue
            delta = point.ele - anchor
            raw += max(0.0, delta)
            if delta >= ELE_THRESHOLD_M:
                climb += delta
                anchor = point.ele
            elif -delta >= ELE_THRESHOLD_M:
                descent += -delta
                anchor = point.ele
        out.climb, out.descent, out.climb_raw = climb, descent, raw
    else:
        out.notes.append("고도가 없어 오르내림을 계산하지 않았습니다")
    return out


def speed_threshold(activity: str) -> tuple[float, str]:
    """활동 종류별 '사람이 낼 수 있는' 속도 상한(m/s). 모르면 25 m/s 로 넓게 잡는다.

    이 값은 **가정**이다. 판정 문장에 항상 함께 적는다.
    """
    text = (activity or "").lower()
    table = (
        (("run", "jog", "러닝", "달리기"), 12.0, "달리기 43km/h"),
        (("walk", "hik", "산책", "등산", "도보"), 6.0, "걷기·등산 21km/h"),
        (("ride", "rid", "bik", "cycl", "자전거", "라이딩"), 30.0, "자전거 108km/h"),
        (("ski", "snowboard", "스키"), 45.0, "스키 162km/h"),
        (("driv", "car", "운전", "차"), 60.0, "자동차 216km/h"),
        (("swim", "수영"), 4.0, "수영 14km/h"),
    )
    for keys, limit, label in table:
        if any(key in text for key in keys):
            return limit, label
    return 25.0, "종류를 몰라 25m/s(90km/h)로 넓게"
