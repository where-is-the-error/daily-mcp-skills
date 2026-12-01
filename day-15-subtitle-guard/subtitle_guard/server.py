"""MCP 배선 — 열한 툴. 읽기는 파일에서, 고치기는 쓰지 않는 한 메모리에서만.

    python -m subtitle_guard.server

    {"mcpServers": {"subtitle-guard": {
      "command": "python", "args": ["-m", "subtitle_guard.server"],
      "env": {"SUBTITLE_GUARD_DIR": "/path/to/subtitles"}}}}

`SUBTITLE_GUARD_DIR` 를 주면 상대 경로가 그 폴더 안으로 제한된다.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import emit, fix as fixmodule, profiles, rules
from .audit import LIMITS, audit, report_text, stats as stats_of
from .compare import compare
from .models import Subtitle
from .parse import parse_file, parse_scenes, parse_text
from .store import Store

OVERVIEW_TEXT = """subtitle-guard — 올리기 전에 자막이 '읽히는지' 잰다.

1. open_subtitles 로 SRT/VTT 한 편을 읽습니다 → ref. (scenes 로 장면 표를 함께 줄 수 있습니다)
2. reading_report 로 읽기 속도(단위/초)를, line_report 로 줄 길이·줄 수를,
   timing_report 로 겹침·간격·큐 길이를 봅니다.
3. find_problems 는 규칙 47종을 전부 돌려 막음/주의/참고로 나눕니다.
4. fix_plan 은 무엇을 바꿀지(dry run) 보여 주고, apply_fix 는 .fixed.srt 를 씁니다.
5. compare_reports 로 고치기 전/후를 같은 기준으로 다시 재서 잃은 어절이 0인지 확인합니다.

기준(profile): film(Netflix 한국어 16자·2줄·12자/초) · vertical(BBC 세로 9:16 25자·3줄) ·
shorts(쇼츠 실무 한 줄 14자). auto 는 큐 길이만 보고 고르고, 고른 이유를 말합니다.

태도
· 큐에 적힌 시간과 글자만 잽니다. 오디오를 듣지 않으므로 '소리와 맞는지'는 판정하지 않습니다.
· 글자를 새로 쓰지 않습니다. 고치는 것은 시간·줄바꿈·공백뿐이고, 모든 변경을 기록합니다.
· 판정하지 못하는 것은 통과로 바꾸지 않고 '모른다'고 적습니다.

