"""MCP 배선 — 스무 개 툴. 원본 .ics 는 읽기만 하고, 고친 결과는 새 파일로 쓴다.

    python -m ics_guard.server

    {"mcpServers": {"ics-guard": {
      "command": "python", "args": ["-m", "ics_guard.server"],
      "env": {"ICS_GUARD_DIR": "/path/to/calendars"}}}}

`ICS_GUARD_DIR` 를 주면 읽기·쓰기 경로가 그 폴더 밖으로 나가지 않는다.
"""

from __future__ import annotations

import functools
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import audit as audit_mod
from . import fix as fix_mod
from . import report
from . import rules as rules_mod
from .occurrences import expand_calendar, zone_matrix

try:
    from mcp.server.mcpserver import MCPServer
except Exception as exc:  # pragma: no cover - only when mcp is missing
    raise SystemExit("mcp 패키지가 필요합니다: pip install 'mcp>=2.3,<3'") from exc

mcp = MCPServer(
    name="ics-guard",
    title="ics-guard",
    version="0.1.0",
    instructions=(
        "캘린더 초대(.ics)를 보내기·가져오기 전에 읽습니다. open_calendar 로 파일을, "
        "open_calendar_text 로 문자열을 열고 audit_calendar 로 점수·판정(통과/주의/보류)을 봅니다. "
        "structure_report·fold_report·time_report·timezone_report·recurrence_report·alarm_report·"
        "attendee_report 는 영역별 측정입니다. occurrences 로 창 안의 회차를 펼쳐 취소·덮어쓰기·"
        "EXDATE·서머타임 이동을 UTC 순간으로 확인하고, timezone_matrix 로 같은 순간이 여러 시간대에서 "
        "어떻게 읽히는지 봅니다. fix_plan 은 자동으로 고칠 것과 사람이 판단할 것을 나눕니다. "
        "write_fixed_calendar 는 정규화 사본을 새 파일에 쓰고 스스로 다시 재며(원본 덮어쓰기 거부), "
        "일정 의미가 보존됐는지 회차 지문으로 확인합니다. 판정하지 못한 것은 통과로 바꾸지 않습니다."
    ),
)

_STATE: dict[str, audit_mod.Audit] = {}


def safe(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, FileNotFoundError, FileExistsError, KeyError, OSError,
                json.JSONDecodeError) as exc:
            return f"오류: {exc}"
    return inner


def _root() -> Path | None:
    root = os.environ.get("ICS_GUARD_DIR")
    return Path(root).expanduser().resolve() if root else None


def _inside(path: Path) -> Path:
    root = _root()
    candidate = path.expanduser()
    if root and not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if root:
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"{path} 는 ICS_GUARD_DIR 밖입니다")
    return resolved


def _resolve_read(path: str) -> Path:
    resolved = _inside(Path(path))
    if not resolved.exists():
        raise FileNotFoundError(str(resolved))
    if resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    return resolved


def _resolve_write(path: str) -> Path:
    resolved = _inside(Path(path))
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"{path} 는 폴더입니다")
    if resolved.suffix.lower() != ".ics":
        raise ValueError("출력은 .ics 로 주세요")
    return resolved


def _ws(session: str = "default") -> audit_mod.Audit:
    if session not in _STATE:
        raise ValueError("먼저 open_calendar 또는 open_calendar_text 로 엽니다")
    return _STATE[session]


@mcp.tool()
@safe
def open_calendar(path: str, session: str = "default") -> str:
    """.ics 파일을 연다 — 점수·판정 요약과 걸린 규칙."""
    resolved = _resolve_read(path)
    audit = audit_mod.audit_file(resolved)
    _STATE[session] = audit
    lines = [f"열었습니다 — {resolved.name}", report.header(audit), report.summary(audit), ""]
    if audit.findings:
        lines.append(report.findings(audit, limit=4))
    else:
        lines.append("걸린 규칙이 없습니다.")
    return "\n".join(lines)


@mcp.tool()
@safe
def open_calendar_text(text: str, session: str = "default") -> str:
    """iCalendar 문자열 하나를 연다 (파일 없이)."""
    audit = audit_mod.audit_text(text)
    _STATE[session] = audit
    lines = [report.header(audit), report.summary(audit), "", report.findings(audit, limit=6)]
    return "\n".join(lines)


@mcp.tool()
@safe
def calendar_report(session: str = "default") -> str:
    """연 파일의 요약 — 점수·판정·영역별 개수."""
    audit = _ws(session)
    return "\n".join([report.header(audit), report.summary(audit), "", report.group_table(audit)])


@mcp.tool()
@safe
def audit_calendar(limit: int = 6, session: str = "default") -> str:
    """점수·판정과 걸린 규칙(측정값·할 일), 그리고 한계."""
    audit = _ws(session)
    return "\n".join([report.summary(audit), "", report.findings(audit, limit=limit), "",
                      report.LIMITS])


