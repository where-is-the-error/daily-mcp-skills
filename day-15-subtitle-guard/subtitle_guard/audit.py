"""재기 — 규칙을 돌려 점수·판정을 만들고, 사람이 읽을 보고서로 접는다."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from . import rules, text as textmod
from .models import Subtitle
from .profiles import Profile

LIMITS = """\
이 도구가 재는 것: 큐의 시간(SRT/VTT 에 적힌 값), 글자 수(Netflix 한국어 셈), 줄 수와 줄 길이,
큐 사이 간격·겹침, 장면 경계(장면 표를 준 경우에만).
재지 않는 것: 소리와 자막이 실제로 맞는지(오디오를 듣지 않는다), 번역·말의 의미,
자막이 화면 어디에 그려지는지(픽셀을 보지 않는다), 낭독 속도와 화자의 의도.
"""


@dataclass
class Stats:
    cues: int
    span_ms: int
    units_total: float
    cps_mean: float
    cps_p50: float
    cps_p95: float
    cps_max: float
    cps_max_cue: int
    line_units_max: float
    lines_mean: float
    duration_min: int
    duration_max: int
    gap_min: int
    overlap_ms: int


@dataclass
class Report:
    profile: Profile
    profile_reason: str
    children: bool
    findings: list[rules.Finding]
    stats: Stats
    score: int
    verdict: str
    media_ms: int | None = None

    def by_severity(self, severity: str) -> list[rules.Finding]:
        return [item for item in self.findings if item.severity == severity]

    def counts(self) -> dict[str, int]:
        return {severity: len(self.by_severity(severity)) for severity in (rules.BLOCK, rules.WARN, rules.INFO)}

    def rule_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for finding in self.findings:
            out[finding.rule_id] = out.get(finding.rule_id, 0) + 1
        return dict(sorted(out.items(), key=lambda item: (-item[1], item[0])))


def stats(subtitle: Subtitle, profile: Profile) -> Stats:
    cues = subtitle.cues
    durations = [cue.duration for cue in cues if cue.duration > 0]
    cps_values = [textmod.cps(textmod.units(cue.text), cue.duration) for cue in cues if cue.duration > 0]
    cps_values = [value for value in cps_values if value != float("inf")]
    ordered = sorted(cues, key=lambda cue: cue.start)
    gaps = [b.start - a.end for a, b in zip(ordered, ordered[1:])]
    overlaps = sum(max(0, a.end - b.start) for a, b in zip(ordered, ordered[1:]))
    best = max(cps_values) if cps_values else 0.0
    best_cue = 0
    if cps_values:
        for index, cue in enumerate(cues, start=1):
            if cue.duration > 0 and textmod.cps(textmod.units(cue.text), cue.duration) == best:
                best_cue = index
                break
    return Stats(
        cues=len(cues),
        span_ms=subtitle.span,
        units_total=sum(textmod.units(cue.text) for cue in cues),
        cps_mean=sum(cps_values) / len(cps_values) if cps_values else 0.0,
        cps_p50=median(cps_values) if cps_values else 0.0,
        cps_p95=_percentile(cps_values, 0.95),
        cps_max=best,
        cps_max_cue=best_cue,
        line_units_max=max((textmod.units(line) for cue in cues for line in cue.lines), default=0.0),
        lines_mean=sum(len(cue.lines) for cue in cues) / len(cues) if cues else 0.0,
        duration_min=min(durations) if durations else 0,
        duration_max=max(durations) if durations else 0,
        gap_min=min(gaps) if gaps else 0,
        overlap_ms=overlaps,
    )


def _percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(ratio * (len(ordered) - 1)))))
    return ordered[index]


PENALTY = {rules.BLOCK: 9.0, rules.WARN: 4.0, rules.INFO: 1.0}


def score(findings: list[rules.Finding]) -> int:
    """규칙마다 한 번 걸리면 크게, 같은 규칙이 반복되면 조금씩 깎는다."""
    per_rule: dict[str, int] = {}
    for finding in findings:
        per_rule[finding.rule_id] = per_rule.get(finding.rule_id, 0) + 1
    total = 100.0
    for rule_id, count in per_rule.items():
        total -= PENALTY[rules.RULES[rule_id].severity]
        total -= min(5, count - 1) * 0.3
    return int(max(0, round(total)))


def verdict(findings: list[rules.Finding]) -> str:
    if any(item.severity == rules.BLOCK for item in findings):
        return "보류"
    if any(item.severity == rules.WARN for item in findings):
        return "주의"
    return "통과"


def audit(subtitle: Subtitle, profile: Profile, *, profile_reason: str = "", children: bool = False,
          media_ms: int | None = None) -> Report:
    context = rules.Context(subtitle=subtitle, profile=profile, children=children, media_ms=media_ms)
    findings = rules.all_findings(context)
    return Report(
        profile=profile,
        profile_reason=profile_reason,
        children=children,
        findings=findings,
        stats=stats(subtitle, profile),
        score=score(findings),
        verdict=verdict(findings),
        media_ms=media_ms,
    )


def header(report: Report, name: str = "") -> list[str]:
    counts = report.counts()
    limit = report.profile.limit(report.children)
    first = f"{name or '(자막)'} — {report.profile.label}"
    return [
        first,
        f"점수 {report.score}/100 · 판정 {report.verdict}"
        f" · 막음 {counts[rules.BLOCK]} · 주의 {counts[rules.WARN]} · 참고 {counts[rules.INFO]}",
        "",
        f"기준: {report.profile.overview()}",
        f"      {report.profile.source}",
        f"      {report.profile.source_note}",
        (f"      고른 이유: {report.profile_reason}" if report.profile_reason else ""),
    ]


def summary_lines(report: Report) -> list[str]:
    stats_ = report.stats
    return [
        f"큐 {stats_.cues}개 · {stats_.span_ms / 1000:.1f}초 · 글자 {stats_.units_total:.0f}단위",
        f"읽기 속도 평균 {stats_.cps_mean:.1f} · 중앙 {stats_.cps_p50:.1f} · p95 {stats_.cps_p95:.1f}"
        f" · 최대 {stats_.cps_max:.1f} (#{stats_.cps_max_cue}) 단위/초",
        f"큐 길이 {stats_.duration_min}~{stats_.duration_max}ms · 줄 최대 {stats_.line_units_max:.0f}단위"
        f" · 평균 {stats_.lines_mean:.1f}줄"
        + (f" · 겹침 {stats_.overlap_ms}ms" if stats_.overlap_ms else ""),
    ]


def report_text(report: Report, name: str = "", limit: int = 12) -> str:
    lines = header(report, name)
    lines = [line for line in lines if line != ""]
    lines.append("")
    lines.extend(summary_lines(report))
    blocking = report.by_severity(rules.BLOCK)
    warning = report.by_severity(rules.WARN)
    shown: list[rules.Finding] = (blocking + warning)[:limit]
    if not shown:
        info = report.by_severity(rules.INFO)[:limit]
        shown = info
    if shown:
        lines.append("")
        lines.append("걸린 것" + (" (막는 항목 먼저)" if blocking else ""))
        for finding in shown:
            where = f"#{finding.cue}" if finding.cue else "파일"
            title = rules.RULES[finding.rule_id].title
            lines.append(f"  · {where} {title} — {finding.message}"
                         + (f" ({finding.detail})" if finding.detail else ""))
        hidden = (len(blocking) + len(warning)) - len(shown)
        if hidden > 0:
            lines.append(f"  … 외 {hidden}건")
    elif report.findings:
        lines.append("")
        lines.append("막는 항목 없음 — 참고 항목만 있음")
    lines.append("")
    lines.append(LIMITS.strip())
    return "\n".join(lines)