""" + LIMITS

mcp = MCPServer(
    name="subtitle-guard",
    title="subtitle-guard",
    version="0.1.0",
    instructions=(
        "자막을 올리기 전에 읽기 속도·줄 길이·겹침·장면 경계를 재고, 시간과 줄바꿈만 고칩니다. "
        "open_subtitles 로 읽고, find_problems 로 규칙 47종을 돌리고, fix_plan 으로 고칠 것을 확인한 뒤 "
        "apply_fix 로 저장합니다. 오디오 동기화와 번역은 판정하지 않습니다."
    ),
)

STORE = Store()


def _root() -> Path | None:
    root = os.environ.get("SUBTITLE_GUARD_DIR")
    return Path(root) if root else None


def _path(value: str) -> str:
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    root = _root()
    return str(root / path) if root else str(path)


def _fail(exc: Exception) -> str:
    return f"⚠️ {exc}"


def _media(value: float | int | None) -> int | None:
    if not value:
        return None
    return int(round(float(value) * 1000))


def _open(ref: str):
    entry = STORE.get(ref)
    return entry


def _profile_for(entry, children: bool):
    return entry.profile


@mcp.tool()
def open_subtitles(path: str = "", text: str = "", filename: str = "", scenes: str = "",
                   profile: str = "auto", media_seconds: float = 0) -> str:
    """SRT/VTT 를 읽어 ref 를 준다 (판정 없음). path 또는 text 중 하나.

    scenes: 장면 표 JSON 문자열 — [{"start":0.0,"end":3.0,"text":"화면 문구"}, ...]
    profile: auto · film · vertical · shorts
    """
    try:
        if path.strip():
            subtitle = parse_file(_path(path))
            origin = path
        elif text.strip():
            subtitle = parse_text(text, name=filename or "(inline)", fmt=("vtt" if filename.endswith(".vtt") else None))
            origin = filename or "(inline)"
        else:
            raise ValueError("path 또는 text 중 하나가 필요합니다")
        if scenes.strip():
            subtitle = Subtitle(**{**subtitle.__dict__, "scenes": parse_scenes(scenes)})
        chosen, reason = profiles.resolve(profile, subtitle.cues)
        ref = STORE.put(subtitle, profile=chosen, media_ms=_media(media_seconds), origin=origin)
        stat_line = stats_of(subtitle, chosen)
        lines = [
            f"{origin} — {subtitle.format.upper()} · 인코딩 {subtitle.encoding}"
            + (f" ({subtitle.encoding_note})" if subtitle.encoding_note else ""),
            f"큐 {stat_line.cues}개 · {stat_line.span_ms / 1000:.2f}초 · 글자 {stat_line.units_total:.0f}단위"
            + (f" · 장면 {len(subtitle.scenes)}개" if subtitle.scenes else ""),
            f"기준: {chosen.overview()}",
            f"      고른 이유: {reason}",
        ]
        if subtitle.warnings:
            codes: dict[str, int] = {}
            for warning in subtitle.warnings:
                codes[warning.code] = codes.get(warning.code, 0) + 1
            lines.append("읽으면서 짐작한 것: " + ", ".join(f"{code}×{count}" for code, count in codes.items()))
        lines.append("")
        lines.append(f"ref: {ref} — 이 ref 로 reading_report · find_problems · fix_plan 을 부르세요")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def list_cues(ref: str, start_ms: int = 0, end_ms: int = 0, limit: int = 20) -> str:
    """큐를 번호·시간·글자와 함께 보여 준다 (시간 창 또는 앞에서 limit 개)."""
    try:
        entry = _open(ref)
        rows = []
        for index, cue in enumerate(entry.subtitle.cues, start=1):
            if end_ms and cue.start >= end_ms:
                continue
            if start_ms and cue.end <= start_ms:
                continue
            rows.append(f"  #{index:<4} {cue.start:>7}~{cue.end:<7} ({cue.duration:>5}ms) "
                        f"{cue.text[:44]}")
            if len(rows) >= max(1, min(200, limit)):
                break
        header = f"{ref} · 큐 {len(entry.subtitle)}개"
        return "\n".join([header] + rows) if rows else f"{header}\n(해당 구간에 큐 없음)"
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def timing_report(ref: str) -> str:
    """겹침·간격·큐 길이만 따로 — 시간 축에서 무엇이 어긋났는지."""
    try:
        entry = _open(ref)
        subtitle = entry.subtitle
        ordered = sorted(subtitle.cues, key=lambda cue: cue.start)
        overlaps = [(a, b) for a, b in zip(ordered, ordered[1:]) if b.start < a.end]
        gaps = [(b.start - a.end) for a, b in zip(ordered, ordered[1:])]
        zero = [cue for cue in subtitle.cues if cue.end <= cue.start]
        lines = [
            f"{ref} · {entry.origin}",
            f"큐 {len(subtitle)}개 · 첫 {min((c.start for c in subtitle.cues), default=0)}ms"
            f" ~ 끝 {subtitle.end_ms}ms",
        ]
        if zero:
            lines.append(f"길이 0 이하: {len(zero)}개")
        if overlaps:
            lines.append(f"겹침: {len(overlaps)}쌍 (합 {sum(a.end - b.start for a, b in overlaps)}ms)")
            for a, b in overlaps[:6]:
                lines.append(f"  · {a.start}~{a.end} ↔ {b.start}~{b.end} ({a.end - b.start}ms)")
        else:
            lines.append("겹침: 0")
        if gaps:
            lines.append(f"간격: 최소 {min(gaps)}ms · 최대 {max(gaps)}ms · 평균 {sum(gaps) / len(gaps):.0f}ms")
            tight = sum(1 for gap in gaps if gap < entry.profile.min_gap_ms) if entry.profile else 0
            if tight:
                lines.append(f"  · 최소 간격({entry.profile.min_gap_ms}ms)보다 좁은 곳 {tight}군데")
        durations = sorted(cue.duration for cue in subtitle.cues)
        if durations:
            lines.append(f"큐 길이: 최소 {durations[0]}ms · 중앙 {durations[len(durations) // 2]}ms"
                         f" · 최대 {durations[-1]}ms")
        lines.append("")
        lines.append("이 보고서는 SRT/VTT 에 적힌 시간만 봅니다 — 오디오와 맞는지는 판정하지 않습니다.")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def reading_report(ref: str, children: bool = False) -> str:
    """읽기 속도(단위/초) 분포와 가장 빠른 큐 — 글자가 시간 안에 읽히는지."""
    try:
        entry = _open(ref)
        profile = entry.profile or profiles.FILM
        from . import text as textmod

        limit = profile.limit(children)
        rows = []
        for index, cue in enumerate(entry.subtitle.cues, start=1):
            if cue.duration <= 0 or cue.blank:
                continue
            value = textmod.cps(textmod.units(cue.text), cue.duration)
            rows.append((value, index, cue))
        if not rows:
            return f"{ref} — 잴 큐가 없습니다"
        rows.sort(reverse=True)
        limit_units = textmod.units
        over = [row for row in rows if row[0] > limit]
        severe = [row for row in rows if row[0] > limit * profile.severe_factor]
        values = [row[0] for row in rows]
        lines = [
            f"{ref} · 기준 {profile.key} · 상한 {limit:g}단위/초" + (" (아동)" if children else ""),
            f"평균 {sum(values) / len(values):.1f} · 중앙 {sorted(values)[len(values) // 2]:.1f}"
            f" · 최대 {max(values):.1f} 단위/초",
            f"상한 초과 {len(over)}/{len(rows)} ({len(over) / len(rows):.0%}) · 그중 1.6배 초과 {len(severe)}",
        ]
        if over:
            lines.append("")
            lines.append("빠른 큐부터:")
            for value, index, cue in over[:10]:
                need = textmod.needed_ms(textmod.units(cue.text), limit)
                lines.append(f"  · #{index} {value:.1f}/초 — {cue.duration}ms (필요 {need}ms) {cue.text[:36]}")
        else:
            lines.append("상한을 넘는 큐가 없습니다.")
        total_units = sum(textmod.units(cue.text) for cue in entry.subtitle.cues)
        total_time = sum(max(0, cue.duration) for cue in entry.subtitle.cues)
        if total_time:
            lines.append("")
            lines.append(f"파일 전체: 글자 {total_units:.0f}단위 · 자막이 떠 있는 시간 {total_time / 1000:.1f}s"
                         f" · 필요한 시간 {textmod.needed_ms(total_units, limit) / 1000:.1f}s")
        lines.append("")
        lines.append("글자 수는 Netflix 한국어 셈(한글 1 · 라틴·공백·문장부호 0.5)입니다. "
                     "말의 의미나 번역 품질은 판정하지 않습니다.")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def line_report(ref: str, children: bool = False) -> str:
    """줄 길이·줄 수 — 한 화면에 몇 자가 들어가는지."""
    try:
        entry = _open(ref)
        profile = entry.profile or profiles.FILM
        from . import text as textmod

        limit = profile.line_units
        lines_over = []
        count_over = []
        widths = []
        for index, cue in enumerate(entry.subtitle.cues, start=1):
            widths.extend(textmod.units(line) for line in cue.lines if line.strip())
            for line in cue.lines:
                if textmod.units(line) > limit:
                    lines_over.append((index, textmod.units(line), line))
            if len(cue.lines) > profile.max_lines:
                count_over.append((index, len(cue.lines), cue.text))
        lines = [
            f"{ref} · 기준 {profile.key} · 줄 {limit:g}단위 × {profile.max_lines}줄",
            f"줄 {len(widths)}개 · 최대 {max(widths) if widths else 0:.1f}단위"
            f" · 평균 {sum(widths) / len(widths) if widths else 0:.1f}단위",
            f"줄 길이 초과 {len(lines_over)}줄 · 줄 수 초과 {len(count_over)}큐",
        ]
        for index, value, line in sorted(lines_over, reverse=True)[:8]:
            lines.append(f"  · #{index} {value:.1f}단위 — {line[:44]}")
        for index, count, text in count_over[:6]:
            lines.append(f"  · #{index} {count}줄 — {text[:40]}")
        lines.append("")
        lines.append("줄 길이는 화면 픽셀이 아니라 글자 단위입니다 — 실제 위치·폰트 크기는 판정하지 않습니다.")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def find_problems(ref: str, severity: str = "warn", children: bool = False) -> str:
    """규칙 47종을 돌려 걸린 것만. severity: block · warn · info."""
    try:
        entry = _open(ref)
        profile = entry.profile or profiles.FILM
        report = audit(entry.subtitle, profile, children=children, media_ms=entry.media_ms)
        wanted = {"block": {"block"}, "warn": {"block", "warn"}, "info": {"block", "warn", "info"}}
        keep = wanted.get(severity.lower(), {"block", "warn", "info"})
        shown = [finding for finding in report.findings if finding.severity in keep]
        lines = [
            f"{ref} · {profile.key} · 점수 {report.score}/100 · 판정 {report.verdict}",
            f"막음 {len(report.by_severity(rules.BLOCK))} · 주의 {len(report.by_severity(rules.WARN))}"
            f" · 참고 {len(report.by_severity(rules.INFO))}",
        ]
        if not shown:
            lines.append("걸린 항목이 없습니다.")
            return "\n".join(lines)
        lines.append("")
        per_rule: dict[str, list[int]] = {}
        for finding in shown:
            per_rule.setdefault(finding.rule_id, []).append(finding.cue)
        for rule_id, cues in sorted(per_rule.items(), key=lambda item: rules.SEVERITY_ORDER[rules.RULES[item[0]].severity]):
            info = rules.RULES[rule_id]
            where = ", ".join(f"#{cue}" for cue in cues[:6] if cue) or "파일"
            lines.append(f"  [{rules.SEVERITY_LABEL[info.severity]}] {rule_id} × {len(cues)} — {info.title}")
            lines.append(f"        {where}" + (" …" if len(cues) > 6 else ""))
            lines.append(f"        문제 아닌 때: {info.fine_when}")
        lines.append("")
        lines.append(LIMITS.strip())
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def fix_plan(ref: str, strip_markup: bool = False, children: bool = False) -> str:
    """무엇을 바꿀지 미리 보여 준다 (dry run — 아무것도 쓰지 않는다)."""
    try:
        entry = _open(ref)
        profile = entry.profile or profiles.FILM
        plan_ = fixmodule.plan(entry.subtitle, profile, strip_markup=strip_markup)
        before = audit(entry.subtitle, profile, children=children, media_ms=entry.media_ms)
        after = audit(plan_.fixed, profile, children=children, media_ms=entry.media_ms)
        comparison = compare(entry.subtitle, plan_.fixed, profile, children=children, media_ms=entry.media_ms)
        lines = [
            fixmodule.changes_text(plan_),
            "",
            comparison.text(entry.origin or ref),
            "",
            f"예상: 점수 {before.score} → {after.score} · 판정 {before.verdict} → {after.verdict}",
            "적용하려면 apply_fix(ref, out_path) 를 부르세요 — 그 전에는 파일이 바뀌지 않습니다.",
        ]
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def apply_fix(ref: str, out_path: str = "", strip_markup: bool = False, children: bool = False) -> str:
    """고친 자막을 .srt 로 쓰고 변경 기록(.changes.csv)을 남긴다. 원본은 건드리지 않는다."""
    try:
        entry = _open(ref)
        profile = entry.profile or profiles.FILM
        plan_ = fixmodule.plan(entry.subtitle, profile, strip_markup=strip_markup)
        if out_path.strip():
            target = Path(_path(out_path))
        else:
            base = Path(entry.origin) if entry.origin and entry.origin != "(inline)" else Path("subtitle.srt")
            target = base.with_suffix(".fixed.srt")
            if not target.is_absolute() and _root():
                target = _root() / target
        path = emit.write(plan_.fixed, target, "srt")
        changes_path = path.with_suffix(".changes.csv")
        changes_path.write_text(fixmodule.changes_csv(plan_), encoding="utf-8")
        after = audit(plan_.fixed, profile, children=children, media_ms=entry.media_ms)
        before = audit(entry.subtitle, profile, children=children, media_ms=entry.media_ms)
        new_ref = STORE.put(plan_.fixed, profile=profile, media_ms=entry.media_ms,
                            origin=str(path))
        lines = [
            f"저장: {path}",
            f"변경 기록: {changes_path}",
            f"바꾼 것 {len(plan_.changes)}건 — " + (" · ".join(plan_.summary()) or "없음"),
            f"점수 {before.score} → {after.score} · 판정 {before.verdict} → {after.verdict}",
        ]
        if plan_.notes:
            lines.extend(f"  · {note}" for note in plan_.notes)
        lines.append(f"고친 자막 ref: {new_ref} (compare_reports 로 원본과 비교할 수 있습니다)")
        return "\n".join(lines)
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def compare_reports(before_ref: str, after_ref: str, children: bool = False) -> str:
    """두 자막(고치기 전/후)을 같은 기준으로 다시 재서 비교한다."""
    try:
        before = _open(before_ref)
        after = _open(after_ref)
        profile = before.profile or profiles.FILM
        comparison = compare(before.subtitle, after.subtitle, profile, children=children,
                             media_ms=before.media_ms)
        return comparison.text(f"{before_ref} → {after_ref}")
    except Exception as exc:
        return _fail(exc)


@mcp.tool()
def rule_catalog() -> str:
    """규칙 47종 — 무엇을 재고, 언제 문제가 아닌지."""
    lines = []
    current = None
    for info in rules.catalog():
        if info.group != current:
            current = info.group
            lines.append(f"[{current}]")
        lines.append(f"  {rules.SEVERITY_LABEL[info.severity]:<3} {info.id:<22} {info.title}")
        lines.append(f"      재는 것: {info.checks}")
        lines.append(f"      문제 아닌 때: {info.fine_when}")
    lines.append("")
    lines.append(f"규칙 {len(rules.RULES)}종")
    return "\n".join(lines)


@mcp.tool()
def overview() -> str:
    """이 서버가 하는 일·하지 않는 일, 기준 세 가지."""
    return OVERVIEW_TEXT + "\n" + "\n".join(
        f"· {profile.overview()}\n  {profile.source}" for profile in profiles.PROFILES.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="subtitle-guard MCP 서버 (stdio)")
    parser.add_argument("--dir", default=None, help="자막 폴더 (SUBTITLE_GUARD_DIR)")
    args = parser.parse_args(argv)
    if args.dir:
        os.environ["SUBTITLE_GUARD_DIR"] = args.dir
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
