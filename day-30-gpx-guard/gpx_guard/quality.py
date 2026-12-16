"""품질 — 점이 물리적으로 말이 되는가.

GPS 는 틀린다. 그러니 '틀렸다'를 말하려면 **무엇을 기준으로** 틀렸는지 밝혀야 한다.
여기서 쓰는 기준은 셋뿐이다.

1. 사람이 낼 수 있는 속도(활동 종류별, 모르면 25 m/s) — 이 도구의 **가정**이다.
2. 같은 자리에서 고도가 30m 넘게 튀는가 — 기압계 없는 고도의 흔한 오류.
3. 시각이 뒤로 가는가 — 기기 시계 변경·이어 붙이기의 흔적.

기준에 못 미치는 것을 '나쁜 점'이라고 부르지 않는다. 몇 개인지, 어디인지만 말한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import geo, rules
from .measure import Measurement, Pair, pairs, speed_threshold
from .model import Finding, GpxFile, Point

DUPLICATE_M = 0.05
TELEPORT_DISTANCE = 1000.0
TELEPORT_SECONDS = 1.0
GAP_SECONDS = 120.0
ELE_SPIKE_M = 30.0
ELE_SPIKE_FLAT_M = 10.0
HDOP_LIMIT = 5.0


@dataclass
class QualityReport:
    pairs: list[Pair] = field(default_factory=list)
    spikes: list[Pair] = field(default_factory=list)
    teleports: list[Pair] = field(default_factory=list)
    duplicates: list[Pair] = field(default_factory=list)
    backwards: list[Pair] = field(default_factory=list)
    gaps: list[Pair] = field(default_factory=list)
    ele_spikes: list[Pair] = field(default_factory=list)
    speed_limit: float = 25.0
    speed_basis: str = ""
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "pairs": len(self.pairs),
            "speed_limit_mps": self.speed_limit,
            "speed_basis": self.speed_basis,
            "spikes": len(self.spikes),
            "teleports": len(self.teleports),
            "duplicates": len(self.duplicates),
            "backwards": len(self.backwards),
            "gaps": len(self.gaps),
            "ele_spikes": len(self.ele_spikes),
        }


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def accuracy_values(gpx: GpxFile) -> list[float]:
    """hdop·정밀도(accuracy)로 적힌 값들 — 이름이 앱마다 달라 아는 이름만 모은다."""
    out: list[float] = []
    for point in gpx.points:
        for key, value in point.ext.items():
            leaf = key.rsplit("/", 1)[-1].lower()
            if leaf in ("hdop", "accuracy", "horizontalaccuracy", "eph"):
                number = _number(value)
                if number is not None:
                    out.append(number)
    return out


def analyze(gpx: GpxFile, measurement: Measurement) -> QualityReport:
    subject = gpx.name
    report = QualityReport()
    points = gpx.points
    report.pairs = pairs(points)
    limit, basis = speed_threshold(gpx.tracks[0].type if gpx.tracks else "")
    report.speed_limit, report.speed_basis = limit, basis

    for pair in report.pairs:
        if pair.seconds is not None:
            if pair.seconds < 0:
                report.backwards.append(pair)
                continue
            if pair.seconds > GAP_SECONDS:
                report.gaps.append(pair)
            if pair.speed is not None and pair.speed > limit:
                report.spikes.append(pair)
            if pair.seconds <= TELEPORT_SECONDS and pair.distance >= TELEPORT_DISTANCE:
                report.teleports.append(pair)
        if pair.distance <= DUPLICATE_M:
            report.duplicates.append(pair)
        if (pair.climb is not None and abs(pair.climb) >= ELE_SPIKE_M
                and pair.distance <= ELE_SPIKE_FLAT_M):
            report.ele_spikes.append(pair)

    if report.spikes:
        worst = max(report.spikes, key=lambda p: p.speed or 0)
        report.findings.append(rules.finding(
            "qual-speed-spike", subject,
            f"{len(report.spikes)}쌍이 {limit:.0f}m/s 를 넘는다 — 최대 {worst.speed:.1f}m/s",
            evidence=f"{worst.where} {worst.distance:.0f}m / {worst.seconds:.1f}s "
                     f"({basis} 기준)",
            where=worst.where))
    if report.teleports:
        worst = max(report.teleports, key=lambda p: p.distance)
        report.findings.append(rules.finding(
            "qual-teleport", subject,
            f"{len(report.teleports)}쌍이 {TELEPORT_SECONDS:.0f}초 안에 1km 넘게 움직였다",
            evidence=f"{worst.where} {geo.pretty_distance(worst.distance)} / "
                     f"{worst.seconds:.1f}s", where=worst.where))
    if report.duplicates:
        report.findings.append(rules.finding(
            "qual-duplicate", subject, f"같은 좌표가 연속한 쌍 {len(report.duplicates)}개",
            evidence=report.duplicates[0].where))
    if report.backwards:
        worst = min(report.backwards, key=lambda p: p.seconds or 0)
        report.findings.append(rules.finding(
            "qual-time-backwards", subject,
            f"시각이 뒤로 가는 쌍 {len(report.backwards)}개",
            evidence=f"{worst.where} {abs(worst.seconds or 0):.0f}초 뒤로",
            where=worst.where))
    if report.gaps:
        longest = max(report.gaps, key=lambda p: p.seconds or 0)
        report.findings.append(rules.finding(
            "qual-gap", subject, f"{GAP_SECONDS:.0f}초 넘게 끊긴 구간 {len(report.gaps)}개",
            evidence=f"가장 긴 끊김 {longest.seconds / 60:.1f}분 ({longest.where})",
            where=longest.where))
    if report.ele_spikes:
        worst = max(report.ele_spikes, key=lambda p: abs(p.climb or 0))
        report.findings.append(rules.finding(
            "qual-ele-spike", subject,
            f"{ELE_SPIKE_M:.0f}m 넘게 튀는 고도 {len(report.ele_spikes)}곳",
            evidence=f"{worst.where} {worst.climb:+.0f}m / {worst.distance:.1f}m",
            where=worst.where))

    elevations = gpx.all_elevations()
    if elevations and all(abs(value) < 0.01 for value in elevations):
        report.findings.append(rules.finding(
            "qual-ele-zero", subject, f"고도 {len(elevations)}개가 전부 0",
            evidence="고도 값이 채워지지 않은 기록"))

    if measurement.moving_time and measurement.elapsed:
        still = measurement.paused_time or 0.0
        if still >= 300 and measurement.moving_avg_speed:
            report.findings.append(rules.finding(
                "qual-stationary", subject,
                f"멈춰 있던 시간 {geo.pretty_duration(still)} "
                f"(전체의 {still / measurement.elapsed * 100:.0f}%)",
                evidence="멈춤은 출발 전·도착 후 머문 자리를 남긴다"))

    accuracy = accuracy_values(gpx)
    if accuracy:
        poor = [value for value in accuracy if value > HDOP_LIMIT]
        if poor:
            report.findings.append(rules.finding(
                "qual-hdop", subject,
                f"정확도가 나쁜 점 {len(poor)}개 (최대 {max(poor):.1f})",
                evidence=f"기준 hdop {HDOP_LIMIT:.0f} 초과 · 값이 있는 점 {len(accuracy)}개"))
    else:
        report.findings.append(rules.finding(
            "qual-no-accuracy", subject, "정확도(hdop·정밀도) 값이 파일에 없다",
            evidence="위치 오차를 알 수 없어 이 도구는 100m 단위로 넓게 판정한다"))
    return report
