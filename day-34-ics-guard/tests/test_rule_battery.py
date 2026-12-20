"""규칙 배터리 — 규칙마다 '걸리는 달력' 하나와 '괜찮은 달력' (clean) 을 맞댄다.

규칙 108종 전부가 적어도 한 번은 걸리는지 확인한다. 새 규칙을 넣으면 여기에도 케이스를 넣는다.
"""

from __future__ import annotations

import pytest

from conftest import CLEAN_EVENT, build, calendar, event_with, ics
from ics_guard import rules as rules_mod
from ics_guard.audit import audit_bytes

NY_VTIMEZONE = [
    "BEGIN:VTIMEZONE", "TZID:America/New_York",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "DTSTART:19700308T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "DTSTART:19701101T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
    "END:VTIMEZONE",
]

PARIS_VTIMEZONE = [
    "BEGIN:VTIMEZONE", "TZID:Europe/Paris",
    "BEGIN:STANDARD", "DTSTART:19701025T030000", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "END:STANDARD",
    "END:VTIMEZONE",
]


def alarm(*lines: str) -> list[str]:
    return ["BEGIN:VALARM", *lines, "END:VALARM"]


def with_extra_event_lines(extra: list[str]) -> list[str]:
    lines = list(CLEAN_EVENT)
    return lines[:-1] + extra + [lines[-1]]


def ev_change(**changes) -> list[str]:
    return event_with(**changes)


def raw(lines: list[str], **kw) -> bytes:
    return build(lines, **kw)


CASES: dict[str, bytes] = {}


def case(rule_id: str):
    def deco(fn):
        CASES[rule_id] = fn()
        return fn
    return deco


