"""출력 — 같은 사실을 사람이 읽는 순서로.

점수·판정 → 한 줄 요약 → 걸린 것(증거 포함) → 측정값 → 한계. JSON 은 기계가 읽는 형태.
"""

from __future__ import annotations

import json

from . import geo, rules
from .bundle import LIMITS, Audit, Scan
from .model import MARK, Finding


def mark(severity: str) -> str:
    return MARK.get(severity, "·")


def render_findings(findings: list[Finding], limit: int = 30, evidence: bool = True) -> str:
    lines: list[str] = []
    for finding in findings[:limit]:
        lines.append(f"{mark(finding.severity)} [{finding.rule}] {finding.subject}: {finding.message}")
        if evidence and finding.evidence:
            lines.append(f"    증거 {finding.evidence}")
    if len(findings) > limit:
        lines.append(f"… 외 {len(findings) - limit}건")
    return "\n".join(lines)


def _measure_line(audit: Audit) -> str:
    m = audit.measurement
    if m is None or not m.points:
        return f"{audit.name} · 점 없음"
    bits = [f"{audit.name}", f"점 {m.points:,}", geo.pretty_distance(m.distance)]
    if m.moving_time is not None:
        bits.append(geo.pretty_duration(m.moving_time))
        if m.moving_avg_speed:
            bits.append(f"{m.moving_avg_speed * 3.6:.1f}km/h")
    if m.climb is not None:
        bits.append(f"오름 {m.climb:.0f}m")
    return " · ".join(bits)


def render_brief(audit: Audit, limit: int = 6) -> str:
    seen = audit.counts()
    lines = [
        f"점수 {audit.score}/100 · 판정 {audit.verdict} "
        f"(막음 {seen['block']} · 주의 {seen['warn']} · 참고 {seen['info']})",
        _measure_line(audit),
    ]
    if not audit.readable:
        lines.append("")
        lines.append(render_findings(audit.sorted(), limit=limit))
    return "\n".join(lines)


def render_summary(audit: Audit, limit: int = 8) -> str:
    lines = [render_brief(audit)]
    if not audit.readable:
        return "\n".join(lines)
    for area in rules.AREA_ORDER:
        group = audit.of_area(area)
        if not group:
            continue
        lines.append("")
        lines.append(f"{rules.AREA_TITLE[area]} — {len(group)}건")
        lines.append(render_findings(group, limit=limit, evidence=True))
    lines.append("")
    lines.append("한계 — " + LIMITS)
    return "\n".join(lines)


def render_area(audit: Audit, area: str, limit: int = 20) -> str:
    group = audit.of_area(area)
    title = rules.AREA_TITLE.get(area, area)
    if not group:
        return f"{title} — 걸린 것 없음"
    return f"{title} — {len(group)}건\n" + render_findings(group, limit=limit)


def render_measure(audit: Audit) -> str:
    m = audit.measurement
    if m is None or not m.points:
        return "측정할 점이 없습니다"
    lines = [
        f"{audit.name} — 점 {m.points:,} · 구간 {m.segments}",
        f"거리 {m.distance:.1f}m"
        + (f" · 3D {m.distance_3d:.1f}m" if m.distance_3d is not None else ""),
    ]
    if m.elapsed is not None:
        lines.append(f"걸린 시간 {geo.pretty_duration(m.elapsed)} · 움직인 시간 "
                     f"{geo.pretty_duration(m.moving_time or 0)} · 멈춤 "
                     f"{geo.pretty_duration(m.paused_time or 0)}")
        if m.avg_speed is not None:
            lines.append(f"평균 {m.avg_speed * 3.6:.1f}km/h · 움직인 평균 "
                         f"{(m.moving_avg_speed or 0) * 3.6:.1f}km/h · 최대 "
                         f"{(m.max_speed or 0) * 3.6:.1f}km/h ({m.max_speed_where})")
    if m.climb is not None:
        lines.append(f"오름 {m.climb:.0f}m · 내림 {m.descent:.0f}m (문턱 {m.ele_threshold:.0f}m) "
                     f"· 고도 {m.min_ele:.0f}~{m.max_ele:.0f}m · 문턱 없이 세면 오름 {m.climb_raw:.0f}m")
    lines.append(f"시각이 있는 점 {m.time_coverage * 100:.0f}% · 고도가 있는 점 "
                 f"{m.ele_coverage * 100:.0f}%")
    for note in m.notes:
        lines.append(f"· {note}")
    return "\n".join(lines)


