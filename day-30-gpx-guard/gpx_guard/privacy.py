"""위치 — 이 파일이 어디를 말하는가. 그리고 글자·경유지.

핵심은 **왕복**이다. 러닝·라이딩 기록은 대개 집에서 나가 집으로 돌아온다. 시작과 끝이
150m 안에서 끝나면, 남은 코스가 아무리 넓어도 '출발한 자리' 하나는 확실히 남는다.
앱의 숨김 구역(privacy zone)은 화면에서만 지워질 뿐 **내보낸 파일에는 적용되지 않는다.**

여기서 좌표를 '주소'라고 부르지 않는다. 이 도구는 지도 데이터베이스가 없고,
그래서 '시작한 자리'까지만 말한다. 그 자리가 집인지는 사람이 안다.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import geo, rules
from .measure import Measurement
from .model import Finding, GpxFile, Point

ROUND_TRIP_M = 150.0
ROUND_TRIP_MIN_DISTANCE = 1000.0
DWELL_RADIUS_M = 50.0
DWELL_SECONDS = 120.0
LOOP_RADIUS_M = 100.0
HOME_NEAR_WARN_M = 300.0

HOME_WORDS = ("집", "우리집", "자택", "아파트", "오피스텔", "빌라", "숙소",
              "home", "house", "apartment", "flat", "condo", "residence")
WORK_WORDS = ("회사", "직장", "사무실", "출근", "퇴근", "학교", "교내", "연구실",
              "work", "office", "school", "campus", "company")
HOME_RE = re.compile(r"(^|[^가-힣a-z])(" + "|".join(
    re.escape(word) for word in sorted(HOME_WORDS, key=len, reverse=True)) + r")", re.IGNORECASE)
WORK_RE = re.compile(r"(^|[^가-힣a-z])(" + "|".join(
    re.escape(word) for word in sorted(WORK_WORDS, key=len, reverse=True)) + r")", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?82[-\s]?)?0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}(?!\d)"
                      r"|(?<!\d)\+?\d{2,3}[-\s]\d{3,4}[-\s]\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
RRN_RE = re.compile(r"(?<!\d)\d{6}-[1-8]\d{6}(?!\d)")
URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


def masked(text: str, limit: int = 46) -> str:
    """증거로 보여 줄 글자 — 숫자와 이메일은 가리고 길이를 자른다."""
    hidden = EMAIL_RE.sub(lambda m: m.group(0).split("@")[0][:1] + "***@"
                          + m.group(0).split("@")[1][:1] + "***", text.strip())
    hidden = re.sub(r"\d", "·", hidden)
    hidden = re.sub(r"\s+", " ", hidden)
    return hidden if len(hidden) <= limit else hidden[: limit - 1] + "…"


def has_home_word(text: str) -> str:
    match = HOME_RE.search(text or "")
    return match.group(2) if match else ""


def has_work_word(text: str) -> str:
    match = WORK_RE.search(text or "")
    return match.group(2) if match else ""


def label_like(text: str, limit: int = 2) -> bool:
    """'The Original Pancake House' 같은 상호가 아니라 '집'·'Home' 같은 이름인가.

    경유지 이름은 장소 이름인 경우가 많아, 낱말 두 개 이하일 때만 '집을 가리킨다'고 본다.
    """
    words = [word for word in re.split(r"\s+", (text or "").strip()) if word]
    return 0 < len(words) <= limit


@dataclass
class Dwell:
    seconds: float = 0.0
    points: int = 0
    distance: float = 0.0
    known_time: bool = False


@dataclass
class PlaceReport:
    points: int = 0
    start: Point | None = None
    end: Point | None = None
    start_end_distance: float = 0.0
    round_trip: bool = False
    start_dwell: Dwell = field(default_factory=Dwell)
    end_dwell: Dwell = field(default_factory=Dwell)
    loop_back: tuple[float, Point] | None = None
    home_distance: float | None = None
    home_points: int = 0
    radius: float = 0.0
    center_share: float = 0.0
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "points": self.points,
            "start_end_m": round(self.start_end_distance, 1),
            "round_trip": self.round_trip,
            "start_dwell_s": round(self.start_dwell.seconds, 1),
            "end_dwell_s": round(self.end_dwell.seconds, 1),
            "loop_back_m": round(self.loop_back[0], 1) if self.loop_back else None,
            "home_distance_m": round(self.home_distance, 1) if self.home_distance is not None else None,
            "home_points": self.home_points,
            "radius_m": round(self.radius, 1),
        }


def _dwell(points: list[Point], anchor: Point, reverse: bool = False) -> Dwell:
    """앵커(시작 또는 끝)에서 반경 안에 머문 구간 — 시간이 있으면 초, 없으면 점 수만."""
    dwell = Dwell()
    chain: list[Point] = []
    walk = list(reversed(points)) if reverse else points
    for point in walk:
        if geo.haversine(anchor.lat, anchor.lon, point.lat, point.lon) > DWELL_RADIUS_M:
            break
        chain.append(point)
    dwell.points = len(chain)
    if not chain:
        return dwell
    dwell.distance = max(geo.haversine(anchor.lat, anchor.lon, p.lat, p.lon) for p in chain)
    timed = [p for p in chain if p.time is not None]
    if len(timed) >= 2:
        dwell.known_time = True
        dwell.seconds = abs((timed[-1].time - timed[0].time).total_seconds())
    return dwell


def analyze_place(gpx: GpxFile, measurement: Measurement,
                  home: tuple[float, float] | None = None) -> PlaceReport:
    subject = gpx.name
    report = PlaceReport(points=measurement.points)
    points = gpx.points
    if len(points) < 2:
        return report
    report.start, report.end = points[0], points[-1]
    report.start_end_distance = geo.haversine(
        report.start.lat, report.start.lon, report.end.lat, report.end.lon)
    report.start_dwell = _dwell(points, report.start)
    report.end_dwell = _dwell(points, report.end, reverse=True)

    span_lats = [p.lat for p in points]
    span_lons = [p.lon for p in points]
    mid_lat = (min(span_lats) + max(span_lats)) / 2
    mid_lon = (min(span_lons) + max(span_lons)) / 2
    height = geo.haversine(min(span_lats), mid_lon, max(span_lats), mid_lon)
    width = geo.haversine(mid_lat, min(span_lons), mid_lat, max(span_lons))
    report.radius = max(width, height) / 2

    distances_from_start = [geo.haversine(report.start.lat, report.start.lon, p.lat, p.lon)
                            for p in points]
    report.center_share = (sum(1 for d in distances_from_start if d <= 1000.0)
                           / len(distances_from_start))

    # 중간에 시작점을 다시 지나는가 — 양 끝 5% 는 빼고 본다.
    lo, hi = max(1, len(points) // 20), max(1, len(points) - len(points) // 20)
    inner = [(d, p) for d, p in zip(distances_from_start[lo:hi], points[lo:hi])]
    if inner:
        nearest = min(inner, key=lambda item: item[0])
        if nearest[0] <= LOOP_RADIUS_M:
            report.loop_back = nearest

    if home is not None:
        report.home_distance = min(
            geo.haversine(home[0], home[1], p.lat, p.lon) for p in points)
        report.home_points = sum(
            1 for p in points if geo.haversine(home[0], home[1], p.lat, p.lon) <= HOME_NEAR_WARN_M)

    # ------------------------------------------------------------- 판정
    total = measurement.distance
    if total >= ROUND_TRIP_MIN_DISTANCE and report.start_end_distance <= ROUND_TRIP_M:
        report.round_trip = True
        report.findings.append(rules.finding(
            "priv-round-trip", subject,
            f"시작과 끝이 {report.start_end_distance:.0f}m 차이 — 집에서 나가 집으로 돌아온 모양",
            evidence=f"거리 {geo.pretty_distance(total)} · 끝점이 시작점에서 "
                     f"{geo.pretty_distance(report.start_end_distance)}",
            where="첫 점·마지막 점"))
    same_cell = geo.grid_key(report.start.lat, report.start.lon) == \
        geo.grid_key(report.end.lat, report.end.lon)
    if same_cell and not report.round_trip:
        report.findings.append(rules.finding(
            "priv-start-end-cell", subject, "시작과 끝이 같은 100m 칸에 있다",
            evidence=f"칸 {geo.grid_key(report.start.lat, report.start.lon)}",
            where="첫 점·마지막 점"))
    if report.start_dwell.known_time and report.start_dwell.seconds >= DWELL_SECONDS:
        report.findings.append(rules.finding(
            "priv-start-dwell", subject,
            f"출발 지점 {DWELL_RADIUS_M:.0f}m 안에서 {geo.pretty_duration(report.start_dwell.seconds)} 머묾",
            evidence=f"점 {report.start_dwell.points}개 · 반경 {report.start_dwell.distance:.0f}m",
            where="첫 점 근처"))
    if report.end_dwell.known_time and report.end_dwell.seconds >= DWELL_SECONDS * 3:
        report.findings.append(rules.finding(
            "priv-end-dwell", subject,
            f"도착 지점에서 {geo.pretty_duration(report.end_dwell.seconds)} 머묾",
            evidence=f"점 {report.end_dwell.points}개", where="마지막 점 근처"))
    if report.loop_back is not None and not report.round_trip:
        distance, point = report.loop_back
        report.findings.append(rules.finding(
            "priv-loop-back", subject,
            f"중간에 시작 지점 {distance:.0f}m 안을 다시 지난다",
            evidence=f"#{point.index} · {geo.compass(geo.bearing(point.lat, point.lon, report.start.lat, report.start.lon))}쪽",
            where=f"#{point.index}"))
    if home is not None and report.home_points:
        report.findings.append(rules.finding(
            "priv-home-near", subject,
            f"지정한 집 좌표 {HOME_NEAR_WARN_M:.0f}m 안에 점 {report.home_points}개"
            f" (가장 가까이 {report.home_distance:.0f}m)",
            evidence="집 좌표는 파일에 없지만 코스는 그 옆을 지난다", where="여러 점"))
    if report.radius >= 300:
        spread = ("여러 지역을 지난다" if report.radius >= 5000
                  else "경계 상자만으로도 동네가 보인다")
        report.findings.append(rules.finding(
            "priv-bbox", subject,
            f"가로 {width / 1000:.1f}km · 세로 {height / 1000:.1f}km (반경 약 "
            f"{report.radius / 1000:.1f}km)",
            evidence=spread, where="경계 상자"))
    if total >= 3000 and report.center_share >= 0.9:
        report.findings.append(rules.finding(
            "priv-route-near-start", subject,
            f"점의 {report.center_share * 100:.0f}% 가 시작점 반경 1km 안에 있다",
            evidence=f"거리 {geo.pretty_distance(total)} 인데 활동 반경은 1km",
            where="전체"))
    return report


def analyze_text(gpx: GpxFile) -> list[Finding]:
    subject = gpx.name
    findings: list[Finding] = []
    fields = [(where, value) for where, value in gpx.text_fields()
              if not where.startswith("wpt[")]
    labels = [(where, value) for where, value in gpx.text_fields()
              if where.startswith("wpt[") and where.endswith("/name")]

    home_hits = [(where, value, has_home_word(value)) for where, value in fields]
    home_hits = [(where, value, word) for where, value, word in home_hits if word]
    if home_hits:
        where, value, word = home_hits[0]
        findings.append(rules.finding(
            "text-home-word", subject,
            f"'집'을 가리키는 말이 {len(home_hits)}곳에 있다 ('{word}')",
            evidence=f"{where}: {masked(value)}", where=where))
    work_hits = [(where, value) for where, value in fields if has_work_word(value)]
    if work_hits:
        where, value = work_hits[0]
        findings.append(rules.finding(
            "text-work-word", subject,
            f"직장·학교를 가리키는 말이 {len(work_hits)}곳에 있다",
            evidence=f"{where}: {masked(value)}", where=where))

    for rule_id, pattern, label in (
            ("text-phone", PHONE_RE, "전화번호"),
            ("text-email", EMAIL_RE, "이메일"),
            ("text-rrn", RRN_RE, "주민등록번호"),
            ("text-url", URL_RE, "URL")):
        source = fields if rule_id != "text-url" else [
            (where, value) for where, value in fields if where != "gpx@creator"]
        hits = [(where, value, pattern.search(value)) for where, value in source]
        hits = [(where, value, match) for where, value, match in hits if match]
        if not hits:
            continue
        where, value, match = hits[0]
        findings.append(rules.finding(
            rule_id, subject, f"{label} 모양이 {len(hits)}곳에 있다",
            evidence=f"{where}: {masked(value)}", where=where))
    return findings


def analyze_ways(gpx: GpxFile) -> list[Finding]:
    subject = gpx.name
    findings: list[Finding] = []
    if gpx.routes:
        points = sum(len(route) for route in gpx.routes)
        findings.append(rules.finding(
            "way-route", subject, f"경로 {len(gpx.routes)}개 (점 {points}개)",
            evidence="트랙과 같은 길을 다른 모양으로 담는다"))
    if not gpx.waypoints:
        return findings
    labeled = [w for w in gpx.waypoints if w.name]
    findings.append(rules.finding(
        "way-present", subject, f"경유지 {len(gpx.waypoints)}개 (이름 있는 것 {len(labeled)}개)",
        evidence=", ".join(masked(w.name) for w in gpx.waypoints[:4]) or "이름 없음"))
    home = [w for w in gpx.waypoints
            if (label_like(w.name) and has_home_word(w.name))
            or (label_like(w.desc) and has_home_word(w.desc))]
    if home:
        findings.append(rules.finding(
            "way-home-name", subject,
            f"집을 가리키는 경유지 {len(home)}개",
            evidence=", ".join(f"{masked(w.name)} ({w.lat:.4f},{w.lon:.4f})" for w in home[:3])))
    if any(w.sym for w in gpx.waypoints):
        symbols = sorted({w.sym for w in gpx.waypoints if w.sym})
        findings.append(rules.finding(
            "way-sym", subject, f"경유지 기호: {', '.join(symbols[:5])}",
            evidence="기호는 장소 종류를 말한다"))
    if any(w.time for w in gpx.waypoints):
        findings.append(rules.finding(
            "way-time", subject, "경유지에 시각이 붙어 있다",
            evidence="언제 그 자리에 있었는지 남는다"))
    return findings