@mcp.tool()
@safe
def structure_report(session: str = "default") -> str:
    """VCALENDAR 속성·컴포넌트 개수·일정 목록."""
    return report.structure_text(_ws(session))


@mcp.tool()
@safe
def fold_report(session: str = "default") -> str:
    """줄바꿈(CRLF/LF)·BOM·75옥텟 접기·인코딩."""
    return report.fold_text(_ws(session))


@mcp.tool()
@safe
def time_report(session: str = "default") -> str:
    """일정마다 시작·종료·길이·종일·떠 있는 시간·DST 구멍/겹침."""
    return report.time_text(_ws(session))


@mcp.tool()
@safe
def timezone_report(session: str = "default") -> str:
    """쓰는 TZID·VTIMEZONE 전환표·서머타임을 넘는 반복의 UTC 이동."""
    return report.timezone_text(_ws(session))


@mcp.tool()
@safe
def recurrence_report(session: str = "default") -> str:
    """RRULE 파싱·400일 탐침 회차·오프셋·unsynced·빈 결과."""
    return report.recurrence_text(_ws(session))


@mcp.tool()
@safe
def alarm_report(session: str = "default") -> str:
    """VALARM 의 ACTION·TRIGGER·RELATED·REPEAT."""
    return report.alarm_text(_ws(session))


@mcp.tool()
@safe
def attendee_report(session: str = "default") -> str:
    """METHOD·ORGANIZER·ATTENDEE·ATTACH·URL·GEO."""
    return report.attendee_text(_ws(session))


@mcp.tool()
@safe
def occurrences(window_start: str = "", window_end: str = "", max_occurrences: int = 200,
                session: str = "default") -> str:
    """창 [시작, 끝) 안의 회차 — 활성·취소·덮어쓰기, UTC 순간, truncated."""
    audit = _ws(session)
    if window_start:
        ws = report.parse_window(window_start)
    else:
        ws = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    we = report.parse_window(window_end) if window_end else ws + timedelta(days=30)
    exp = expand_calendar(audit.parsed, audit.resolver, ws, we, max_occurrences=max(1, max_occurrences))
    return "\n".join([report.occurrences_text(exp), "", report.LIMITS])


@mcp.tool()
@safe
def event_detail(uid: str = "", index: int = 1, session: str = "default") -> str:
    """일정 하나의 자세한 사실 — DTSTART/DTEND·RRULE·EXDATE·RDATE·알람·참석자·탐침."""
    audit = _ws(session)
    ev = None
    if uid:
        ev = next((e for e in audit.events if e.uid == uid), None)
    elif 1 <= index <= len(audit.events):
        ev = audit.events[index - 1]
    if ev is None:
        raise ValueError("그런 일정이 없습니다")
    pr = audit.probes.get(ev.index)
    lines = [
        f"[{ev.index + 1}] {ev.summary or '(제목 없음)'} · UID {ev.uid or '(없음)'}",
        f"종류 {ev.kind} · DTSTART {ev.dtstart.with_tz_suffix() if ev.dtstart else '(없음)'}"
        + (f" · DTEND {ev.dtend.with_tz_suffix()}" if ev.dtend else "")
        + (f" · DURATION {ev.duration.iso()}" if ev.duration else ""),
        f"상태 {ev.status or '-'} · SEQUENCE {ev.sequence if ev.sequence is not None else '-'}"
        + (f" · RECURRENCE-ID {ev.recurrence_id.with_tz_suffix()}" if ev.recurrence_id else ""),
    ]
    if ev.rrules:
        for r in ev.rrules:
            lines.append(f"RRULE {r.raw}" + (f" — 문제 {', '.join(sorted(set(r.codes())))}" if r.issues else ""))
    if ev.exdates:
        lines.append("EXDATE " + ", ".join(ct.with_tz_suffix() for ct in ev.exdates[:8]))
    if ev.rdates:
        lines.append("RDATE " + ", ".join(ct.with_tz_suffix() for ct in ev.rdates[:8]))
    if ev.alarms:
        lines.append(f"VALARM {len(ev.alarms)}개: " + "; ".join(
            f"{a.action or '?'} {a.trigger_raw or '?'}" for a in ev.alarms))
    if ev.attendees:
        lines.append(f"ATTENDEE {len(ev.attendees)}명: " + ", ".join(
            p.value.replace("mailto:", "") for p in ev.attendees[:8]))
    if pr is not None and ev.dtstart is not None:
        lines.append(f"탐침(400일): 회차 {pr.count}개 · 첫 {pr.first_local} / {pr.first_utc} · 오프셋 "
                     + (", ".join(str(o) for o in pr.offsets) if pr.offsets else "-")
                     + (" · unsynced" if pr.unsynced else "") + (" · 잘림" if pr.truncated else ""))
    return "\n".join(lines)


