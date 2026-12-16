"""파일 하나를 끝까지 재는 곳 — 형식·측정·품질·위치·작성정보·글자·경유지·습관.

순서가 있다. **읽지 못하면 나머지는 재지 않는다**(모르는 것을 통과로 바꾸지 않는다).
읽었으면 모든 영역을 재고, 점수와 판정을 낸다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import cluster as cluster_mod, geo, gpx as gpx_mod, measure, metadata, privacy, quality, routine, rules
from .model import Finding, GpxFile, counts, score, verdict

LIMITS = (
    "이 도구는 지도 데이터가 없어 좌표를 주소로 바꾸지 않는다. '시작한 자리'까지만 말하고, "
    "그 자리가 집인지는 사람이 안다. 구(球) 근사라 위도 60°에서 동서 거리가 0.3% 크고, "
    "고도는 기압 보정을 하지 않으며, 이미 다른 곳에 올린 사본·플랫폼 계정은 지우지 못한다."
)


@dataclass
class Audit:
    path: str
    gpx: GpxFile
    measurement: measure.Measurement | None = None
    quality: quality.QualityReport | None = None
    place: privacy.PlaceReport | None = None
    meta: metadata.MetadataReport | None = None
    routine: routine.RoutineReport | None = None
    findings: list[Finding] = field(default_factory=list)
    home: tuple[float, float] | None = None
    tz: str = ""

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def readable(self) -> bool:
        return not self.gpx.parse_error

    @property
    def score(self) -> int:
        return score(self.findings)

    @property
    def verdict(self) -> str:
        return verdict(self.findings)

    def counts(self) -> dict[str, int]:
        return counts(self.findings)

    def of_area(self, area: str) -> list[Finding]:
        wanted = {rule.rule for rule in rules.by_area(area)}
        return [f for f in self.sorted() if f.rule in wanted]

    def sorted(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: f.sort_key())

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "name": self.name,
            "score": self.score,
            "verdict": self.verdict,
            "counts": self.counts(),
            "readable": self.readable,
            "error": self.gpx.parse_error or None,
            "version": self.gpx.version,
            "creator": self.gpx.creator,
            "measurement": self.measurement.to_dict() if self.measurement else None,
            "quality": self.quality.to_dict() if self.quality else None,
            "place": self.place.to_dict() if self.place else None,
            "metadata": self.meta.to_dict() if self.meta else None,
            "routine": self.routine.to_dict() if self.routine else None,
            "findings": [
                {"rule": f.rule, "severity": f.severity, "subject": f.subject,
                 "message": f.message, "evidence": f.evidence}
                for f in self.sorted()],
        }


def _format_findings(gpx: GpxFile, measurement: measure.Measurement,
                     home: tuple[float, float] | None) -> list[Finding]:
    subject = gpx.name
    out: list[Finding] = []
    if gpx.doctype:
        out.append(rules.finding("fmt-doctype", subject, gpx.parse_error))
        return out
    if gpx.parse_error:
        out.append(rules.finding("fmt-unreadable" if "XML" in gpx.parse_error
                                 or "루트" in gpx.parse_error else "fmt-unreadable",
                                 subject, gpx.parse_error))
        if "루트" in gpx.parse_error:
            out.append(rules.finding("fmt-no-gpx", subject, gpx.parse_error))
        return out
    if not gpx.points and not gpx.waypoints and not gpx.routes:
        out.append(rules.finding("fmt-empty", subject, "점·경로·경유지가 모두 0개"))
        return out
    if not gpx.version:
        out.append(rules.finding("fmt-version", subject, "version 속성이 없다"))
    elif gpx.version not in ("1.0", "1.1"):
        out.append(rules.finding("fmt-version-unknown", subject,
                                 f"version=\"{gpx.version}\""))
    if not gpx.creator:
        out.append(rules.finding("fmt-creator-missing", subject, "creator 속성이 없다"))
    if gpx.bad_points:
        out.append(rules.finding("fmt-bad-points", subject,
                                 f"좌표가 이상해 버린 점 {gpx.bad_points}개",
                                 evidence="; ".join(gpx.notes[:2])))
    lons = [p.lon for p in gpx.points]
    if geo.crosses_antimeridian(lons):
        out.append(rules.finding("fmt-antimeridian", subject,
                                 f"경도 폭 {max(lons) - min(lons):.1f}도 — ±180 을 넘는다"))
    if not gpx.tracks and (gpx.waypoints or gpx.routes):
        out.append(rules.finding("fmt-no-tracks", subject,
                                 f"트랙 0개 · 경유지 {len(gpx.waypoints)} · 경로 {len(gpx.routes)}"))
    if gpx.has_bom:
        out.append(rules.finding("fmt-bom", subject, "파일 앞에 UTF-8 BOM"))
    if gpx.size >= 5 * 1024 * 1024:
        out.append(rules.finding("fmt-large", subject,
                                 f"{gpx.size / 1024 / 1024:.1f}MB"))
    if measurement.points >= 100_000:
        out.append(rules.finding("fmt-many-points", subject,
                                 f"점 {measurement.points:,}개"))

    # --- 측정
    if measurement.points:
        if measurement.time_coverage == 0:
            out.append(rules.finding("mea-no-time", subject, "시각이 있는 점이 0개"))
        elif measurement.time_coverage < 0.95:
            out.append(rules.finding("mea-partial-time", subject,
                                     f"시각이 있는 점 {measurement.time_coverage * 100:.0f}%"))
        naive = sum(1 for p in gpx.points if p.naive_time)
        if naive:
            out.append(rules.finding("mea-naive-time", subject,
                                     f"시간대 없는 시각 {naive}개"))
        if measurement.ele_coverage == 0:
            out.append(rules.finding("mea-no-ele", subject, "고도가 있는 점이 0개"))
        elif measurement.ele_coverage < 0.95:
            out.append(rules.finding("mea-partial-ele", subject,
                                     f"고도가 있는 점 {measurement.ele_coverage * 100:.0f}%"))
        if len(gpx.segments) > 1:
            out.append(rules.finding("mea-multi-segment", subject,
                                     f"구간 {len(gpx.segments)}개 — 구간 사이 거리는 세지 않는다"))
        if measurement.distance == 0:
            out.append(rules.finding("mea-zero-distance", subject, "점 사이 거리 합이 0m"))
        elif measurement.distance < 500:
            out.append(rules.finding("mea-short", subject,
                                     f"거리 {geo.pretty_distance(measurement.distance)}"))
    bounds = gpx.metadata.get("bounds")
    if bounds and measurement.points:
        try:
            parts = [float(v) for v in bounds.replace(",", " ").split()]
            minlat, minlon, maxlat, maxlon = parts
            computed = geo.bbox([(p.lat, p.lon) for p in gpx.points])
            if computed and (abs(minlat - computed[0]) > 1e-4 or abs(minlon - computed[1]) > 1e-4
                             or abs(maxlat - computed[2]) > 1e-4 or abs(maxlon - computed[3]) > 1e-4):
                out.append(rules.finding("meta-bounds-mismatch", subject,
                                         "metadata/bounds 가 실제 점 범위와 다르다",
                                         evidence=f"파일 {minlat:.4f},{minlon:.4f} ~ {maxlat:.4f},{maxlon:.4f}"))
        except (ValueError, IndexError):
            pass
    return out


def audit_file(path: str | Path, home: tuple[float, float] | None = None,
               tz: str | None = None) -> Audit:
    parsed = gpx_mod.parse_file(path)
    audit = Audit(path=str(path), gpx=parsed, home=home, tz=tz or "")
    audit.findings = _format_findings(parsed, measure.measure(parsed), home)
    if not audit.readable:
        return audit
    audit.measurement = measure.measure(parsed)
    audit.quality = quality.analyze(parsed, audit.measurement)
    audit.place = privacy.analyze_place(parsed, audit.measurement, home)
    audit.meta = metadata.analyze(parsed)
    audit.routine = routine.analyze(parsed, tz)
    for group in (audit.quality.findings, audit.place.findings, audit.meta.findings,
                  audit.routine.findings, privacy.analyze_text(parsed),
                  privacy.analyze_ways(parsed)):
        audit.findings.extend(group)
    return audit


def files_in(path: str | Path, pattern: str = "*.gpx") -> list[Path]:
    target = Path(path)
    if target.is_file():
        return [target]
    if not target.is_dir():
        raise FileNotFoundError(str(target))
    found = sorted(p for p in target.rglob(pattern) if p.is_file())
    return found


@dataclass
class Scan:
    audits: list[Audit] = field(default_factory=list)
    clusters: cluster_mod.ClusterReport | None = None
    patterns: routine.Pattern | None = None

    @property
    def worst(self) -> str:
        order = {"통과": 0, "주의": 1, "보류": 2}
        out = "통과"
        for audit in self.audits:
            if order[audit.verdict] > order[out]:
                out = audit.verdict
        return out

    def summary(self) -> dict:
        total = {"block": 0, "warn": 0, "info": 0}
        for audit in self.audits:
            for key, value in audit.counts().items():
                total[key] += value
        return {
            "files": len(self.audits),
            "worst": self.worst,
            "counts": total,
            "round_trips": sum(1 for a in self.audits if a.place and a.place.round_trip),
            "with_author": sum(1 for a in self.audits
                               if a.gpx.metadata.get("author_name")
                               or a.gpx.metadata.get("author_email")),
            "with_heart_rate": sum(1 for a in self.audits
                                   if a.meta and any("hr" == k.rsplit("/", 1)[-1].lower()
                                                     for k in a.meta.extensions)),
            "unreadable": sum(1 for a in self.audits if not a.readable),
        }

    def to_dict(self) -> dict:
        return {
            "summary": self.summary(),
            "files": [audit.to_dict() for audit in self.audits],
            "clusters": self.clusters.to_dict() if self.clusters else None,
            "patterns": self.patterns.to_dict() if self.patterns else None,
        }


def scan(path: str | Path, home: tuple[float, float] | None = None,
         tz: str | None = None) -> Scan:
    targets = files_in(path)
    if not targets:
        raise FileNotFoundError(f"GPX 파일이 없습니다: {path}")
    out = Scan(audits=[audit_file(target, home=home, tz=tz) for target in targets])
    out.clusters = cluster_mod.analyze([audit.gpx for audit in out.audits])
    entries = [(audit.name, audit.routine.start) for audit in out.audits
               if audit.routine and audit.routine.start]
    out.patterns = routine.pattern(entries, tz)
    if out.clusters:
        out.audits[0].findings.extend(out.clusters.findings)
    if out.patterns:
        out.audits[0].findings.extend(out.patterns.findings)
    return out
