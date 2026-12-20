"""RFC 5545 content line 파서 — 줄 접기·줄바꿈·인용 파라미터·컴포넌트 트리."""

from __future__ import annotations

from conftest import build, calendar, ics
from ics_guard.parser import parse_bytes


def test_basic_tree():
    p = parse_bytes(ics())
    assert len(p.vcalendars) == 1
    cal = p.main
    assert cal.name == "VCALENDAR"
    ev = cal.children[0]
    assert ev.name == "VEVENT"
    assert ev.parent is cal
    assert ev.value("SUMMARY") == "주간 회의"
    assert ev.get("UID").value == "evt-1@example.com"


def test_all_components_walk():
    p = parse_bytes(ics())
    names = [c.name for c in p.all_components()]
    assert names == ["VCALENDAR", "VEVENT"]


def test_folded_line_unfolds_with_space():
    lines = calendar()
    lines.insert(5, "DESCRIPTION:첫 줄")
    lines.insert(6, " 계속")
    p = parse_bytes(build(lines))
    ev = p.main.children[0]
    assert ev.value("DESCRIPTION") == "첫 줄계속"
    assert p.stats.folded == 1


def test_folded_line_with_tab():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1", "DTSTART:20261214T060000Z",
             "DESCRIPTION:abc", "\tdef", "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    assert p.main.children[0].value("DESCRIPTION") == "abcdef"
    assert p.stats.tab_continuations == 1


def test_crlf_counted():
    p = parse_bytes(ics())
    st = p.stats
    assert st.crlf == st.total_physical
    assert not st.lf_only and not st.cr_only


def test_lf_only_lines_flagged():
    p = parse_bytes(build(calendar(), crlf=False))
    assert len(p.stats.lf_only) == 12
    assert p.stats.crlf == 0


def test_cr_only_lines_flagged():
    data = b"\r".join(line.encode() for line in calendar()) + b"\r"
    p = parse_bytes(data)
    assert len(p.stats.cr_only) == 12
    assert p.stats.crlf == 0


def test_bom_flagged_and_stripped():
    p = parse_bytes(ics(bom=True))
    assert p.stats.bom is True
    assert p.main.value("VERSION") == "2.0"


def test_invalid_utf8_flagged_not_crash():
    data = build(calendar()).replace("주간 회의".encode(), b"\xff\xfe")
    p = parse_bytes(data)
    assert p.stats.invalid_utf8
    assert p.has_issue("invalid-utf8") is False  # 통계로만
    assert p.main is not None


def test_over75_counts_octets_not_chars():
    line = "SUMMARY:" + "가" * 25  # 8 + 75 = 83옥텟
    lines = [l if not l.startswith("SUMMARY:") else line for l in calendar()]
    p = parse_bytes(build(lines))
    assert p.stats.over75 == [(10, 83)]
    assert p.main.children[0].value("SUMMARY") == "가" * 25


def test_75_octets_is_ok():
    line = "SUMMARY:" + "가" * 22 + "ab"  # 8+66+2 = 76? → 맞추기: 8+66=74
    line = "SUMMARY:" + "가" * 22  # 8+66 = 74
    lines = [l if not l.startswith("SUMMARY:") else line for l in calendar()]
    p = parse_bytes(build(lines))
    assert p.stats.over75 == []
    assert p.stats.max_octets == 74


def test_orphan_continuation():
    lines = calendar()
    p = parse_bytes(build([" " + lines[0]] + lines[1:]))
    assert p.has_issue("fold-continuation-orphan")
    assert p.stats.orphan_continuations == [1]


def test_control_char_issue():
    lines = [l if not l.startswith("SUMMARY:") else "SUMMARY:a\x01b" for l in calendar()]
    p = parse_bytes(build(lines))
    assert p.has_issue("control-char")
    assert p.stats.control_chars


def test_blank_line_issue():
    lines = calendar()
    lines.insert(3, "")
    p = parse_bytes(build(lines))
    assert p.has_issue("blank-line")
    assert p.stats.blank_lines == [4]


def test_lowercase_name_is_uppercased_and_flagged():
    lines = [l.replace("SUMMARY:", "summary:") if l.startswith("SUMMARY:") else l for l in calendar()]
    p = parse_bytes(build(lines))
    assert p.has_issue("name-lowercase")
    assert p.main.children[0].get("SUMMARY") is not None


