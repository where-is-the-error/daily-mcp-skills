"""VEVENT / VALARM 에서 규칙 검사에 필요한 사실만 꺼낸다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone, tzinfo
from urllib.parse import urlsplit

from .model import Component, Property, unescape_text
from .parser import ParseResult
from .tz import ZoneResolver, resolve_wall
from .values import (CalTime, Duration, RRule, check_until_against_dtstart, parse_cal_time,
                     parse_duration, parse_rrule, rule_with_until_issues)

STANDARD_COMPONENTS = {"VCALENDAR", "VEVENT", "VTODO", "VJOURNAL", "VFREEBUSY", "VTIMEZONE",
                       "VALARM", "STANDARD", "DAYLIGHT"}
VALARM_ACTIONS = {"AUDIO", "DISPLAY", "EMAIL"}
METHODS = {"PUBLISH", "REQUEST", "REPLY", "ADD", "CANCEL", "REFRESH", "COUNTER", "DECLINECOUNTER"}


@dataclass
class AlarmInfo:
    index: int
    component: Component
    action: str | None = None
    trigger_raw: str | None = None
    trigger_duration: Duration | None = None
    trigger_absolute: CalTime | None = None
    trigger_related_end: bool = False
    repeat: int | None = None
    duration: Duration | None = None
    has_description: bool = False
    attendees: int = 0
    problems: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class EventInfo:
    index: int
    component: Component
    uid: str | None = None
    summary: str | None = None
    description: str | None = None
    status: str | None = None
    sequence: int | None = None
    sequence_invalid: bool = False
    dtstamp: CalTime | None = None
    dtstamp_issues: list[tuple[str, str]] = field(default_factory=list)
    has_dtstamp: bool = False
    dtstart: CalTime | None = None
    has_dtstart: bool = False
    dtstart_issues: list[tuple[str, str]] = field(default_factory=list)
    dtend: CalTime | None = None
    has_dtend: bool = False
    dtend_issues: list[tuple[str, str]] = field(default_factory=list)
    duration: Duration | None = None
    has_duration: bool = False
    duration_issues: list[tuple[str, str]] = field(default_factory=list)
    rrules: list[RRule] = field(default_factory=list)
    rrule_raws: list[str] = field(default_factory=list)
    rdate_props: list[Property] = field(default_factory=list)
    rdates: list[CalTime] = field(default_factory=list)
    rdate_issues: list[tuple[str, str]] = field(default_factory=list)
    exdate_props: list[Property] = field(default_factory=list)
    exdates: list[CalTime] = field(default_factory=list)
    exdate_issues: list[tuple[str, str]] = field(default_factory=list)
    recurrence_id: CalTime | None = None
    has_recurrence_id: bool = False
    recurrence_id_issues: list[tuple[str, str]] = field(default_factory=list)
    kind: str = "invalid"  # timed / floating / all_day / invalid
    tz: tzinfo | None = None
    tz_source: str | None = None  # vtimezone / iana / utc / None
    tzid: str | None = None
    wall_state: str | None = None  # ok / gap / ambiguous / none
    alarms: list[AlarmInfo] = field(default_factory=list)
    organizer: str | None = None
    organizer_not_mailto: bool = False
    attendees: list[Property] = field(default_factory=list)
    attach_values: list[str] = field(default_factory=list)
    url_values: list[str] = field(default_factory=list)
    geo_value: str | None = None
    other_props: list[str] = field(default_factory=list)

    @property
    def is_override(self) -> bool:
        return self.has_recurrence_id

    @property
    def is_recurring(self) -> bool:
        return bool(self.rrules or self.rdate_props)

    @property
    def rule(self) -> RRule | None:
        return self.rrules[0] if self.rrules else None


def _read_time(prop: Property | None) -> tuple[CalTime | None, list[tuple[str, str]]]:
    if prop is None:
        return None, []
    return parse_cal_time(prop.value, prop.param_one("TZID"))


def mailto_ok(value: str | None) -> bool:
    return bool(value) and value.strip().lower().startswith("mailto:")


def email_of(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip()
    if v.lower().startswith("mailto:"):
        v = v[7:]
    return v or None


def email_valid(address: str | None) -> bool:
    if not address:
        return False
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", address))


def _parse_alarms(comp: Component, has_end_or_duration: bool) -> list[AlarmInfo]:
    out: list[AlarmInfo] = []
    for index, child in enumerate(c for c in comp.children if c.name == "VALARM"):
        info = AlarmInfo(index=index, component=child)
        action = child.get("ACTION")
        if action is None:
            info.problems.append(("valarm-action-missing", "ACTION 없음"))
        else:
            info.action = action.value.strip().upper()
            if info.action not in VALARM_ACTIONS:
                info.problems.append(("valarm-action-invalid", info.action[:20]))
        trigger = child.get("TRIGGER")
        if trigger is None:
            info.problems.append(("valarm-trigger-missing", "TRIGGER 없음"))
        else:
            info.trigger_raw = trigger.value.strip()
            if (trigger.param_one("RELATED") or "").upper() == "END":
                info.trigger_related_end = True
                if not has_end_or_duration:
                    info.problems.append(("valarm-trigger-related-end-needs-duration",
                                          "RELATED=END 인데 일정에 DTEND/DURATION 없음"))
            value_type = (trigger.param_one("VALUE") or "DURATION").upper()
            if value_type == "DATE-TIME":
                ct, issues = parse_cal_time(trigger.value)
                if ct is None or ct.is_date:
                    info.problems.append(("valarm-trigger-format-invalid", trigger.value[:30]))
                else:
                    info.trigger_absolute = ct
                    if not ct.is_utc:
                        info.problems.append(("valarm-trigger-absolute-not-utc", trigger.value[:30]))
            else:
                dur, dur_issues = parse_duration(trigger.value)
                if dur is None:
                    info.problems.append(("valarm-trigger-format-invalid", trigger.value[:30]))
                else:
                    info.trigger_duration = dur
        rep = child.get("REPEAT")
        if rep is not None:
            try:
                info.repeat = int(rep.value.strip())
                if info.repeat < 0:
                    raise ValueError
            except ValueError:
                info.problems.append(("valarm-trigger-format-invalid", f"REPEAT {rep.value[:15]}"))
        dur_prop = child.get("DURATION")
        if dur_prop is not None:
            info.duration, _ = parse_duration(dur_prop.value)
        if info.repeat is not None and info.repeat > 0 and info.duration is None:
            info.problems.append(("valarm-repeat-without-duration", f"REPEAT {info.repeat} · DURATION 없음"))
        info.has_description = child.get("DESCRIPTION") is not None
        if info.action == "DISPLAY" and not info.has_description:
            info.problems.append(("valarm-display-needs-description", "ACTION:DISPLAY 인데 DESCRIPTION 없음"))
        info.attendees = len(child.all("ATTENDEE"))
        if info.action == "EMAIL" and info.attendees == 0:
            info.problems.append(("valarm-email-needs-attendee", "ACTION:EMAIL 인데 ATTENDEE 없음"))
        out.append(info)
    return out


def extract_events(parsed: ParseResult, resolver: ZoneResolver) -> tuple[list[EventInfo], dict]:
    events: list[EventInfo] = []
    cal = parsed.main
    comps: list[Component] = []
    for root in parsed.roots:
        comps.extend(root.walk("VEVENT"))
    for index, comp in enumerate(comps):
        ev = EventInfo(index=index, component=comp)
        ev.uid = comp.value("UID")
        summary = comp.value("SUMMARY")
        ev.summary = unescape_text(summary) if summary is not None else None
        desc = comp.value("DESCRIPTION")
        ev.description = unescape_text(desc) if desc is not None else None
        status = comp.value("STATUS")
        ev.status = status.strip().upper() if status is not None else None
        seq = comp.get("SEQUENCE")
        if seq is not None:
            try:
                ev.sequence = int(seq.value.strip())
            except ValueError:
                ev.sequence_invalid = True
        ds_prop = comp.get("DTSTAMP")
        if ds_prop is not None:
            ev.has_dtstamp = True
            ev.dtstamp, ev.dtstamp_issues = _read_time(ds_prop)
        dtstart_prop = comp.get("DTSTART")
        if dtstart_prop is not None:
            ev.has_dtstart = True
            ev.dtstart, ev.dtstart_issues = _read_time(dtstart_prop)
            if dtstart_prop.param("VALUE") and not ev.dtstart_issues:
                if (dtstart_prop.param_one("VALUE") or "").upper() == "DATE" and ev.dtstart and not ev.dtstart.is_date:
                    ev.dtstart_issues.append(("datetime-format-invalid", "VALUE=DATE 인데 DATE-TIME 값"))
        dtend_prop = comp.get("DTEND")
        if dtend_prop is not None:
            ev.has_dtend = True
            ev.dtend, ev.dtend_issues = _read_time(dtend_prop)
        dur_prop = comp.get("DURATION")
        if dur_prop is not None:
            ev.has_duration = True
            ev.duration, ev.duration_issues = parse_duration(dur_prop.value)
        for rr in comp.all("RRULE"):
            ev.rrule_raws.append(rr.value)
            rule = parse_rrule(rr.value)
            rule = rule_with_until_issues(rule, ev.dtstart)
            ev.rrules.append(rule)
        for prop in comp.all("RDATE"):
            ev.rdate_props.append(prop)
            value_type = (prop.param_one("VALUE") or "DATE-TIME").upper()
            for token in prop.value.split(","):
                token = token.strip()
                if value_type == "PERIOD" or "/" in token:
                    token = token.split("/", 1)[0]  # 기간의 시작만 회차 시작으로
                ct, issues = parse_cal_time(token, prop.param_one("TZID"))
                ev.rdate_issues.extend(issues)
                if ct is not None:
                    ev.rdates.append(ct)
        for prop in comp.all("EXDATE"):
            ev.exdate_props.append(prop)
            for token in prop.value.split(","):
                ct, issues = parse_cal_time(token.strip(), prop.param_one("TZID"))
                ev.exdate_issues.extend(issues)
                if ct is not None:
                    ev.exdates.append(ct)
        rid_prop = comp.get("RECURRENCE-ID")
        if rid_prop is not None:
            ev.has_recurrence_id = True
            ev.recurrence_id, ev.recurrence_id_issues = _read_time(rid_prop)

        _classify_time(ev, resolver)
        ev.alarms = _parse_alarms(comp, bool(ev.has_dtend or ev.has_duration))
        org = comp.get("ORGANIZER")
        if org is not None:
            ev.organizer = org.value.strip()
            ev.organizer_not_mailto = not mailto_ok(ev.organizer)
        ev.attendees = comp.all("ATTENDEE")
        ev.attach_values = [p.value.strip() for p in comp.all("ATTACH")]
        ev.url_values = [p.value.strip() for p in comp.all("URL")]
        geo = comp.get("GEO")
        ev.geo_value = geo.value.strip() if geo is not None else None
        events.append(ev)
    info = {"calendar": cal}
    return events, info


def _classify_time(ev: EventInfo, resolver: ZoneResolver) -> None:
    ct = ev.dtstart
    if ct is None:
        ev.kind = "invalid"
        return
    if ct.is_date:
        ev.kind = "all_day"
        return
    if ct.is_utc:
        ev.kind = "timed"
        ev.tz = timezone.utc
        ev.tz_source = "utc"
        ev.wall_state = "ok"
        return
    if ct.tzid:
        tz, source = resolver.resolve(ct.tzid)
        ev.tzid = ct.tzid
        ev.tz_source = source
        if tz is None:
            ev.kind = "invalid"
            return
        ev.kind = "timed"
        ev.tz = tz
        ev.wall_state = resolve_wall(ct.naive, tz).state
        return
    ev.kind = "floating"
    ev.tz_source = None
    ev.wall_state = "none"


def url_facts(value: str) -> dict:
    try:
        parts = urlsplit(value)
    except ValueError:
        return {"scheme": "", "host": "", "userinfo": False}
    return {"scheme": parts.scheme.lower(), "host": parts.hostname or "",
            "userinfo": bool(parts.username or parts.password)}