# ------------------------------------------------------------------ container
CASES["no-vcalendar"] = raw(["BEGIN:VEVENT", "UID:x", "END:VEVENT"])
CASES["multiple-vcalendar"] = raw(calendar() + calendar())
CASES["missing-prodid"] = raw(calendar(omit_prodid=True))
CASES["missing-version"] = raw(calendar(omit_version=True))
CASES["version-not-2.0"] = raw(calendar(header=["VERSION:1.0", "PRODID:-//x//KO"]))
CASES["method-unknown"] = raw(calendar(method="BROADCAST"))
CASES["nested-vcalendar"] = raw(calendar(extra=["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "END:VCALENDAR"]))
CASES["x-wr-timezone-invalid"] = raw(calendar(header=["VERSION:2.0", "PRODID:-//x//KO", "X-WR-TIMEZONE:Mars/Olympus"]))
CASES["empty-calendar"] = raw(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//x//KO", "END:VCALENDAR"])

# ------------------------------------------------------------------ fold
CASES["bare-lf"] = raw(calendar(), crlf=False)
CASES["bare-cr"] = b"\r".join(line.encode() for line in calendar()) + b"\r"
CASES["bom-present"] = raw(calendar(), bom=True)
CASES["invalid-utf8"] = build(calendar()).replace("주간 회의".encode(), b"\xff\xfe")
CASES["line-over-75-octets"] = raw(calendar(ev_change(summary="SUMMARY:" + "가" * 40)))
CASES["fold-continuation-orphan"] = raw([" " + calendar()[0]] + calendar()[1:])
CASES["control-char"] = raw(calendar(ev_change(summary="SUMMARY:제목\x01제어")))
CASES["blank-line"] = raw(calendar()[:4] + [""] + calendar()[4:])
CASES["name-lowercase"] = raw([line.replace("SUMMARY:", "summary:") if line.startswith("SUMMARY:") else line
                               for line in calendar()])
CASES["content-line-malformed"] = raw(calendar(extra=["이건 콜론이 없는 줄"]))
CASES["param-malformed"] = raw(calendar(ev_change(dtstart="DTSTART;TZID:20261214T060000Z")))

# ------------------------------------------------------------------ component
CASES["missing-uid"] = raw(calendar(ev_change(uid=None)))
CASES["duplicate-uid"] = raw(calendar(CLEAN_EVENT + CLEAN_EVENT))
CASES["missing-dtstamp"] = raw(calendar(ev_change(dtstamp=None)))
CASES["dtstamp-not-utc"] = raw(calendar(ev_change(dtstamp="DTSTAMP:20261201T000000")))
CASES["missing-dtstart"] = raw(calendar(ev_change(dtstart=None, dtend=None)))
CASES["missing-summary"] = raw(calendar(ev_change(summary=None)))
CASES["orphan-valarm"] = raw(calendar(extra=alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER:-PT5M")))
CASES["unknown-component"] = raw(calendar(extra=["BEGIN:VFOO", "X-A:1", "END:VFOO"]))
CASES["component-unclosed"] = raw(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", *CLEAN_EVENT])
CASES["component-mismatch"] = raw(calendar(with_extra_event_lines(["BEGIN:VALARM", "ACTION:DISPLAY"])))
CASES["stray-end"] = raw(calendar(extra=["END:VEVENT"]))
CASES["property-outside-component"] = raw(calendar() + ["SUMMARY:밖의 줄"])

# ------------------------------------------------------------------ time
CASES["dtend-and-duration"] = raw(calendar(ev_change(duration="DURATION:PT1H")))
CASES["dtend-before-dtstart"] = raw(calendar(ev_change(dtend="DTEND:20261214T050000Z")))
CASES["dtend-equals-dtstart"] = raw(calendar(ev_change(dtend="DTEND:20261214T060000Z")))
CASES["missing-dtend-duration"] = raw(calendar(ev_change(dtend=None)))
CASES["date-type-mismatch"] = raw(calendar(ev_change(dtstart="DTSTART;VALUE=DATE:20261214")))
CASES["datetime-format-invalid"] = raw(calendar(ev_change(dtstart="DTSTART:20260230T060000Z")))
CASES["duration-format-invalid"] = raw(calendar(ev_change(dtend=None, duration="DURATION:P1H")))
CASES["duration-negative"] = raw(calendar(ev_change(dtend=None, duration="DURATION:-PT1H")))
CASES["all-day-multiday"] = raw(calendar(ev_change(
    dtstart="DTSTART;VALUE=DATE:20261214", dtend="DTEND;VALUE=DATE:20261217")))
CASES["dtend-tz-different"] = raw(calendar(ev_change(
    dtstart="DTSTART;TZID=Asia/Seoul:20261214T150000", dtend="DTEND:20261214T070000Z")))

# ------------------------------------------------------------------ timezone
CASES["tzid-with-z"] = raw(calendar(ev_change(dtstart="DTSTART;TZID=Asia/Seoul:20261214T060000Z")))
CASES["tzid-unknown"] = raw(calendar(ev_change(dtstart="DTSTART;TZID=Mars/Olympus:20261214T060000")))
CASES["tzid-without-vtimezone"] = raw(calendar(ev_change(dtstart="DTSTART;TZID=Asia/Seoul:20261214T150000")))
CASES["floating-time"] = raw(calendar(ev_change(dtstart="DTSTART:20261214T060000", dtend="DTEND:20261214T070000")))
CASES["floating-recurring"] = raw(calendar(ev_change(
    dtstart="DTSTART:20261214T060000", dtend="DTEND:20261214T070000",
    summary=["RRULE:FREQ=DAILY;COUNT=2", "SUMMARY:주간 회의"])))
CASES["tzid-on-date"] = raw(calendar(ev_change(dtstart="DTSTART;TZID=Asia/Seoul;VALUE=DATE:20261214")))
CASES["vtimezone-missing-tzid"] = raw(calendar(extra=[
    "BEGIN:VTIMEZONE", "BEGIN:STANDARD", "DTSTART:19701025T030000", "TZOFFSETFROM:+0200",
    "TZOFFSETTO:+0100", "END:STANDARD", "END:VTIMEZONE"]))
CASES["vtimezone-no-subcomponent"] = raw(calendar(extra=["BEGIN:VTIMEZONE", "TZID:Europe/Paris", "END:VTIMEZONE"]))
CASES["vtimezone-missing-offset"] = raw(calendar(extra=[
    "BEGIN:VTIMEZONE", "TZID:Europe/Paris", "BEGIN:STANDARD", "DTSTART:19701025T030000",
    "TZOFFSETTO:+0100", "END:STANDARD", "END:VTIMEZONE"]))
CASES["vtimezone-offset-invalid"] = raw(calendar(extra=[
    "BEGIN:VTIMEZONE", "TZID:Europe/Paris", "BEGIN:STANDARD", "DTSTART:19701025T030000",
    "TZOFFSETFROM:+9999", "TZOFFSETTO:+0100", "END:STANDARD", "END:VTIMEZONE"]))
CASES["vtimezone-dtstart-missing"] = raw(calendar(extra=[
    "BEGIN:VTIMEZONE", "TZID:Europe/Paris", "BEGIN:STANDARD", "TZOFFSETFROM:+0200",
    "TZOFFSETTO:+0100", "END:STANDARD", "END:VTIMEZONE"]))
CASES["vtimezone-unused"] = raw(calendar(extra=PARIS_VTIMEZONE))
CASES["dst-gap-time"] = raw(calendar(ev_change(
    dtstart="DTSTART;TZID=America/New_York:20260308T023000", dtend="DTEND;TZID=America/New_York:20260308T033000"),
    extra=NY_VTIMEZONE))
CASES["dst-ambiguous-time"] = raw(calendar(ev_change(
    dtstart="DTSTART;TZID=America/New_York:20261101T013000", dtend="DTEND;TZID=America/New_York:20261101T023000"),
    extra=NY_VTIMEZONE))
CASES["dst-shift-in-series"] = raw(calendar(ev_change(
    dtstart="DTSTART;TZID=America/New_York:20260302T090000",
    dtend="DTEND;TZID=America/New_York:20260302T093000",
    summary=["RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4", "SUMMARY:서머타임"]), extra=NY_VTIMEZONE))

# ------------------------------------------------------------------ recurrence
CASES["rrule-syntax-invalid"] = raw(calendar(ev_change(summary=["RRULE:FREQ=WEEKLY;BYDAY", "SUMMARY:x"])))
CASES["rrule-freq-missing"] = raw(calendar(ev_change(summary=["RRULE:BYDAY=MO", "SUMMARY:x"])))
CASES["rrule-freq-invalid"] = raw(calendar(ev_change(summary=["RRULE:FREQ=FORTNIGHTLY", "SUMMARY:x"])))
CASES["rrule-count-and-until"] = raw(calendar(ev_change(
    summary=["RRULE:FREQ=DAILY;COUNT=2;UNTIL=20261220T000000Z", "SUMMARY:x"])))
CASES["rrule-until-not-utc"] = raw(calendar(ev_change(
    summary=["RRULE:FREQ=DAILY;UNTIL=20261220T060000", "SUMMARY:x"])))
CASES["rrule-until-type-mismatch"] = raw(calendar(ev_change(
    dtstart="DTSTART;VALUE=DATE:20261214", dtend="DTEND;VALUE=DATE:20261215",
    summary=["RRULE:FREQ=DAILY;UNTIL=20261220T060000Z", "SUMMARY:x"])))
CASES["rrule-interval-invalid"] = raw(calendar(ev_change(summary=["RRULE:FREQ=DAILY;INTERVAL=0", "SUMMARY:x"])))
CASES["rrule-part-value-invalid"] = raw(calendar(ev_change(summary=["RRULE:FREQ=YEARLY;BYMONTH=13", "SUMMARY:x"])))
CASES["rrule-byday-number-invalid"] = raw(calendar(ev_change(
    dtstart="DTSTART:20261207T060000Z", dtend="DTEND:20261207T070000Z",
    summary=["RRULE:FREQ=WEEKLY;BYDAY=2MO", "SUMMARY:x"])))
CASES["rrule-bymonthday-with-weekly"] = raw(calendar(ev_change(
    summary=["RRULE:FREQ=WEEKLY;BYMONTHDAY=14", "SUMMARY:x"])))
CASES["rrule-byyearday-placement"] = raw(calendar(ev_change(summary=["RRULE:FREQ=MONTHLY;BYYEARDAY=100", "SUMMARY:x"])))
CASES["rrule-byweekno-placement"] = raw(calendar(ev_change(summary=["RRULE:FREQ=MONTHLY;BYWEEKNO=1", "SUMMARY:x"])))
CASES["rrule-bysetpos-without-by"] = raw(calendar(ev_change(summary=["RRULE:FREQ=DAILY;BYSETPOS=1", "SUMMARY:x"])))
CASES["rrule-unknown-part"] = raw(calendar(ev_change(summary=["RRULE:FREQ=DAILY;COUNT=2;FOO=1", "SUMMARY:x"])))
CASES["rrule-duplicate-part"] = raw(calendar(ev_change(summary=["RRULE:FREQ=DAILY;COUNT=2;COUNT=3", "SUMMARY:x"])))
CASES["rrule-empty-result"] = raw(calendar(ev_change(summary=["RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30", "SUMMARY:x"])))
CASES["rrule-unsynced-dtstart"] = raw(calendar(ev_change(
    dtstart="DTSTART:20261215T060000Z", dtend="DTEND:20261215T070000Z",
    summary=["RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4", "SUMMARY:x"])))
CASES["rrule-duplicate"] = raw(calendar(ev_change(
    summary=["RRULE:FREQ=DAILY;COUNT=2", "RRULE:FREQ=WEEKLY;COUNT=2", "SUMMARY:x"])))
CASES["rrule-unbounded-fast"] = raw(calendar(ev_change(summary=["RRULE:FREQ=HOURLY", "SUMMARY:x"])))
CASES["rrule-count-large"] = raw(calendar(ev_change(summary=["RRULE:FREQ=DAILY;COUNT=5000", "SUMMARY:x"])))
CASES["rrule-no-end"] = raw(calendar(ev_change(summary=["RRULE:FREQ=DAILY", "SUMMARY:x"])))
CASES["exdate-without-rrule"] = raw(calendar(ev_change(summary=["EXDATE:20261221T060000Z", "SUMMARY:x"])))
CASES["exdate-invalid"] = raw(calendar(ev_change(
    summary=["RRULE:FREQ=DAILY;COUNT=3", "EXDATE:20269999T000000Z", "SUMMARY:x"])))
CASES["exdate-type-mismatch"] = raw(calendar(ev_change(
    summary=["RRULE:FREQ=DAILY;COUNT=3", "EXDATE;VALUE=DATE:20261215", "SUMMARY:x"])))
CASES["recurrence-id-on-recurring"] = raw(calendar(ev_change(
    summary=["RECURRENCE-ID:20261214T060000Z", "RRULE:FREQ=DAILY;COUNT=2", "SUMMARY:x"])))
CASES["recurrence-id-orphan"] = raw(calendar(ev_change(
    uid="UID:override@example.com", summary=["RECURRENCE-ID:20261214T060000Z", "SUMMARY:x"])))
CASES["recurrence-id-cancelled"] = raw(calendar(ev_change(summary=["STATUS:CANCELLED", "SUMMARY:x"])))

# ------------------------------------------------------------------ alarm
CASES["valarm-action-missing"] = raw(calendar(with_extra_event_lines(alarm("TRIGGER:-PT5M"))))
CASES["valarm-action-invalid"] = raw(calendar(with_extra_event_lines(alarm("ACTION:FOO", "TRIGGER:-PT5M"))))
CASES["valarm-display-needs-description"] = raw(calendar(with_extra_event_lines(alarm("ACTION:DISPLAY", "TRIGGER:-PT5M"))))
CASES["valarm-trigger-missing"] = raw(calendar(with_extra_event_lines(alarm("ACTION:DISPLAY", "DESCRIPTION:x"))))
CASES["valarm-trigger-format-invalid"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER:언젠가"))))
CASES["valarm-trigger-absolute-not-utc"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER;VALUE=DATE-TIME:20261214T050000"))))
CASES["valarm-trigger-related-end-needs-duration"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER;RELATED=END:-PT5M")), )) if False else raw(
    calendar(ev_change(dtend=None, summary=[
        "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER;RELATED=END:-PT5M", "END:VALARM",
        "SUMMARY:주간 회의"])))
CASES["valarm-repeat-without-duration"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER:-PT5M", "REPEAT:2"))))
CASES["valarm-email-needs-attendee"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:EMAIL", "DESCRIPTION:x", "TRIGGER:-PT5M", "SUMMARY:알림"))))
CASES["valarm-many"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER:-PT5M") * 4)))
CASES["valarm-trigger-zero"] = raw(calendar(with_extra_event_lines(
    alarm("ACTION:DISPLAY", "DESCRIPTION:x", "TRIGGER:PT0S"))))

# ------------------------------------------------------------------ attendee
CASES["organizer-not-mailto"] = raw(calendar(with_extra_event_lines(["ORGANIZER;CN=김병권:김병권"])))
CASES["attendee-not-mailto"] = raw(calendar(with_extra_event_lines(["ATTENDEE;CN=박서연:park@example.com"])))
CASES["attendee-email-invalid"] = raw(calendar(with_extra_event_lines(["ATTENDEE;CN=박서연:mailto:not-an-email"])))
CASES["attendee-without-cn"] = raw(calendar(with_extra_event_lines(["ATTENDEE:mailto:park@example.com"])))
CASES["duplicate-attendee"] = raw(calendar(with_extra_event_lines([
    "ATTENDEE;CN=박서연:mailto:park@example.com", "ATTENDEE;CN=박서연:mailto:park@example.com"])))
CASES["method-request-without-organizer"] = raw(calendar(
    with_extra_event_lines(["ATTENDEE;CN=박서연:mailto:park@example.com"]), method="REQUEST"))
CASES["method-request-without-attendee"] = raw(calendar(
    with_extra_event_lines(["ORGANIZER;CN=김병권:mailto:kim@example.com"]), method="REQUEST"))
CASES["many-attendees"] = raw(calendar(with_extra_event_lines(
    [f"ATTENDEE;CN=사람{i}:mailto:person{i}@example.com" for i in range(21)])))
CASES["cancel-without-sequence"] = raw(calendar(
    ev_change(summary=["STATUS:CANCELLED", "SUMMARY:x"]), method="CANCEL"))

# ------------------------------------------------------------------ content
CASES["attach-url"] = raw(calendar(with_extra_event_lines(["ATTACH:https://example.com/agenda.pdf"])))
CASES["url-http"] = raw(calendar(with_extra_event_lines(["URL:http://example.com/meeting"])))
CASES["url-with-userinfo"] = raw(calendar(with_extra_event_lines(["URL:https://user:secret@example.com/x"])))
CASES["geo-format-invalid"] = raw(calendar(with_extra_event_lines(["GEO:37.5665,126.9780"])))
CASES["description-long"] = raw(calendar(with_extra_event_lines(["DESCRIPTION:" + "가" * 1001])), fold=True)
CASES["summary-long"] = raw(calendar(ev_change(summary="SUMMARY:" + "가" * 201)), fold=True)


def test_every_rule_has_a_case():
    assert set(CASES) == {r.id for r in rules_mod.RULES}


@pytest.mark.parametrize("rule_id", list(CASES))
def test_rule_fires(rule_id):
    audit = audit_bytes(CASES[rule_id])
    assert rule_id in [f.id for f in audit.findings], (
        f"{rule_id} 가 걸리지 않음 — 걸린 것: {[f.id for f in audit.findings]}")


def test_clean_calendar_has_no_findings():
    audit = audit_bytes(ics())
    assert audit.findings == []
    assert audit.score == 100 and audit.verdict == "pass"


@pytest.mark.parametrize("rule_id", list(CASES))
def test_rule_metadata_complete(rule_id):
    r = rules_mod.BY_ID[rule_id]
    assert r.group in rules_mod.GROUPS
    assert r.severity in ("block", "warn", "info")
    assert r.title and r.fine_when and r.advice
