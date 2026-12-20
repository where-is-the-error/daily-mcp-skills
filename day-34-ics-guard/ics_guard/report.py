"""사람이 읽는 보고서 — 모든 보고서 끝에 이 도구가 판정하지 않는 것을 붙인다."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import fix as fix_mod
from . import rules as rules_mod
from .audit import Audit
from .events import METHODS
from .occurrences import Expansion, Occurrence
from .tz import fmt_offset

VERDICT_KO = {"pass": "통과", "warn": "주의", "hold": "보류"}
SEVERITY_KO = {"block": "막음", "warn": "주의", "info": "참고"}
SEVERITY_MARK = {"block": "■", "warn": "▲", "info": "·"}
KIND_KO = {"timed": "시각", "floating": "떠 있음(floating)", "all_day": "종일", "invalid": "읽지 못함"}

LIMITS = (
    "한계: 파일 안의 글자만 봅니다. 받는 사람의 캘린더 앱이 실제로 어떻게 보여 줄지(구현 차이·캐시·"
    "동기화)는 보증하지 않습니다. 떠 있는 시간(floating)과 종일 정렬은 UTC 순간이 없어 창 비교는 "
    "UTC 벽시계로 합니다. VTIMEZONE 전환표는 2100년까지 펼치고 그 뒤는 마지막 오프셋을 씁니다. "
    "유료·벤더 확장(Outlook/Google 전용 반복), 초대 발송·수락, 화면 품질, 악성 첨부 내용은 판정하지 않습니다. "
    "읽지 못한 것은 통과가 아닙니다."
)


def _fnum(v) -> str:
    return "?" if v is None else f"{v}"


def summary(audit: Audit) -> str:
    c = audit.counts()
    return (f"점수 {audit.score}/100 · 판정 {VERDICT_KO[audit.verdict]} "
            f"(막음 {c['block']} · 주의 {c['warn']} · 참고 {c['info']})")


def header(audit: Audit) -> str:
    name = Path(audit.path).name if audit.path else "(문자열)"
    cal = audit.cal
    ev = len(audit.events)
    series = sum(1 for e in audit.events if e.is_recurring)
    zones = len(audit.zone_used)
    parts = [name, f"{audit.file_bytes:,}B"]
    if cal is not None:
        comps = {}
        for ch in cal.children:
            comps[ch.name] = comps.get(ch.name, 0) + 1
        cpart = " · ".join(f"{k} {v}" for k, v in sorted(comps.items()) if k != "VTIMEZONE")
        if cpart:
            parts.append(cpart)
    parts.append(f"반복 {series} · 시간대 {zones}")
    return " · ".join(parts)


def group_table(audit: Audit) -> str:
    rows = [f"{'영역':<16}{'막음':>5}{'주의':>5}{'참고':>5}"]
    for group in rules_mod.GROUPS:
        fs = audit.by_group(group)
        rows.append(f"{rules_mod.GROUP_KO[group]:<16}"
                    f"{sum(1 for x in fs if x.severity == 'block'):>5}"
                    f"{sum(1 for x in fs if x.severity == 'warn'):>5}"
                    f"{sum(1 for x in fs if x.severity == 'info'):>5}")
    return "\n".join(rows)


def findings(audit: Audit, groups: list[str] | None = None, limit: int = 6,
             severity: str | None = None) -> str:
    order = {rules_mod.BLOCK: 0, rules_mod.WARN: 1, rules_mod.INFO: 2}
    chosen = [f for f in audit.findings
              if (not groups or f.group in groups) and (not severity or f.severity == severity)]
    chosen.sort(key=lambda f: (order[f.severity], f.group, f.id))
    if not chosen:
        return "걸린 것이 없습니다."
    lines: list[str] = []
    per_group: dict[str, int] = {}
    current = None
    for f in chosen:
        if groups is None and f.group != current:
            current = f.group
            lines.append("")
            lines.append(f"[{rules_mod.GROUP_KO[f.group]}]")
        per_group[f.group] = per_group.get(f.group, 0) + 1
        if per_group[f.group] > limit:
            continue
        lines.append(f"{SEVERITY_MARK[f.severity]} [{f.id}] {f.rule.title}")
        if f.evidence:
            lines.append(f"    측정 {f.evidence}")
        lines.append(f"    할 일 {f.rule.advice}")
    hidden = sum(max(0, c - limit) for c in per_group.values())
    if hidden:
        lines.append(f"... {hidden}건 더 (limit 을 올리면 보입니다)")
    return "\n".join(lines).strip("\n")


def structure_text(audit: Audit) -> str:
    cal = audit.cal
    if cal is None:
        return "VCALENDAR 를 찾지 못했습니다 — " + ("; ".join(i.detail or i.code for i in audit.parsed.issues[:3]) or "원인 미상")
    lines = ["[VCALENDAR]"]
    for name in ("VERSION", "PRODID", "CALSCALE", "METHOD", "X-WR-TIMEZONE"):
        p = cal.get(name)
        lines.append(f"  {name:<15} {p.value if p is not None else '(없음)'}")
    comps: dict[str, int] = {}
    for c in audit.parsed.all_components():
        comps[c.name] = comps.get(c.name, 0) + 1
    lines.append("컴포넌트 " + " · ".join(f"{k} {v}" for k, v in sorted(comps.items())))
    if audit.events:
        lines.append("")
        lines.append(f"{'#':>2} {'제목':<24} {'시작':<30} {'종류':<16} {'반복':<4} 상태")
        for ev in audit.events:
            title = (ev.summary or "(제목 없음)")[:22]
            start = ev.dtstart.with_tz_suffix() if ev.dtstart is not None else "(DTSTART 없음)"
            kind = KIND_KO.get(ev.kind, ev.kind)
            rep = "예" if ev.is_recurring else ""
            if ev.is_override:
                rep = "덮어쓰기"
            status = ev.status or ""
            lines.append(f"{ev.index + 1:>2} {title:<24} {start:<30} {kind:<16} {rep:<4} {status}")
    return "\n".join(lines)


def fold_text(audit: Audit) -> str:
    st = audit.parsed.stats
    lines = [
        f"물리 줄 {st.total_physical} · 논리 줄 {st.logical_lines} · CRLF {st.crlf} · LF만 {len(st.lf_only)} · CR만 {len(st.cr_only)}",
        f"BOM {'있음' if st.bom else '없음'} · 접힌 줄 {st.folded} (탭 {st.tab_continuations}) · 빈 줄 {len(st.blank_lines)}",
        f"최대 줄 {st.max_octets}옥텟 · 75옥텟 초과 {len(st.over75)}줄"
        + (f" (예: 줄 {st.over75[0][0]} {st.over75[0][1]}옥텟)" if st.over75 else ""),
        f"UTF-8 오류 줄 {len(st.invalid_utf8)} · 제어 문자 줄 {len(st.control_chars)} · 소문자 이름 {len(st.lowercase_names) or len(audit.codes('name-lowercase'))}",
    ]
    return "\n".join(lines)


def time_text(audit: Audit) -> str:
    if not audit.events:
        return "VEVENT 가 없습니다."
    lines: list[str] = []
    for ev in audit.events:
        title = ev.summary or ev.uid or f"#{ev.index + 1}"
        if ev.dtstart is None:
            lines.append(f"[{ev.index + 1}] {title} — DTSTART 없음 또는 읽지 못함")
            continue
        s = ev.dtstart.with_tz_suffix()
        kind = KIND_KO.get(ev.kind, ev.kind)
        seg = f"[{ev.index + 1}] {title} · {kind} · 시작 {s}"
        if ev.kind == "all_day":
            if ev.dtend is not None and ev.dtend.is_date:
                days = (ev.dtend.value - ev.dtstart.value).days
                seg += f" · 종료 {ev.dtend.iso()} (제외 끝) · {days}일"
            elif ev.duration is not None:
                seg += f" · DURATION {ev.duration.iso()}"
            else:
                seg += " · 종료 없음(1일로 해석)"
        else:
            if ev.dtend is not None:
                seg += f" · 종료 {ev.dtend.with_tz_suffix()}"
            if ev.duration is not None:
                seg += f" · DURATION {ev.duration.iso()}"
            if not ev.has_dtend and not ev.has_duration:
                seg += " · 종료 없음(0분으로 해석)"
            if ev.wall_state in ("gap", "ambiguous"):
                seg += " · " + ("봄 전진 구멍(없는 시각)" if ev.wall_state == "gap" else "가을 되돌림 겹침(두 번 있는 시각)")
        lines.append(seg)
        for r in ev.rrules:
            lines.append(f"      RRULE {r.raw}")
        if ev.exdates:
            lines.append("      EXDATE " + ", ".join(ct.with_tz_suffix() for ct in ev.exdates[:6])
                         + (f" 외 {len(ev.exdates) - 6}" if len(ev.exdates) > 6 else ""))
        if ev.rdates:
            lines.append("      RDATE " + ", ".join(ct.with_tz_suffix() for ct in ev.rdates[:6])
                         + (f" 외 {len(ev.rdates) - 6}" if len(ev.rdates) > 6 else ""))
        if ev.recurrence_id is not None:
            lines.append(f"      RECURRENCE-ID {ev.recurrence_id.with_tz_suffix()}")
    return "\n".join(lines)


def timezone_text(audit: Audit) -> str:
    lines: list[str] = []
    if not audit.zone_used:
        lines.append("TZID 를 쓰는 일정이 없습니다.")
    for tzid, src in sorted(audit.zone_used.items()):
        mark = {"vtimezone": "파일 안 VTIMEZONE", "iana": "IANA", "utc": "UTC(Z)", "unknown": "모름(막음)"}.get(src, src)
        lines.append(f"TZID {tzid} → {mark}")
    for vt in audit.resolver.vtimezones:
        lines.append(f"[VTIMEZONE {vt.tzid or '(TZID 없음)'}] 하위 {len(vt.subs)}개"
                     + (f" · 문제 {', '.join(vt.problems)}" if vt.problems else ""))
        info = audit.resolver.vtz.get(vt.tzid or "")
        for sub in vt.subs:
            line = (f"  {sub.kind}: DTSTART {sub.dtstart.strftime('%Y-%m-%dT%H:%M') if sub.dtstart else '?'} · "
                    f"{fmt_offset(sub.offset_from)} → {fmt_offset(sub.offset_to)}")
            if sub.rrule is not None:
                line += f" · {sub.rrule.raw}"
            lines.append(line)
        if info is not None:
            lines.append(f"  전환 {info.transition_count}개 (2100년까지 펼침)")
    if audit.x_wr_timezone:
        lines.append(f"X-WR-TIMEZONE {audit.x_wr_timezone}")
    shifts = []
    for ev in audit.events:
        pr = audit.probes.get(ev.index)
        if ev.is_recurring and pr and len(pr.offsets) > 1:
            shifts.append(f"  {ev.summary or ev.uid or ev.index}: 벽시계 {ev.dtstart.naive.strftime('%H:%M') if ev.dtstart else '?'} 유지 · "
                          f"UTC 오프셋 {' → '.join(fmt_offset(o) for o in pr.offsets)} · "
                          f"{pr.first_utc} … {pr.last_utc}")
    if shifts:
        lines.append("[서머타임을 넘는 반복]")
        lines.extend(shifts)
    return "\n".join(lines)


def recurrence_text(audit: Audit) -> str:
    if not audit.events:
        return "VEVENT 가 없습니다."
    lines: list[str] = []
    for ev in audit.events:
        title = ev.summary or ev.uid or f"#{ev.index + 1}"
        pr = audit.probes.get(ev.index)
        if not ev.is_recurring:
            lines.append(f"[{ev.index + 1}] {title} — 반복 아님")
            continue
        r = ev.rrules[0] if ev.rrules else None
        head = f"[{ev.index + 1}] {title} — {r.raw if r else '(RDATE 만)'}"
        lines.append(head)
        if r is not None and r.fatal:
            lines.append("    규칙을 펼칠 수 없음: " + ", ".join(sorted(set(r.codes()))))
            continue
        if pr is not None:
            lines.append(f"    400일 안 회차 {pr.count}개"
                         + (" (잘림)" if pr.truncated else "")
                         + (f" · 첫 {pr.first_local} / {pr.first_utc}" if pr.first_local else " · 회차 없음")
                         + (f" · 오프셋 {', '.join(fmt_offset(o) for o in pr.offsets)}" if pr.offsets else ""))
            if pr.unsynced:
                lines.append("    DTSTART 가 규칙의 첫 회차와 다름 (unsynced)")
        if ev.exdates:
            lines.append(f"    EXDATE {len(ev.exdates)}개 · RDATE {len(ev.rdates)}개")
        elif ev.rdates:
            lines.append(f"    RDATE {len(ev.rdates)}개")
    return "\n".join(lines)


def alarm_text(audit: Audit) -> str:
    total = sum(len(e.alarms) for e in audit.events)
    if total == 0:
        return "VALARM 이 없습니다."
    lines: list[str] = []
    for ev in audit.events:
        for al in ev.alarms:
            title = ev.summary or ev.uid or f"#{ev.index + 1}"
            trig = al.trigger_raw or "(TRIGGER 없음)"
            extra = []
            if al.trigger_related_end:
                extra.append("RELATED=END")
            if al.repeat is not None:
                extra.append(f"REPEAT={al.repeat}")
            if al.duration is not None:
                extra.append(f"DURATION {al.duration.iso()}")
            line = f"{title}: ACTION {al.action or '?'} · TRIGGER {trig}"
            if extra:
                line += " · " + " · ".join(extra)
            if al.problems:
                line += " · 문제 " + ", ".join(c for c, _ in al.problems)
            lines.append(line)
    return "\n".join(lines)


def attendee_text(audit: Audit) -> str:
    lines = [f"METHOD {audit.method or '(없음)'}"]
    any_att = False
    for ev in audit.events:
        title = ev.summary or ev.uid or f"#{ev.index + 1}"
        if ev.organizer or ev.attendees:
            any_att = True
            org = ev.organizer or "(ORGANIZER 없음)"
            lines.append(f"{title}: ORGANIZER {org} · ATTENDEE {len(ev.attendees)}명")
            for p in ev.attendees[:12]:
                cn = p.param_one("CN")
                lines.append(f"    {p.value} ({cn or 'CN 없음'})")
            if len(ev.attendees) > 12:
                lines.append(f"    … 외 {len(ev.attendees) - 12}명")
        if ev.attach_values:
            lines.append(f"    ATTACH {len(ev.attach_values)}개: " + ", ".join(v[:50] for v in ev.attach_values[:3]))
        if ev.url_values:
            lines.append(f"    URL " + ", ".join(v[:60] for v in ev.url_values[:3]))
        if ev.geo_value:
            lines.append(f"    GEO {ev.geo_value}")
    if not any_att:
        lines.append("ORGANIZER·ATTENDEE 가 없습니다 (게시된 달력 항목이면 정상).")
    return "\n".join(lines)


def occurrence_line(o: Occurrence, index: int | None = None) -> str:
    mark = ""
    if o.cancelled:
        mark = " · 취소"
    if o.override:
        mark += " · 덮어쓰기"
    prefix = f"{index:>2}. " if index is not None else ""
    if o.kind == "all_day":
        return f"{prefix}{o.local_iso} (종일) — {o.summary or o.uid}{mark}"
    if o.kind == "floating":
        return f"{prefix}{o.local_iso} · UTC 없음(floating) — {o.summary or o.uid}{mark}"
    state = ""
    if o.state == "gap":
        state = " · 봄 전진 구멍"
    elif o.state == "ambiguous":
        state = " · 가을 되돌림 겹침"
    return f"{prefix}{o.local_iso} · {o.utc_iso} — {o.summary or o.uid}{mark}{state}"


def occurrences_text(exp: Expansion, limit: int = 60) -> str:
    ws = exp.window_start.strftime("%Y-%m-%dT%H:%MZ")
    we = exp.window_end.strftime("%Y-%m-%dT%H:%MZ")
    lines = [f"창 {ws} ~ {we} (시작 포함·끝 제외) · 일정 {exp.events} · 반복 {exp.series}",
             f"활성 {len(exp.active)} · 취소 {len(exp.cancelled)}"
             + (" · 상한에 걸려 잘림 (truncated)" if exp.truncated else "")]
    if exp.errors:
        lines.append("오류/메모: " + "; ".join(exp.errors[:4]))
    if exp.active:
        lines.append("")
        lines.append("[활성]")
        for i, o in enumerate(exp.active[:limit], start=1):
            lines.append(occurrence_line(o, i))
        if len(exp.active) > limit:
            lines.append(f"… 외 {len(exp.active) - limit}개")
    if exp.cancelled:
        lines.append("")
        lines.append("[취소됨]")
        for i, o in enumerate(exp.cancelled[:limit], start=1):
            lines.append(occurrence_line(o, i))
    return "\n".join(lines)


def zone_matrix_text(rows: list[dict]) -> str:
    if not rows:
        return "그런 일정이 없습니다."
    lines: list[str] = []
    for row in rows:
        if "error" in row:
            lines.append(f"{row['zone']:<18} 모름 — {row['error']}")
            continue
        if row.get("kind") != "timed":
            lines.append(f"{row['zone']:<18} {row['local']} · {row.get('note', '')}")
            continue
        lines.append(f"{row['zone']:<18} {row['local']} ({row.get('weekday', '')})")
    return "\n".join(lines)


def fix_actions_text(audit: Audit) -> str:
    rows = fix_mod.fix_plan(audit)
    if not rows:
        return "고칠 것이 없습니다."
    lines: list[str] = []
    auto = [r for r in rows if r[1]]
    manual = [r for r in rows if not r[1]]
    if auto:
        lines.append("[자동] 새 파일에 정규화 사본을 씁니다")
        for rid, _, advice in auto:
            lines.append(f"  + [{rid}] {advice}")
    if manual:
        lines.append("[사람] 규칙·일정을 판단해서 고칩니다")
        for rid, _, advice in manual:
            lines.append(f"  · [{rid}] {advice}")
    return "\n".join(lines)


def fix_result_text(res: fix_mod.FixResult) -> str:
    lines = [
        f"새 파일 {res.out_path}",
        f"점수 {res.before_score} → {res.after_score} · 판정 {VERDICT_KO[res.before_verdict]} → {VERDICT_KO[res.after_verdict]}",
        f"해결 {len(res.resolved)}개" + (f" ({', '.join(res.resolved)})" if res.resolved else ""),
        f"남은 규칙 {len(res.remaining)}개" + (f" ({', '.join(res.remaining)})" if res.remaining else ""),
        f"새로 생긴 규칙 {len(res.added)}개" + (f" ({', '.join(res.added)})" if res.added else ""),
        f"일정 의미 보존(회차 지문): {'O' if res.preserved else 'X — 주의!'}",
        f"바이트 {res.bytes_before:,} → {res.bytes_after:,} · 논리 줄 {res.lines_before} → {res.lines_after}",
        "원본은 그대로 · 고친 것은 새 파일에만",
    ]
    return "\n".join(lines)


def compare_text(result: dict) -> str:
    lines = [
        f"점수 {result['before_score']} → {result['after_score']} · 판정 "
        f"{VERDICT_KO[result['before_verdict']]} → {VERDICT_KO[result['after_verdict']]}",
        f"해결 {len(result['resolved'])}개" + (f" ({', '.join(result['resolved'])})" if result["resolved"] else ""),
        f"남음 {len(result['kept'])}개" + (f" ({', '.join(result['kept'])})" if result["kept"] else ""),
        f"새로 생김 {len(result['added'])}개" + (f" ({', '.join(result['added'])})" if result["added"] else ""),
        f"일정 의미 보존(회차 지문): {'O' if result['preserved'] else 'X'}",
    ]
    return "\n".join(lines)


def to_json(audit: Audit) -> str:
    return json.dumps({
        "path": audit.path, "file_bytes": audit.file_bytes, "score": audit.score,
        "verdict": audit.verdict, "counts": audit.counts(),
        "events": len(audit.events),
        "findings": [f.as_dict() for f in audit.findings],
        "limits": LIMITS,
    }, ensure_ascii=False, indent=2)


def expansion_json(exp: Expansion) -> str:
    return json.dumps({
        "window_start": exp.window_start.isoformat(), "window_end": exp.window_end.isoformat(),
        "active": [o.as_dict() for o in exp.active], "cancelled": [o.as_dict() for o in exp.cancelled],
        "truncated": exp.truncated, "errors": exp.errors,
    }, ensure_ascii=False, indent=2, default=str)


def parse_window(value: str) -> datetime:
    """`2026-03-01`, `2026-03-01T00:00Z`, `2026-03-01T09:00` → aware UTC."""
    from datetime import timezone
    v = value.strip()
    if len(v) == 10:
        dt = datetime.strptime(v, "%Y-%m-%d")
    else:
        norm = v.replace("Z", "+00:00")
        dt = datetime.fromisoformat(norm)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
