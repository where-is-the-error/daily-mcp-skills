"""측정 → 규칙 → 점수·판정. 원본 바이트는 건드리지 않는다."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import rules as rules_mod
from .events import EventInfo, extract_events
from .occurrences import probe_series
from .parser import ParseResult, parse_bytes
from .tz import ZoneResolver, parse_vtimezone, resolve_wall
from .values import CalTime

PROBE_SPAN_DAYS = 400
PROBE_MAX = 60


@dataclass
class Finding:
    rule: rules_mod.Rule
    evidence: str = ""

    @property
    def id(self) -> str:
        return self.rule.id

    @property
    def severity(self) -> str:
        return self.rule.severity

    @property
    def group(self) -> str:
        return self.rule.group

    def as_dict(self) -> dict:
        return {"id": self.rule.id, "group": self.rule.group, "severity": self.rule.severity,
                "title": self.rule.title, "evidence": self.evidence, "advice": self.rule.advice}


@dataclass
class ProbeInfo:
    count: int = 0
    first_local: str | None = None
    first_utc: str | None = None
    last_utc: str | None = None
    offsets: list[int] = field(default_factory=list)
    unsynced: bool = False
    truncated: bool = False
    hit_cap: bool = False


@dataclass
class Audit:
    parsed: ParseResult
    path: str | None
    file_bytes: int
    resolver: ZoneResolver
    events: list[EventInfo]
    probes: dict[int, ProbeInfo] = field(default_factory=dict)
    zone_used: dict[str, str] = field(default_factory=dict)
    vtz_tzids: set[str] = field(default_factory=set)
    unknown_tzids: set[str] = field(default_factory=set)
    x_wr_timezone: str | None = None
    issue_index: dict[str, list[str]] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    verdict: str = "pass"

    @property
    def cal(self):
        return self.parsed.main

    @property
    def vcalendars(self):
        return self.parsed.vcalendars

    def cal_prop(self, name: str) -> str | None:
        cal = self.cal
        return cal.value(name) if cal is not None else None

    @property
    def method(self) -> str | None:
        m = self.cal_prop("METHOD")
        return m.strip().upper() if m is not None else None

    def has(self, rule_id: str) -> bool:
        return any(f.id == rule_id for f in self.findings)

    def by_severity(self, severity: str) -> list[Finding]:
        return [f for f in self.findings if f.severity == severity]

    def by_group(self, group: str) -> list[Finding]:
        return [f for f in self.findings if f.group == group]

    def counts(self) -> dict[str, int]:
        return {sev: len(self.by_severity(sev)) for sev in (rules_mod.BLOCK, rules_mod.WARN, rules_mod.INFO)}

    def codes(self, code: str) -> list[str]:
        return self.issue_index.get(code, [])


def _event_label(ev: EventInfo) -> str:
    name = ev.summary or ev.uid or f"#{ev.index + 1}"
    return name if len(name) <= 24 else name[:23] + "…"


def _end_tz(ev: EventInfo, resolver: ZoneResolver):
    if ev.dtend is None:
        return None
    if ev.dtend.is_utc:
        return timezone.utc
    if ev.dtend.tzid:
        tz, _ = resolver.resolve(ev.dtend.tzid)
        return tz
    if ev.kind == "timed":
        return ev.tz
    return None


def compare_end(ev: EventInfo, resolver: ZoneResolver) -> str | None:
    """DTEND 가 DTSTART 보다 앞('before')·같음('equal')인지. 비교 불가면 None."""
    if ev.dtstart is None or ev.dtend is None:
        return None
    s, e = ev.dtstart, ev.dtend
    if s.is_date and e.is_date:
        s_v, e_v = s.value, e.value
    elif not s.is_date and not e.is_date:
        if ev.kind == "floating" and not e.tzid and not e.is_utc:
            s_v, e_v = s.naive, e.naive
        else:
            s_tz = ev.tz if ev.kind == "timed" else None
            e_tz = _end_tz(ev, resolver)
            if s_tz is not None and e_tz is not None:
                s_v = resolve_wall(s.naive, s_tz).utc
                e_v = resolve_wall(e.naive, e_tz).utc
            else:
                s_v, e_v = s.naive, e.naive
    else:
        return None
    if s_v is None or e_v is None:
        return None
    if e_v < s_v:
        return "before"
    if e_v == s_v:
        return "equal"
    return None


def build_audit(parsed: ParseResult, *, path: str | None = None, file_bytes: int | None = None) -> Audit:
    root_cals = parsed.vcalendars
    vtz_components = []
    for root in parsed.roots:
        vtz_components.extend(root.walk("VTIMEZONE"))
    vtimezones = [parse_vtimezone(c) for c in vtz_components]
    resolver = ZoneResolver(vtimezones)
    events, _ = extract_events(parsed, resolver)
    x_wr = None
    for cal in root_cals:
        p = cal.get("X-WR-TIMEZONE")
        if p is not None:
            x_wr = p.value.strip()
            break

    issue_index: dict[str, list[str]] = {}

    def add(code: str, detail: str) -> None:
        issue_index.setdefault(code, []).append(detail)

    for issue in parsed.issues:
        add(issue.code, f"줄 {issue.line}" + (f": {issue.detail}" if issue.detail else ""))

    zone_used: dict[str, str] = {}
    unknown: set[str] = set()
    probes: dict[int, ProbeInfo] = {}
    for ev in events:
        label = _event_label(ev)
        for code, detail in ev.dtstart_issues + ev.dtend_issues + ev.dtstamp_issues + ev.recurrence_id_issues:
            add(code, f"{label}: {detail}")
        for code, detail in ev.duration_issues:
            add(code, f"{label}: {detail}")
        for code, detail in ev.rdate_issues + ev.exdate_issues:
            add(code, f"{label}: {detail}")
        for rule in ev.rrules:
            for rissue in rule.issues:
                add(rissue.code, f"{label}: {rissue.detail}")
        for alarm in ev.alarms:
            for code, detail in alarm.problems:
                add(code, f"{label}: {detail}")
        if ev.dtstart is not None and ev.dtstart.tzid:
            tzid = ev.dtstart.tzid
            zone_used[tzid] = ev.tz_source or "unknown"
            if ev.tz_source == "unknown":
                unknown.add(tzid)
        for ct in [*ev.rdates, *ev.exdates, *([ev.recurrence_id] if ev.recurrence_id else [])]:
            if ct.tzid and not ct.is_utc:
                tz, source = resolver.resolve(ct.tzid)
                zone_used.setdefault(ct.tzid, source)
                if tz is None:
                    unknown.add(ct.tzid)
        if ev.dtstart is not None and ev.kind != "invalid":
            occs, truncated, hit_cap, unsynced = probe_series(ev, resolver, span_days=PROBE_SPAN_DAYS,
                                                              max_results=PROBE_MAX)
            offsets = sorted({o.offset_seconds for o in occs if o.offset_seconds is not None})
            probes[ev.index] = ProbeInfo(
                count=len(occs),
                first_local=occs[0].local_iso if occs else None,
                first_utc=occs[0].utc_iso if occs else None,
                last_utc=occs[-1].utc_iso if occs else None,
                offsets=offsets, unsynced=unsynced, truncated=truncated, hit_cap=hit_cap)
        else:
            probes[ev.index] = ProbeInfo()

    audit = Audit(parsed=parsed, path=path, file_bytes=file_bytes if file_bytes is not None else len(parsed.raw),
                  resolver=resolver, events=events, probes=probes, zone_used=zone_used,
                  vtz_tzids={vt.tzid for vt in vtimezones if vt.tzid}, unknown_tzids=unknown,
                  x_wr_timezone=x_wr, issue_index=issue_index)
    return evaluate(audit)


def evidence_for(a: Audit, rule: rules_mod.Rule) -> str:
    rid = rule.id
    p = a.parsed
    st = p.stats
    if rid == "bare-lf":
        return f"LF 줄 {len(st.lf_only)}개 (예: {st.lf_only[:5]}) · CRLF {st.crlf}개"
    if rid == "bare-cr":
        return f"CR 줄 {len(st.cr_only)}개 (예: {st.cr_only[:5]})"
    if rid == "bom-present":
        return "파일 맨 앞 UTF-8 BOM (EF BB BF)"
    if rid == "invalid-utf8":
        return f"UTF-8 로 못 읽는 줄 {st.invalid_utf8[:6]}"
    if rid == "line-over-75-octets":
        worst = max(st.over75, key=lambda t: t[1])
        return f"75옥텟 초과 {len(st.over75)}줄 · 최대 {worst[1]}옥텟(줄 {worst[0]}) · 최대 {st.max_octets}옥텟"
    if rid == "fold-continuation-orphan":
        return f"줄 {st.orphan_continuations[:5]}"
    if rid == "control-char":
        return f"제어 문자 있는 줄 {st.control_chars[:5]}"
    if rid == "blank-line":
        return f"빈 줄 {len(st.blank_lines)}개 (줄 {st.blank_lines[:5]})"
    if rid == "name-lowercase":
        return ", ".join(a.codes("name-lowercase")[:4])
    if rid == "content-line-malformed":
        return "; ".join(a.codes("content-line-malformed")[:3])
    if rid == "param-malformed":
        return "; ".join((a.codes("param-malformed") + a.codes("param-quote-unclosed"))[:3])
    if rid == "vtimezone-unused":
        return ", ".join(sorted(a.vtz_tzids - set(a.zone_used.keys()))[:5])
    if rid == "x-wr-timezone-invalid":
        return f"X-WR-TIMEZONE:{a.x_wr_timezone}"
    if rid == "version-not-2.0":
        return f"VERSION:{a.cal_prop('VERSION')}"
    if rid == "method-unknown":
        return f"METHOD:{a.cal_prop('METHOD')}"
    if rid == "missing-dtstamp":
        return ", ".join(_event_label(e) for e in a.events if not e.has_dtstamp)[:80]
    if rid == "dtstamp-not-utc":
        vals = [e.dtstamp.raw for e in a.events if e.dtstamp is not None and not e.dtstamp.is_utc]
        return ", ".join(vals[:3])
    if rid == "duplicate-uid":
        seen: dict[str, int] = {}
        for e in a.events:
            if e.uid and not e.is_override:
                seen[e.uid] = seen.get(e.uid, 0) + 1
        dup = [u for u, n in seen.items() if n > 1]
        return f"UID {len(dup)}개 중복 (예: {dup[0][:36]})" if dup else ""
    if rid == "missing-summary":
        return ", ".join(_event_label(e) for e in a.events if e.summary is None)[:80]
    if rid == "dtend-and-duration":
        names = [_event_label(e) for e in a.events if e.has_dtend and e.has_duration]
        return ", ".join(names)[:80]
    if rid in ("dtend-before-dtstart", "dtend-equals-dtstart"):
        out = []
        for e in a.events:
            cmp = compare_end(e, a.resolver)
            if (rid == "dtend-before-dtstart" and cmp == "before") or (rid == "dtend-equals-dtstart" and cmp == "equal"):
                out.append(f"{_event_label(e)} {e.dtstart.iso() if e.dtstart else '?'} → {e.dtend.iso() if e.dtend else '?'}")
        return "; ".join(out[:3])
    if rid == "missing-dtend-duration":
        names = [_event_label(e) for e in a.events if e.has_dtstart and not e.has_dtend and not e.has_duration]
        return ", ".join(names)[:80]
    if rid == "date-type-mismatch":
        out = [f"{_event_label(e)} {'DATE' if e.dtstart.is_date else 'DATE-TIME'} vs "
               f"{'DATE' if e.dtend.is_date else 'DATE-TIME'}"
               for e in a.events if e.dtstart is not None and e.dtend is not None
               and e.dtstart.is_date != e.dtend.is_date]
        return "; ".join(out[:3])
    if rid == "all-day-multiday":
        out = []
        for e in a.events:
            if e.kind == "all_day" and e.dtstart is not None and e.dtend is not None and e.dtend.is_date:
                days = (e.dtend.value - e.dtstart.value).days
                if days > 1:
                    out.append(f"{_event_label(e)} {e.dtstart.iso()}→{e.dtend.iso()} ({days}일, DTEND 제외 끝)")
        return "; ".join(out[:3])
    if rid == "dtend-tz-different":
        out = []
        for e in a.events:
            if e.dtstart is None or e.dtend is None or e.dtstart.is_date or e.dtend.is_date:
                continue
            s_key = "UTC" if e.dtstart.is_utc else (e.dtstart.tzid or "floating")
            e_key = "UTC" if e.dtend.is_utc else (e.dtend.tzid or ("floating" if e.kind == "floating" else s_key))
            if s_key != e_key:
                out.append(f"{_event_label(e)} {s_key} vs {e_key}")
        return "; ".join(out[:3])
    if rid in ("tzid-with-z", "tzid-on-date"):
        return "; ".join(a.codes(rid)[:3])
    if rid == "tzid-unknown":
        return "모르는 TZID " + ", ".join(sorted(a.unknown_tzids)[:4])
    if rid == "tzid-without-vtimezone":
        missing = sorted({tz for tz, src in a.zone_used.items() if src == "iana" and tz not in a.vtz_tzids})
        return "VTIMEZONE 없음 " + ", ".join(missing[:4])
    if rid in ("floating-time", "floating-recurring"):
        out = [_event_label(e) for e in a.events if e.kind == "floating"
               and (rid != "floating-recurring" or e.is_recurring)]
        return ", ".join(out)[:80]
    if rid == "dst-gap-time":
        out = [f"{_event_label(e)} {e.dtstart.iso()} [{e.tzid}]" for e in a.events if e.wall_state == "gap"]
        return "; ".join(out[:3])
    if rid == "dst-ambiguous-time":
        out = [f"{_event_label(e)} {e.dtstart.iso()} [{e.tzid}]" for e in a.events if e.wall_state == "ambiguous"]
        return "; ".join(out[:3])
    if rid == "dst-shift-in-series":
        out = []
        for e in a.events:
            pr = a.probes.get(e.index)
            if e.is_recurring and pr and len(pr.offsets) > 1:
                offs = pr.offsets
                out.append(f"{_event_label(e)} 벽시계 {e.dtstart.naive.strftime('%H:%M') if e.dtstart else '?'} 유지 · "
                           f"UTC 오프셋 {'/'.join(_off_txt(o) for o in offs)} · 첫 {pr.first_utc} → 마지막 {pr.last_utc}")
        return "; ".join(out[:2])
    if rid in ("rrule-empty-result", "rrule-unsynced-dtstart"):
        out = []
        for e in a.events:
            pr = a.probes.get(e.index)
            if not e.rrules or e.rrules[0].fatal or pr is None:
                continue
            if rid == "rrule-empty-result" and pr.count == 0:
                out.append(f"{_event_label(e)}: {e.rrules[0].raw[:72]}")
            if rid == "rrule-unsynced-dtstart" and pr.unsynced:
                out.append(f"{_event_label(e)} DTSTART {e.dtstart.iso() if e.dtstart else '?'} ≠ 규칙 첫 회차")
        return "; ".join(out[:3])
    if rid in ("rrule-duplicate",):
        return ", ".join(_event_label(e) for e in a.events if len(e.rrules) > 1)[:80]
    if rid == "rrule-unbounded-fast":
        out = []
        for e in a.events:
            for r in e.rrules:
                if r.freq in ("SECONDLY", "MINUTELY", "HOURLY") and r.count is None and r.until is None:
                    out.append(f"{_event_label(e)} {r.freq} 무한")
        return "; ".join(out[:3])
    if rid == "rrule-count-large":
        out = [f"{_event_label(e)} COUNT={e.rrules[0].count}" for e in a.events
               if e.rrules and e.rrules[0].count and e.rrules[0].count > 1000]
        return "; ".join(out[:3])
    if rid == "rrule-no-end":
        out = [f"{_event_label(e)} {e.rrules[0].freq} 무한" for e in a.events
               if e.rrules and e.rrules[0].count is None and e.rrules[0].until is None]
        return "; ".join(out[:3])
    if rid == "exdate-type-mismatch":
        out = []
        for e in a.events:
            if e.dtstart is None:
                continue
            for ct in [*e.exdates, *e.rdates, *([e.recurrence_id] if e.recurrence_id else [])]:
                if ct.is_date != e.dtstart.is_date:
                    out.append(f"{_event_label(e)} DTSTART {'DATE' if e.dtstart.is_date else 'DATE-TIME'} vs "
                               f"{'DATE' if ct.is_date else 'DATE-TIME'} ({ct.raw[:20]})")
                    break
        return "; ".join(out[:3])
    if rid == "exdate-without-rrule":
        out = [_event_label(e) for e in a.events if e.exdate_props and not e.rrules]
        return ", ".join(out)[:80]
    if rid == "exdate-invalid":
        return "; ".join((a.codes("datetime-format-invalid") + a.codes("datetime-value-invalid"))[:2])
    if rid == "recurrence-id-on-recurring":
        out = [_event_label(e) for e in a.events if e.is_override and e.is_recurring]
        return ", ".join(out)[:80]
    if rid == "recurrence-id-orphan":
        masters = {e.uid for e in a.events if not e.is_override and e.uid}
        out = [_event_label(e) for e in a.events if e.is_override and e.uid and e.uid not in masters]
        return ", ".join(out)[:80]
    if rid == "recurrence-id-cancelled":
        out = [f"{_event_label(e)} STATUS:CANCELLED" for e in a.events if e.status == "CANCELLED"]
        return "; ".join(out[:3])
    if rid == "valarm-many":
        out = [f"{_event_label(e)} 알람 {len(e.alarms)}개" for e in a.events if len(e.alarms) > 3]
        return "; ".join(out[:3])
    if rid == "valarm-trigger-zero":
        out = [f"{_event_label(e)} TRIGGER:PT0S" for e in a.events
               for al in e.alarms if al.trigger_duration is not None and al.trigger_duration.total_seconds() == 0]
        return "; ".join(out[:3])
    if rid in ("organizer-not-mailto", "method-request-without-organizer", "method-request-without-attendee",
               "cancel-without-sequence", "many-attendees", "duplicate-attendee"):
        if rid == "method-request-without-organizer":
            return f"METHOD:{a.method} · ORGANIZER 없음"
        if rid == "method-request-without-attendee":
            return f"METHOD:{a.method} · ATTENDEE 0명"
        if rid == "organizer-not-mailto":
            vals = [e.organizer for e in a.events if e.organizer and e.organizer_not_mailto]
            return ", ".join(vals[:2])[:80]
        if rid == "cancel-without-sequence":
            vals = [_event_label(e) for e in a.events if e.status == "CANCELLED" and (e.sequence is None or e.sequence == 0)]
            return ", ".join(vals)[:80]
        if rid == "many-attendees":
            out = [f"{_event_label(e)} {len(e.attendees)}명" for e in a.events if len(e.attendees) > 20]
            return "; ".join(out[:3])
        if rid == "duplicate-attendee":
            out = []
            for e in a.events:
                seen: set[str] = set()
                for att in e.attendees:
                    addr = (att.value.strip().lower())
                    if addr in seen:
                        out.append(f"{_event_label(e)}: {addr[:40]}")
                        break
                    seen.add(addr)
            return "; ".join(out[:3])
    if rid in ("attendee-not-mailto", "attendee-email-invalid", "attendee-without-cn"):
        out = []
        for e in a.events:
            for att in e.attendees:
                v = att.value.strip()
                addr = v[7:] if v.lower().startswith("mailto:") else v
                if rid == "attendee-not-mailto" and not v.lower().startswith("mailto:"):
                    out.append(v[:40])
                elif rid == "attendee-email-invalid" and "@" not in addr:
                    out.append(v[:40])
                elif rid == "attendee-without-cn" and att.param_one("CN") is None:
                    out.append(addr[:40])
        return ", ".join(out[:4])
    if rid in ("attach-url", "url-http", "url-with-userinfo"):
        out = []
        for e in a.events:
            for v in e.attach_values + e.url_values:
                low = v.lower()
                if rid == "attach-url" and v in e.attach_values and low.startswith(("http://", "https://")):
                    out.append(v[:60])
                if rid == "url-http" and low.startswith("http://"):
                    out.append(v[:60])
                if rid == "url-with-userinfo" and "@" in low.split("://", 1)[-1].split("/", 1)[0]:
                    out.append(v[:60])
        return ", ".join(out[:3])
    if rid == "geo-format-invalid":
        return ", ".join(e.geo_value for e in a.events if e.geo_value)[:80]
    if rid in ("description-long", "summary-long"):
        out = []
        for e in a.events:
            text = e.description if rid == "description-long" else e.summary
            if text and len(text) > (1000 if rid == "description-long" else 200):
                out.append(f"{_event_label(e)} {len(text)}자")
        return "; ".join(out[:3])
    if rid in ("component-unclosed", "component-mismatch", "stray-end", "nested-vcalendar",
               "property-outside-component"):
        return "; ".join(a.codes(rid)[:3])
    if rid == "unknown-component":
        names = [c.name for c in a.parsed.all_components()
                 if c.name not in rules_mod.STANDARD_COMPONENTS and not c.name.startswith("X-")]
        return ", ".join(sorted(set(names))[:5])
    if rid == "orphan-valarm":
        names = [c.parent.name if c.parent else "(없음)" for c in a.parsed.all_components()
                 if c.name == "VALARM" and (c.parent is None or c.parent.name not in ("VEVENT", "VTODO"))]
        return ", ".join(names[:3])
    if rid.startswith("valarm-"):
        return "; ".join(a.codes(rid)[:3])
    if rid.startswith("vtimezone-"):
        details: list[str] = []
        for vt in a.resolver.vtimezones:
            for code in vt.problems:
                if code == rid:
                    details.append(vt.tzid or "(TZID 없음)")
            for sub in vt.subs:
                for code in sub.problems:
                    if code == rid:
                        details.append(f"{vt.tzid or '?'}/{sub.kind}")
        return ", ".join(details[:3])
    if rid.startswith("rrule-"):
        return "; ".join(a.codes(rid)[:3])
    if rid in ("datetime-format-invalid", "datetime-value-invalid", "duration-format-invalid", "duration-negative"):
        return "; ".join(a.codes(rid)[:3])
    return ""


def _off_txt(seconds: int) -> str:
    sign = "+" if seconds >= 0 else "-"
    s = abs(seconds)
    return f"{sign}{s // 3600:02d}{(s % 3600) // 60:02d}"


def evaluate(a: Audit) -> Audit:
    findings: list[Finding] = []
    for rule in rules_mod.RULES:
        try:
            hit = bool(rule.check(a))
        except Exception:
            hit = False
        if hit:
            findings.append(Finding(rule, evidence_for(a, rule)))
    score = 100
    for f in findings:
        score -= rules_mod.SCORE_PENALTY[f.severity]
    score = max(0, min(100, score))
    if any(f.severity == rules_mod.BLOCK for f in findings):
        verdict = "hold"
    elif any(f.severity == rules_mod.WARN for f in findings):
        verdict = "warn"
    else:
        verdict = "pass"
    a.findings = findings
    a.score = score
    a.verdict = verdict
    return a


def audit_bytes(raw: bytes, *, path: str | None = None) -> Audit:
    parsed = parse_bytes(raw)
    return build_audit(parsed, path=path, file_bytes=len(raw))


def audit_text(text: str, *, path: str | None = None) -> Audit:
    return audit_bytes(text.encode("utf-8"), path=path)


def audit_file(path: str | Path) -> Audit:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    if p.is_dir():
        raise ValueError(f"{path} 는 폴더입니다 — 파일을 주세요")
    raw = p.read_bytes()
    return audit_bytes(raw, path=str(p))
