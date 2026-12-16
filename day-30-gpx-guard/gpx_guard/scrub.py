"""고치기 — 위치를 지운 **새 파일**을 쓰고, 그 파일을 다시 잰다.

규칙 셋:
1. **원본을 덮어쓰지 않는다.** 출력 경로가 입력과 같으면 거부한다.
2. **원본 XML 을 고쳐 쓰지 않는다.** 모델에서 새 GPX 1.1 을 만든다. 그래야 DOCTYPE·
   주석·모르는 태그가 따라오지 않는다.
3. **말한 것을 다시 잰다.** 시작·끝이 얼마나 움직였는지, 남은 점이 중심에서 얼마나
   떨어졌는지, 남은 점이 아직 한 방향을 가리키는지(왕복 코스)를 결과에 적는다.

고친 뒤에도 남는 것이 있다는 사실을 숨기지 않는다. 반경을 잘라도 왕복 코스의 '방향'은
남고, 이미 다른 곳에 올린 사본은 이 파일을 고쳐도 사라지지 않는다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from . import bundle, geo, gpx as gpx_mod, rules
from .measure import measure
from .model import GpxFile, Point

DEFAULT_RADIUS = 500.0
MIN_RADIUS = 30.0


@dataclass
class ScrubResult:
    source: str
    output: str
    radius: float
    centers: list[tuple[float, float]] = field(default_factory=list)
    points_before: int = 0
    points_after: int = 0
    removed: int = 0
    segments_before: int = 0
    segments_after: int = 0
    simplified_from: int = 0
    simplified_to: int = 0
    max_deviation: float = 0.0
    start_moved: float | None = None
    end_moved: float | None = None
    nearest_remaining: float | None = None
    corridor: float = 0.0
    findings: list = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def kept_share(self) -> float:
        return self.points_after / self.points_before if self.points_before else 0.0

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "output": self.output,
            "radius_m": self.radius,
            "centers": [{"lat": lat, "lon": lon} for lat, lon in self.centers],
            "points_before": self.points_before,
            "points_after": self.points_after,
            "removed": self.removed,
            "kept_share": round(self.kept_share, 3),
            "simplified": {"from": self.simplified_from, "to": self.simplified_to,
                           "max_deviation_m": round(self.max_deviation, 1)}
            if self.simplified_from else None,
            "start_moved_m": round(self.start_moved, 1) if self.start_moved is not None else None,
            "end_moved_m": round(self.end_moved, 1) if self.end_moved is not None else None,
            "nearest_remaining_m": (round(self.nearest_remaining, 1)
                                    if self.nearest_remaining is not None else None),
            "corridor": round(self.corridor, 2),
            "notes": list(self.notes),
        }


def _centers(gpx: GpxFile, home: tuple[float, float] | None) -> list[tuple[float, float]]:
    points = gpx.points
    out: list[tuple[float, float]] = []
    candidates = ([home] if home else []) + ([(points[0].lat, points[0].lon),
                                              (points[-1].lat, points[-1].lon)]
                                             if points else [])
    for lat, lon in candidates:
        if lat is None or lon is None:
            continue
        if any(geo.haversine(lat, lon, other[0], other[1]) < 1.0 for other in out):
            continue
        out.append((lat, lon))
    return out


def _distance_to_centers(point: Point, centers: list[tuple[float, float]]) -> float:
    return min((geo.haversine(point.lat, point.lon, lat, lon) for lat, lon in centers),
               default=float("inf"))


def _corridor_share(points: list[Point], centers: list[tuple[float, float]]) -> float:
    """남은 점들이 중심을 향해 한 방향으로 모여 있는가 — 평균 합성 벡터 길이(0~1).

    왕복 코스는 남은 점들이 모두 같은 방향에서 중심을 본다(값이 1에 가깝다).
    고리 모양 코스는 사방에서 보므로 0에 가깝다. 이 값은 '방향이 남았는가'만 말한다.
    """
    if not points or not centers:
        return 0.0
    nearest = [(lat, lon) for lat, lon in centers]
    sx = sy = 0.0
    for point in points:
        lat0, lon0 = min(nearest, key=lambda c: geo.haversine(point.lat, point.lon, c[0], c[1]))
        x, y = geo.project(point.lat, point.lon, lat0, lon0)
        norm = math.hypot(x, y)
        if norm < 1e-6:
            continue
        sx += x / norm
        sy += y / norm
    return math.hypot(sx, sy) / len(points)


def _write(gpx: GpxFile, tracks, creator: str, strip_time: bool, strip_ele: bool,
           keep_names: bool, waypoints) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<gpx version="1.1" creator={quoteattr(creator)} '
             'xmlns="http://www.topografix.com/GPX/1/1">']
    for track in tracks:
        lines.append("  <trk>")
        if keep_names and track.get("name"):
            lines.append(f"    <name>{escape(track['name'])}</name>")
        for segment in track["segments"]:
            lines.append("    <trkseg>")
            for point in segment:
                lines.append(f'      <trkpt lat="{point.lat:.7f}" lon="{point.lon:.7f}">')
                if point.ele is not None and not strip_ele:
                    lines.append(f"        <ele>{point.ele:.1f}</ele>")
                if point.time is not None and not strip_time:
                    lines.append(f"        <time>{point.time.isoformat()}</time>")
                lines.append("      </trkpt>")
            lines.append("    </trkseg>")
        lines.append("  </trk>")
    for waypoint in waypoints:
        lines.append(f'  <wpt lat="{waypoint.lat:.7f}" lon="{waypoint.lon:.7f}">')
        if keep_names and waypoint.name:
            lines.append(f"    <name>{escape(waypoint.name)}</name>")
        lines.append("  </wpt>")
    lines.append("</gpx>")
    lines.append("")
    return "\n".join(lines)


def scrub_file(source: str | Path, output: str | Path, radius: float = DEFAULT_RADIUS,
               home: tuple[float, float] | None = None, strip_time: bool = False,
               strip_ele: bool = False, simplify_tolerance: float | None = None,
               keep_waypoints: bool = False, keep_names: bool = False,
               creator: str = "gpx-guard") -> ScrubResult:
    source_path = Path(source)
    output_path = Path(output)
    if source_path.resolve() == output_path.resolve():
        raise ValueError("원본을 덮어쓸 수 없습니다 — 다른 출력 경로를 주세요")
    if radius < MIN_RADIUS:
        raise ValueError(f"반경이 너무 작습니다({radius:.0f}m) — {MIN_RADIUS:.0f}m 이상. "
                         "100m 는 여전히 골목을 가리킵니다")
    parsed = gpx_mod.parse_file(source_path)
    if parsed.parse_error:
        raise ValueError(f"읽지 못한 파일은 고칠 수 없습니다: {parsed.parse_error}")
    if not parsed.points:
        raise ValueError("점이 없어 고칠 것이 없습니다")

    result = ScrubResult(source=str(source_path), output=str(output_path), radius=radius)
    result.centers = _centers(parsed, home)
    result.points_before = len(parsed.points)
    result.segments_before = len(parsed.segments)

    kept_tracks = []
    removed = 0
    for track in parsed.tracks:
        segments_out = []
        for segment in track.segments:
            kept = [p for p in segment.points if _distance_to_centers(p, result.centers) > radius]
            removed += len(segment.points) - len(kept)
            if not kept:
                continue
            if simplify_tolerance:
                index_list = geo.simplify([(p.lat, p.lon) for p in kept], simplify_tolerance)
                result.max_deviation = max(
                    result.max_deviation,
                    geo.max_deviation([(p.lat, p.lon) for p in kept], index_list))
                kept = [kept[i] for i in index_list]
            segments_out.append(kept)
        if segments_out:
            kept_tracks.append({"name": track.name, "segments": segments_out})

    result.removed = removed
    result.segments_after = sum(len(track["segments"]) for track in kept_tracks)
    flat = [p for track in kept_tracks for segment in track["segments"] for p in segment]
    result.points_after = len(flat)
    if simplify_tolerance:
        result.simplified_from = result.points_before - removed
        result.simplified_to = result.points_after
    if not flat:
        raise ValueError(
            f"반경 {radius:.0f}m 로 모든 점이 지워졌습니다 — 반경을 줄이거나 다른 파일을 쓰세요")

    remaining_start = flat[0]
    remaining_end = flat[-1]
    result.start_moved = geo.haversine(parsed.points[0].lat, parsed.points[0].lon,
                                       remaining_start.lat, remaining_start.lon)
    result.end_moved = geo.haversine(parsed.points[-1].lat, parsed.points[-1].lon,
                                     remaining_end.lat, remaining_end.lon)
    result.nearest_remaining = min(_distance_to_centers(p, result.centers) for p in flat)
    result.corridor = _corridor_share(flat, result.centers)

    waypoints = list(parsed.waypoints) if keep_waypoints else []
    text = _write(parsed, kept_tracks, creator, strip_time, strip_ele, keep_names, waypoints)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8")

    # ------------------------------------------------------------- 자기 검증
    written = gpx_mod.parse_file(output_path)
    if written.parse_error:
        raise ValueError(f"쓴 파일을 다시 읽지 못했습니다: {written.parse_error}")
    if written.points and result.nearest_remaining <= radius:
        result.notes.append("다시 읽었더니 반경 안에 점이 남아 있다 — 반경 계산을 확인하세요")
    if written.creator == parsed.creator and parsed.creator:
        result.notes.append("creator 가 그대로 남았습니다")
    if not written.metadata and parsed.metadata:
        result.notes.append("metadata 를 모두 지웠습니다")
    result.notes.append(
        f"점 {result.points_before} → {result.points_after} (지운 {removed} · 남긴 비율 "
        f"{result.kept_share * 100:.0f}%)")
    if result.corridor >= 0.75 and result.nearest_remaining <= radius * 2:
        result.findings.append(rules.finding(
            "priv-corridor", Path(output_path).name,
            f"남은 점이 아직 한 방향을 가리킨다 (합성 벡터 {result.corridor:.2f})",
            evidence=f"가장 가까운 남은 점 {result.nearest_remaining:.0f}m · 반경 {radius:.0f}m"))
    return result


@dataclass
class CleanReport:
    result: ScrubResult
    before: bundle.Audit
    after: bundle.Audit
    gone: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "before": {"score": self.before.score, "verdict": self.before.verdict,
                       "counts": self.before.counts()},
            "after": {"score": self.after.score, "verdict": self.after.verdict,
                      "counts": self.after.counts()},
            "resolved": self.gone,
            "remaining": self.left,
            "scrub": self.result.to_dict(),
        }


def clean_and_verify(source: str | Path, output: str | Path, radius: float = DEFAULT_RADIUS,
                     home: tuple[float, float] | None = None, strip_time: bool = False,
                     strip_ele: bool = False, simplify_tolerance: float | None = None,
                     tz: str | None = None, keep_names: bool = False) -> CleanReport:
    before = bundle.audit_file(source, home=home, tz=tz)
    result = scrub_file(source, output, radius=radius, home=home, strip_time=strip_time,
                        strip_ele=strip_ele, simplify_tolerance=simplify_tolerance,
                        keep_names=keep_names)
    after = bundle.audit_file(output, home=home, tz=tz)
    after.findings.extend(result.findings)
    gone = sorted({f.rule for f in before.findings} - {f.rule for f in after.findings})
    left = sorted({f.rule for f in after.findings})
    return CleanReport(result=result, before=before, after=after, gone=gone, left=left)
