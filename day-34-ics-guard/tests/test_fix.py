"""정규화 사본 — 기계적으로 고칠 수 있는 것만, 원본은 그대로, 의미 보존 확인."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import build, calendar, event_with, ics
from ics_guard.audit import audit_bytes, audit_file
from ics_guard.fix import (AUTO_RULES, compare_audits, fingerprint, fix_plan, normalize,
                           write_fixed_calendar)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BEFORE = EXAMPLES / "before/invite-bad.ics"


def test_before_example_is_bad():
    a = audit_file(BEFORE)
    assert a.score == 0 and a.verdict == "hold"
    ids = {f.id for f in a.findings}
    assert {"missing-version", "dtend-and-duration", "tzid-with-z", "bare-lf", "bom-present",
            "line-over-75-octets", "missing-prodid", "blank-line", "name-lowercase"} <= ids
    assert a.counts()["block"] == 3


def test_fix_before_to_after(tmp_path):
    before = audit_file(BEFORE)
    out = tmp_path / "good.ics"
    res = write_fixed_calendar(before, out)
    assert res.after_score == 100 and res.after_verdict == "pass"
    assert res.before_score == 0 and res.before_verdict == "hold"
    assert set(res.resolved) == {"missing-version", "missing-prodid", "bare-lf", "bom-present",
                                 "line-over-75-octets", "blank-line", "name-lowercase",
                                 "dtend-and-duration", "tzid-with-z"}
    assert res.remaining == [] and res.added == []
    assert res.preserved is True
    assert out.exists() and out.read_bytes().startswith(b"BEGIN:VCALENDAR\r\n")
    assert out.read_bytes() == (EXAMPLES / "after/invite-good.ics").read_bytes()


def test_original_untouched(tmp_path):
    original = BEFORE.read_bytes()
    before = audit_file(BEFORE)
    write_fixed_calendar(before, tmp_path / "out.ics")
    assert BEFORE.read_bytes() == original


def test_refuses_overwrite(tmp_path):
    before = audit_file(BEFORE)
    target = tmp_path / "exists.ics"
    target.write_bytes(b"keep me")
    with pytest.raises(FileExistsError):
        write_fixed_calendar(before, target)
    assert target.read_bytes() == b"keep me"


def test_refuses_same_path():
    before = audit_file(BEFORE)
    with pytest.raises((ValueError, FileExistsError)):
        write_fixed_calendar(before, BEFORE)


def test_requires_ics_suffix(tmp_path):
    before = audit_file(BEFORE)
    with pytest.raises(ValueError):
        write_fixed_calendar(before, tmp_path / "out.txt")


def test_normalize_refuses_malformed():
    data = build(calendar(extra=["이건 콜론 없는 줄"]))
    with pytest.raises(ValueError) as exc:
        normalize(data)
    assert "content-line-malformed" in str(exc.value)


def test_normalize_adds_version_and_prodid():
    data, _ = normalize(build(calendar(omit_version=True, omit_prodid=True)))
    a = audit_bytes(data)
    assert a.cal_prop("VERSION") == "2.0" and a.cal_prop("PRODID", )
    assert not a.has("missing-version") and not a.has("missing-prodid")


def test_normalize_drops_duration_when_dtend():
    lines = calendar(event_with(duration="DURATION:PT1H"))
    data, _ = normalize(build(lines))
    assert b"DURATION" not in data
    assert audit_bytes(data).score == 100


def test_normalize_drops_tzid_on_utc_and_date():
    lines = calendar(event_with(dtstart="DTSTART;TZID=Asia/Seoul:20261214T060000Z"))
    data, _ = normalize(build(lines))
    assert b"TZID=Asia/Seoul" not in data
    lines2 = calendar(event_with(dtstart="DTSTART;TZID=Asia/Seoul;VALUE=DATE:20261214",
                                 dtend="DTEND;VALUE=DATE:20261215"))
    data2, _ = normalize(build(lines2))
    assert b"TZID" not in data2


def test_normalize_folds_by_octets_and_crlf():
    lines = calendar(event_with(summary="SUMMARY:" + "가" * 60))
    data, _ = normalize(build(lines))
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    physical = data.split(b"\r\n")[:-1]
    assert max(len(x) for x in physical) <= 75
    # 값은 그대로 이어진다
    assert audit_bytes(data).events[0].summary == "가" * 60


def test_normalize_uppercases_names_and_strips_bom_blank():
    lines = [l.replace("SUMMARY:", "summary:") if l.startswith("SUMMARY:") else l for l in calendar()]
    lines.insert(4, "")
    data, _ = normalize(build(lines, bom=True))
    assert not data.startswith(b"\xef\xbb\xbf")
    assert b"\r\n\r\n" not in data
    assert b"SUMMARY:" in data


def test_normalize_preserves_unrelated_content():
    lines = calendar(event_with(summary=["RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4", "EXDATE:20261221T060000Z",
                                         "SUMMARY:그대로"]))
    data, _ = normalize(build(lines))
    assert b"RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4" in data
    assert b"EXDATE:20261221T060000Z" in data


def test_fingerprint_changes_when_time_changes():
    a = audit_bytes(ics())
    b = audit_bytes(ics(event_with(dtstart="DTSTART:20261214T070000Z", dtend="DTEND:20261214T080000Z")))
    assert fingerprint(a) != fingerprint(b)


def test_compare_audits(tmp_path):
    before = audit_file(BEFORE)
    after_path = tmp_path / "good.ics"
    write_fixed_calendar(before, after_path)
    after = audit_file(after_path)
    result = compare_audits(before, after)
    assert result["before_score"] == 0 and result["after_score"] == 100
    assert result["preserved"] is True and result["added"] == [] and result["kept"] == []
    assert len(result["resolved"]) == 9


def test_fix_plan_partitions():
    before = audit_file(BEFORE)
    rows = fix_plan(before)
    auto = {r[0] for r in rows if r[1]}
    manual = {r[0] for r in rows if not r[1]}
    assert auto == {f.id for f in before.findings}
    assert manual == set()


def test_fix_plan_manual_rules_for_dst_example():
    a = audit_file(EXAMPLES / "cases/floating.ics")
    rows = fix_plan(a)
    assert all(not auto for _, auto, _ in rows)  # floating 은 자동으로 못 고친다


def test_auto_rules_subset_of_rule_ids():
    from ics_guard import rules as rules_mod
    assert AUTO_RULES <= {r.id for r in rules_mod.RULES}


def test_fix_does_not_touch_manual_warnings():
    # 반복 RRULE 불일치 같은 의미 문제는 그대로 남는다
    lines = calendar(event_with(
        dtstart="DTSTART;TZID=America/New_York:20260308T023000",
        dtend="DTEND;TZID=America/New_York:20260308T033000"))
    before = audit_bytes(build(lines, crlf=False))
    data, _ = normalize(build(lines, crlf=False))
    after = audit_bytes(data)
    assert after.has("dst-gap-time") and before.has("dst-gap-time")