@mcp.tool()
@safe
def timezone_matrix(uid: str = "", index: int = 0, zones: str = "UTC,Asia/Seoul,America/New_York,Europe/Berlin",
                    window_start: str = "", session: str = "default") -> str:
    """일정 하나(첫 회차 또는 window_start 이후 첫 회차)가 여러 시간대에서 어떻게 읽히는지."""
    audit = _ws(session)
    zone_list = [z.strip() for z in zones.split(",") if z.strip()] or None
    ws = report.parse_window(window_start) if window_start else None
    rows = zone_matrix(audit.parsed, audit.resolver, uid=uid or None, index=index,
                       zones=zone_list, window_start=ws)
    return report.zone_matrix_text(rows)


@mcp.tool()
@safe
def fix_plan(session: str = "default") -> str:
    """걸린 규칙 → 할 일. 자동으로 고칠 수 있는 것과 사람이 판단할 것을 나눈다."""
    return report.fix_actions_text(_ws(session))


@mcp.tool()
@safe
def write_fixed_calendar(output: str, session: str = "default") -> str:
    """정규화 사본을 새 .ics 로 쓰고 다시 잰다 — 원본 덮어쓰기 거부, 회차 지문 확인."""
    audit = _ws(session)
    out = _resolve_write(output)
    res = fix_mod.write_fixed_calendar(audit, out)
    return "\n".join([report.fix_result_text(res), "", report.LIMITS])


@mcp.tool()
@safe
def compare_calendars(before_path: str, after_path: str) -> str:
    """두 .ics 를 같은 잣대로 비교 — 해결·남음·새로 생김, 회차 지문 보존."""
    before = audit_mod.audit_file(_resolve_read(before_path))
    after = audit_mod.audit_file(_resolve_read(after_path))
    return report.compare_text(fix_mod.compare_audits(before, after))


@mcp.tool()
@safe
def rule_catalog(group: str = "") -> str:
    """규칙 목록. group: container·fold·component·time·timezone·recurrence·alarm·attendee·content."""
    rows = [f"{r.severity:<5} {r.group:<10} {r.id:<38} {r.title}" for r in rules_mod.by_group(group or None)]
    rows.append(f"\n규칙 {len(rules_mod.RULES)}개 · " + " · ".join(
        f"{g} {len(rules_mod.by_group(g))}" for g in rules_mod.GROUPS))
    return "\n".join(rows)


@mcp.tool()
@safe
def explain_rule(rule: str) -> str:
    """규칙 하나의 뜻·괜찮은 조건·할 일."""
    r = rules_mod.BY_ID.get(rule)
    if r is None:
        raise ValueError(f"그런 규칙이 없습니다: {rule}")
    return (f"[{r.id}] {r.title}\n영역 {r.group}({rules_mod.GROUP_KO[r.group]}) · 심각도 {r.severity}\n"
            f"괜찮은 조건: {r.fine_when}\n할 일: {r.advice}")


@mcp.tool()
@safe
def overview(session: str = "default") -> str:
    """이 서버가 무엇을 하고 무엇을 하지 않는지 (열린 파일이 있으면 요약도)."""
    text = overview_text()
    if session in _STATE:
        a = _STATE[session]
        text += "\n\n" + report.header(a) + "\n" + report.summary(a)
    return text


def overview_text() -> str:
    c = rules_mod.summary_counts()
    return (
        "ics-guard — 캘린더 초대(.ics)를 보내기·가져오기 전에 '이 반복이 실제로 언제인지' 재는 MCP.\n"
        f"규칙 {len(rules_mod.RULES)}종({len(rules_mod.GROUPS)}영역: 막음 {c['block']}·주의 {c['warn']}·참고 {c['info']}) · 툴 20개 · "
        "RFC 5545 파서·RRULE 엔진·VTIMEZONE 시간대를 직접 구현(런타임 의존성 mcp 뿐).\n"
        "점수: 막음 -25 · 주의 -8 · 참고 0 · 판정: 막음이 있으면 보류.\n"
        "반복은 현지 벽시계로 세고(서머타임을 넘으면 UTC 가 움직임), 창과 회차 상한으로만 펼치며 "
        "취소·덮어쓰기·EXDATE 를 구분합니다. 고치기는 정규화 사본을 새 파일에 쓰고 다시 재며 원본을 건드리지 않습니다.\n"
        "한계: 받는 사람 캘린더 앱이 실제로 어떻게 보여 줄지는 보증하지 않고, 떠 있는 시간·종일 정렬은 UTC 순간이 없어 "
        "창 비교가 UTC 벽시계 기준입니다. VTIMEZONE 전환표는 2100년까지 펼칩니다. "
        "벤더 전용 반복·초대 발송/수락·화면 품질·악성 첨부 내용은 판정하지 않습니다."
    )


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
