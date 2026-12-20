"""시간대 — VTIMEZONE 전환표 vs IANA, 벽시계의 구멍/겹침."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from conftest import build, calendar
from ics_guard.parser import parse_bytes
from ics_guard.tz import (VtzInfo, ZoneResolver, build_vtz, fmt_offset, parse_offset, parse_vtimezone,
                          resolve_wall)

NY = [
    "BEGIN:VTIMEZONE", "TZID:America/New_York",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "DTSTART:19700308T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "DTSTART:19701101T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
    "END:VTIMEZONE",
]

BERLIN = [
    "BEGIN:VTIMEZONE", "TZID:W. Europe Standard Time",
    "BEGIN:STANDARD", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "DTSTART:19701025T030000",
    "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "DTSTART:19700329T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
    "END:VTIMEZONE",
]


def resolver_with(vtz_lines: list[str]) -> ZoneResolver:
    p = parse_bytes(build(calendar(extra=vtz_lines)))
    vts = [parse_vtimezone(c) for c in p.all_components() if c.name == "VTIMEZONE"]
    return ZoneResolver(vts)


def test_parse_offset_and_fmt():
    assert parse_offset("+0900") == 32400
    assert parse_offset("-0530") == -(5 * 3600 + 30 * 60)
    assert parse_offset("+2400") is None and parse_offset("+0960") is None and parse_offset("0900") is None
    assert fmt_offset(-18000) == "-0500" and fmt_offset(32400) == "+0900" and fmt_offset(None) == "?"


def test_parse_vtimezone_ny():
    p = parse_bytes(build(calendar(extra=NY)))
    comp = [c for c in p.all_components() if c.name == "VTIMEZONE"][0]
    vt = parse_vtimezone(comp)
    assert vt.tzid == "America/New_York" and vt.usable
    assert [s.kind for s in vt.subs] == ["DAYLIGHT", "STANDARD"]
    assert vt.subs[0].offset_from == -18000 and vt.subs[0].offset_to == -14400
    info = build_vtz(vt)
    assert isinstance(info, VtzInfo) and info.transition_count > 200


def test_vtimezone_problems():
    lines = ["BEGIN:VTIMEZONE", "TZID:Europe/Paris", "BEGIN:STANDARD", "DTSTART:19701025T030000",
             "TZOFFSETFROM:+9999", "END:STANDARD", "END:VTIMEZONE"]
    p = parse_bytes(build(calendar(extra=lines)))
    vt = parse_vtimezone([c for c in p.all_components() if c.name == "VTIMEZONE"][0])
    codes = [c for s in vt.subs for c in s.problems]
    assert "vtimezone-offset-invalid" in codes and "vtimezone-missing-offset" in codes


def test_vtz_matches_zoneinfo_berlin_across_year():
    res = resolver_with(BERLIN)
    tz, src = res.resolve("W. Europe Standard Time")
    assert src == "vtimezone"
    zone = ZoneInfo("Europe/Berlin")
    for day in range(0, 366, 3):
        for hour in (1, 2, 3, 9, 15, 23):
            naive = datetime(2026, 1, 1, hour) + timedelta(days=day)
            a = naive.replace(tzinfo=tz).utcoffset()
            b = naive.replace(tzinfo=zone).utcoffset()
            assert a == b, f"{naive}: {a} vs {b}"


def test_vtz_matches_zoneinfo_new_york_across_year():
    res = resolver_with(NY)
    tz, _ = res.resolve("America/New_York")
    zone = ZoneInfo("America/New_York")
    for day in range(0, 366, 2):
        naive = datetime(2026, 1, 1, 12) + timedelta(days=day)
        assert naive.replace(tzinfo=tz).utcoffset() == naive.replace(tzinfo=zone).utcoffset()


def test_resolve_wall_gap_spring_forward():
    zone = ZoneInfo("America/New_York")
    res = resolve_wall(datetime(2026, 3, 8, 2, 30), zone)
    assert res.state == "gap"
    res_ok = resolve_wall(datetime(2026, 3, 8, 3, 30), zone)
    assert res_ok.state == "ok" and res_ok.utc.strftime("%H:%M") == "07:30"
    assert res_ok.offset == -14400 and res_ok.utc_iso.endswith("Z")


def test_resolve_wall_ambiguous_fall_back():
    zone = ZoneInfo("America/New_York")
    res = resolve_wall(datetime(2026, 11, 1, 1, 30), zone)
    assert res.state == "ambiguous"
    assert res.offset == -14400  # fold=0 — 먼저 오는 EDT
    assert res.local_iso == "2026-11-01T01:30:00-0400"


def test_resolve_wall_custom_vtz_gap_and_ambiguous():
    res = resolver_with(NY)
    tz, _ = res.resolve("America/New_York")
    assert resolve_wall(datetime(2026, 3, 8, 2, 30), tz).state == "gap"
    assert resolve_wall(datetime(2026, 11, 1, 1, 30), tz).state == "ambiguous"
    ok = resolve_wall(datetime(2026, 3, 9, 9, 0), tz)
    assert ok.state == "ok" and ok.utc_iso == "2026-03-09T13:00:00Z"


def test_resolver_prefers_vtimezone_then_iana():
    res = resolver_with(NY)
    tz, src = res.resolve("America/New_York")
    assert src == "vtimezone"
    tz2, src2 = res.resolve("Asia/Seoul")
    assert src2 == "iana" and isinstance(tz2, ZoneInfo)
    tz3, src3 = res.resolve("Mars/Olympus")
    assert tz3 is None and src3 == "unknown"


def test_resolver_global_tzid_with_slash():
    res = ZoneResolver([])
    tz, src = res.resolve("/freeassociation.sourceforge.net/Tzfile/Europe/Berlin")
    assert src == "iana" and tz is not None
    tz2, src2 = res.resolve("/mozilla.org/20070129_1/America/New_York")
    assert src2 == "iana"
    assert res.iana_name("/freeassociation.sourceforge.net/Tzfile/Europe/Berlin") == "Europe/Berlin"


def test_vtz_fallback_before_first_transition():
    # 파일이 2018-10 부터의 전환만 정의 — 그 전 1월은 IANA 역사(+0100)를 쓴다
    partial = ["BEGIN:VTIMEZONE", "TZID:Europe/Berlin",
               "BEGIN:STANDARD", "DTSTART:20181028T030000", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100",
               "RDATE:20191027T030000", "END:STANDARD",
               "BEGIN:DAYLIGHT", "DTSTART:20190331T020000", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200",
               "RDATE:20200329T020000", "END:DAYLIGHT", "END:VTIMEZONE"]
    res = resolver_with(partial)
    tz, src = res.resolve("Europe/Berlin")
    assert src == "vtimezone"
    jan = resolve_wall(datetime(2018, 1, 6, 14, 0), tz)
    assert jan.offset == 3600 and jan.utc_iso == "2018-01-06T13:00:00Z"
    summer = resolve_wall(datetime(2019, 7, 1, 14, 0), tz)
    assert summer.offset == 7200


def test_vtz_fromutc_roundtrip():
    res = resolver_with(NY)
    tz, _ = res.resolve("America/New_York")
    utc = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    local = utc.astimezone(tz)
    assert local.strftime("%H:%M") == "08:00" and local.utcoffset().total_seconds() == -4 * 3600


def test_resolve_wall_no_tz_floating():
    res = resolve_wall(datetime(2026, 12, 14, 9, 0), None)
    assert res.utc is None and res.state == "none" and res.local_iso == "2026-12-14T09:00:00"


@pytest.mark.parametrize("zone_name", ["Asia/Seoul", "Europe/London", "Australia/Sydney", "America/Sao_Paulo"])
def test_zoneinfo_offsets_consistent_with_resolve_wall(zone_name):
    zone = ZoneInfo(zone_name)
    res = resolve_wall(datetime(2026, 6, 15, 12, 0), zone)
    aware = datetime(2026, 6, 15, 12, 0, tzinfo=zone)
    assert res.offset == int(aware.utcoffset().total_seconds())
    assert res.utc == aware.astimezone(timezone.utc).replace(tzinfo=None)