def test_quoted_params_with_colon_and_semicolon():
    lines = calendar(extra=['ATTENDEE;CN="Doe, John; Jr";ROLE=REQ-PARTICIPANT:mailto:j@example.com'])
    lines = [l for l in lines if not l.startswith("END:VCALENDAR")] + ["END:VCALENDAR"]
    ev_lines = calendar()[4:10]
    ev_lines = [l if not l.startswith("END:VEVENT") else l for l in ev_lines]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             "DTSTAMP:20261201T000000Z", "DTSTART:20261214T060000Z", "DTEND:20261214T070000Z",
             'ATTENDEE;CN="Doe, John; Jr";ROLE=REQ-PARTICIPANT:mailto:j@example.com',
             "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    att = p.main.children[0].get("ATTENDEE")
    assert att.value == "mailto:j@example.com"
    assert att.param_one("CN") == "Doe, John; Jr"
    assert att.param_one("ROLE") == "REQ-PARTICIPANT"
    assert p.issues == []


def test_param_multi_value_split_on_comma():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             "DTSTART;TZID=Asia/Seoul:20261214T060000Z", "X-TAGS:1",
             "ATTENDEE;MEMBER=a@x.com,b@x.com:mailto:c@x.com", "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    att = p.main.children[0].get("ATTENDEE")
    assert att.param("MEMBER") == ["a@x.com", "b@x.com"]


def test_unclosed_quote_flagged():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             'ATTENDEE;CN="broken:mailto:a@b.com', "DTSTART:20261214T060000Z", "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    assert p.has_issue("param-quote-unclosed") or p.has_issue("content-line-malformed")


def test_missing_colon_line_skipped_with_issue():
    p = parse_bytes(build(calendar(extra=["NO COLON HERE"])))
    assert p.has_issue("content-line-malformed")
    assert len(p.main.children) == 1


def test_param_without_equals():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             "DTSTART;TZID:20261214T060000Z", "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    assert p.has_issue("param-malformed")
    assert p.main.children[0].get("DTSTART") is not None


def test_nested_components_and_parent():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             "DTSTART:20261214T060000Z", "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT5M", "END:VALARM",
             "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    ev = p.main.children[0]
    assert len(ev.children) == 1 and ev.children[0].name == "VALARM"
    assert ev.children[0].parent is ev


def test_component_mismatch_recovery():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             "BEGIN:VALARM", "ACTION:DISPLAY", "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    assert p.has_issue("component-mismatch")
    assert p.has_issue("component-unclosed")


def test_component_unclosed_at_eof():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1"]
    p = parse_bytes(build(lines))
    codes = [i.code for i in p.issues]
    assert codes.count("component-unclosed") == 2  # VEVENT 와 VCALENDAR


def test_stray_end():
    p = parse_bytes(build(calendar(extra=["END:VEVENT"])))
    assert p.has_issue("stray-end")


def test_property_outside_component():
    p = parse_bytes(build(calendar() + ["SUMMARY:밖"]))
    assert p.has_issue("property-outside-component")


def test_nested_vcalendar_flag():
    p = parse_bytes(build(calendar(extra=["BEGIN:VCALENDAR", "END:VCALENDAR"])))
    assert p.has_issue("nested-vcalendar")
    assert len(p.all_components()) >= 2


def test_no_vcalendar_root():
    p = parse_bytes(build(["BEGIN:VEVENT", "UID:1", "END:VEVENT"]))
    assert p.vcalendars == []
    assert p.main is not None and p.main.name == "VEVENT"


def test_colon_inside_value_kept():
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:x", "BEGIN:VEVENT", "UID:1",
             "DTSTART:20261214T060000Z", "URL:https://example.com:8443/a?b=c:d", "END:VEVENT", "END:VCALENDAR"]
    p = parse_bytes(build(lines))
    assert p.main.children[0].value("URL") == "https://example.com:8443/a?b=c:d"


def test_line_numbers_recorded():
    p = parse_bytes(ics())
    ev = p.main.children[0]
    assert ev.line == 5
    assert ev.get("UID").line == 6


def test_issue_line_numbers_for_errors():
    p = parse_bytes(build(calendar(extra=["NO COLON"])))
    issue = [i for i in p.issues if i.code == "content-line-malformed"][0]
    assert issue.line == 12


def test_trailing_space_stat():
    lines = [l if not l.startswith("SUMMARY:") else "SUMMARY:주간 회의 " for l in calendar()]
    p = parse_bytes(build(lines))
    assert 10 in p.stats.trailing_space_lines


def test_text_escape_roundtrip():
    from ics_guard.model import escape_text, unescape_text
    assert unescape_text("a\\n b\\, c\\; d\\\\ e") == "a\n b, c; d\\ e"
    assert escape_text("a\nb,c;d\\e").startswith("a\\nb\\,c\\;d\\\\e")


def test_empty_input_no_crash():
    p = parse_bytes(b"")
    assert p.roots == []
    assert p.vcalendars == []