def render_place(audit: Audit) -> str:
    p = audit.place
    if p is None or p.start is None:
        return "위치를 볼 점이 없습니다"
    lines = [
        f"{audit.name} — 위치",
        f"시작 {p.start.lat:.5f},{p.start.lon:.5f} → 끝 {p.end.lat:.5f},{p.end.lon:.5f} "
        f"({p.start_end_distance:.0f}m)",
        f"{'왕복 코스 — 시작한 자리로 돌아왔다' if p.round_trip else '왕복 아님'}",
    ]
    if p.start_dwell.points:
        dwell = (geo.pretty_duration(p.start_dwell.seconds)
                 if p.start_dwell.known_time else f"점 {p.start_dwell.points}개(시각 없음)")
        lines.append(f"출발 지점 50m 안 머묾 {dwell}")
    if p.end_dwell.points:
        dwell = (geo.pretty_duration(p.end_dwell.seconds)
                 if p.end_dwell.known_time else f"점 {p.end_dwell.points}개(시각 없음)")
        lines.append(f"도착 지점 50m 안 머묾 {dwell}")
    if p.loop_back:
        lines.append(f"중간에 시작 지점 {p.loop_back[0]:.0f}m 안을 다시 지남 (#{p.loop_back[1].index})")
    if p.home_distance is not None:
        lines.append(f"지정한 집까지 가장 가까운 점 {p.home_distance:.0f}m (300m 안 {p.home_points}개)")
    lines.append(f"경계 상자 반경 약 {p.radius / 1000:.2f}km · 시작점 1km 안에 점 "
                 f"{p.center_share * 100:.0f}%")
    return "\n".join(lines)


def render_scan(scan: Scan, limit: int = 6) -> str:
    summary = scan.summary()
    lines = [
        f"파일 {summary['files']}개 · 가장 나쁜 판정 {summary['worst']} · "
        f"막음 {summary['counts']['block']} · 주의 {summary['counts']['warn']}",
        f"왕복 코스 {summary['round_trips']}개 · 작성자 이름·이메일이 있는 파일 "
        f"{summary['with_author']}개 · 심박이 있는 파일 {summary['with_heart_rate']}개"
        + (f" · 읽지 못한 파일 {summary['unreadable']}개" if summary["unreadable"] else ""),
    ]
    for audit in scan.audits[:limit]:
        seen = audit.counts()
        lines.append(f"{mark('block' if seen['block'] else 'warn' if seen['warn'] else 'info')} "
                     f"{audit.score:3d} {audit.verdict} · {_measure_line(audit)}")
    if len(scan.audits) > limit:
        lines.append(f"… 외 {len(scan.audits) - limit}개")
    if scan.clusters and scan.clusters.findings:
        lines.append("")
        lines.append("여러 기록")
        lines.append(render_findings(scan.clusters.findings, limit=6))
    if scan.patterns and scan.patterns.findings:
        lines.append("")
        lines.append("습관")
        lines.append(render_findings(scan.patterns.findings, limit=6))
    return "\n".join(lines)


def render_clean(report) -> str:
    result = report.result
    lines = [
        f"전 {report.before.score}/100 {report.before.verdict} → "
        f"후 {report.after.score}/100 {report.after.verdict}",
        f"점 {result.points_before:,} → {result.points_after:,} "
        f"(지운 {result.removed:,} · 남긴 비율 {result.kept_share * 100:.0f}%)",
        f"시작점 {result.start_moved:.0f}m · 끝점 {result.end_moved:.0f}m 옮겨짐 "
        f"(가장 가까운 남은 점 {result.nearest_remaining:.0f}m / 반경 {result.radius:.0f}m)",
    ]
    if result.simplified_from:
        lines.append(f"단순화 {result.simplified_from:,} → {result.simplified_to:,} "
                     f"(최대 벗어남 {result.max_deviation:.1f}m)")
    if result.corridor:
        lines.append(f"남은 점의 방향 집중도 {result.corridor:.2f} "
                     f"({'한 방향으로 남음' if result.corridor >= 0.75 else '흩어짐'})")
    lines.append(f"사라진 규칙 {len(report.gone)}종" + (f": {', '.join(report.gone[:8])}" if report.gone else ""))
    if report.left:
        lines.append(f"남은 규칙 {len(report.left)}종: {', '.join(report.left[:8])}")
    for note in result.notes:
        lines.append(f"· {note}")
    return "\n".join(lines)


def render_json(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)
