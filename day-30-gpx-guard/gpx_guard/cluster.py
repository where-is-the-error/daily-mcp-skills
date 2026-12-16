"""여러 기록 — 하나씩은 몰라도 모으면 집이 나온다.

파일 하나의 시작점은 '어딘가'다. 그런데 다섯 개 파일이 모두 같은 100m 칸에서 시작하면
그 칸이 집이다. 시작점들의 무게중심과 흩어진 정도로 건물 한 채까지 좁힐 수 있다.

이 도구는 **좌표를 주소로 바꾸지 않는다**(지도 데이터가 없다). 대신 '몇 m 안까지
좁혀지는가'를 말한다. 100m 면 골목, 30m 면 건물이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import geo, rules
from .model import Finding, GpxFile

BUILDING_M = 60.0
STREET_M = 150.0


@dataclass
class Cluster:
    """같은 칸에서 시작하는 파일 묶음."""

    key: str
    entries: list[tuple[str, float, float]] = field(default_factory=list)
    center: tuple[float, float] | None = None
    spread: float = 0.0

    @property
    def files(self) -> int:
        return len({name for name, _, _ in self.entries})

    def precision(self) -> str:
        if self.spread <= BUILDING_M:
            return "건물 한 채"
        if self.spread <= STREET_M:
            return "골목"
        return "동네"


@dataclass
class ClusterReport:
    files: int = 0
    starts: list[tuple[str, float, float]] = field(default_factory=list)
    ends: list[tuple[str, float, float]] = field(default_factory=list)
    start_clusters: list[Cluster] = field(default_factory=list)
    end_clusters: list[Cluster] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "files": self.files,
            "start_clusters": [
                {"key": c.key, "files": c.files, "spread_m": round(c.spread, 1),
                 "precision": c.precision(), "names": [n for n, _, _ in c.entries]}
                for c in self.start_clusters],
            "end_clusters": [
                {"key": c.key, "files": c.files, "spread_m": round(c.spread, 1),
                 "precision": c.precision(), "names": [n for n, _, _ in c.entries]}
                for c in self.end_clusters],
        }


def _group(entries: list[tuple[str, float, float]]) -> list[Cluster]:
    buckets: dict[str, list[tuple[str, float, float]]] = {}
    for name, lat, lon in entries:
        buckets.setdefault(geo.grid_key(lat, lon), []).append((name, lat, lon))
    clusters: list[Cluster] = []
    for key, group in buckets.items():
        if len({name for name, _, _ in group}) < 2:
            continue
        center = (sum(lat for _, lat, _ in group) / len(group),
                  sum(lon for _, _, lon in group) / len(group))
        spread = max(geo.haversine(center[0], center[1], lat, lon) for _, lat, lon in group)
        clusters.append(Cluster(key=key, entries=group, center=center, spread=spread))
    clusters.sort(key=lambda cluster: -cluster.files)
    return clusters


def analyze(files: list[GpxFile]) -> ClusterReport:
    report = ClusterReport(files=len(files))
    for gpx in files:
        points = gpx.points
        if len(points) < 2 or gpx.parse_error:
            continue
        report.starts.append((gpx.name, points[0].lat, points[0].lon))
        report.ends.append((gpx.name, points[-1].lat, points[-1].lon))
    if len(report.starts) < 2:
        report.findings.append(rules.finding(
            "multi-single", files[0].name if files else "파일",
            "함께 본 파일이 하나뿐이다",
            evidence="여러 기록을 함께 보면 같은 시작 칸·같은 시각이 드러난다"))
        return report

    report.start_clusters = _group(report.starts)
    report.end_clusters = _group(report.ends)
    if report.start_clusters:
        best = report.start_clusters[0]
        report.findings.append(rules.finding(
            "multi-shared-start", f"{best.files}개 파일",
            f"같은 100m 칸에서 시작한 파일 {best.files}개 — 칸 {best.key}",
            evidence=", ".join(name for name, _, _ in best.entries[:5])))
        if best.files >= 3 and best.spread <= BUILDING_M:
            report.findings.append(rules.finding(
                "multi-home-inferred", f"{best.files}개 파일",
                f"시작점 무게중심에서 {best.spread:.0f}m 안 — {best.precision()} 수준으로 좁혀진다",
                evidence=f"시작 칸 {best.key} · 무게중심에서 최대 {best.spread:.0f}m "
                         f"(중심 좌표는 출력하지 않는다 — 그 자체가 위치다)"))
    if report.end_clusters:
        best = report.end_clusters[0]
        report.findings.append(rules.finding(
            "multi-shared-end", f"{best.files}개 파일",
            f"같은 칸에서 끝난 파일 {best.files}개 — 칸 {best.key}",
            evidence=", ".join(name for name, _, _ in best.entries[:5])))
    return report


def home_candidates(report: ClusterReport) -> list[dict]:
    """집 후보 — 시작 칸과 끝 칸을 합쳐 무게중심이 가까운 것끼리 묶는다."""
    out: list[dict] = []
    for cluster in report.start_clusters + report.end_clusters:
        if cluster.center is None:
            continue
        out.append({
            "key": cluster.key,
            "files": cluster.files,
            "center": cluster.center,
            "spread_m": round(cluster.spread, 1),
            "precision": cluster.precision(),
            "names": [name for name, _, _ in cluster.entries],
        })
    out.sort(key=lambda item: (-item["files"], item["spread_m"]))
    return out


class Candidates:
    """`home_candidates` 를 화면에 쓰기 좋게 — 좌표는 빼고 '얼마나 좁혀지는가'만."""

    def __init__(self, report: ClusterReport | None):
        self.report = report

    def ranked(self) -> list[dict]:
        if self.report is None:
            return []
        out = []
        seen: set[str] = set()
        for item in home_candidates(self.report):
            if item["key"] in seen:
                continue
            seen.add(item["key"])
            out.append({
                "key": item["key"],
                "files": item["files"],
                "spread_m": item["spread_m"],
                "precision": item["precision"],
                "names": item["names"],
            })
        return out
