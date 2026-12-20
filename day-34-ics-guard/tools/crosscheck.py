#!/usr/bin/env python3
"""독립 구현 대조 — icalendar · recurring-ical-events · python-dateutil.

    python3 tools/crosscheck.py --dir /path/to/ics-corpus --out work/crosscheck.json

코퍼스는 저장소에 넣지 않는다(외부 경로). 결과만 JSON 으로 남긴다.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ics_guard import audit_bytes  # noqa: E402
from ics_guard.occurrences import expand_calendar  # noqa: E402
from ics_guard.tz import resolve_wall  # noqa: E402
from ics_guard.recurrence import expand_rule  # noqa: E402

import warnings  # noqa: E402
warnings.filterwarnings('ignore')
import icalendar  # noqa: E402
import recurring_ical_events  # noqa: E402
from dateutil.rrule import rrulestr  # noqa: E402


def _to_utc_naive(dt) -> datetime | None:
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default="work/crosscheck.json")
    args = ap.parse_args()
    root = Path(args.dir)
    files = sorted(p for p in root.rglob("*.ics"))
    report: dict = {
        "files": len(files), "parsed_icalendar": 0, "parse_fail": 0,
        "events_ours": 0, "events_icalendar": 0, "event_count_match": 0, "event_count_mismatch": [],
        "dtstart_checked": 0, "dtstart_match": 0, "dtstart_mismatch": [],
        "rules_checked": 0, "rules_match": 0, "rules_mismatch": [],
        "occ_checked": 0, "occ_match": 0, "occ_mismatch": [], "occ_skipped": 0,
        "cancelled_checked": 0, "cancelled_match": 0, "cancelled_mismatch": [],
        "override_series": 0,
    }
    for path in files:
        raw = path.read_bytes()
        rel = str(path.relative_to(root))
        try:
            cal_ext = icalendar.Calendar.from_ical(raw)
        except Exception as exc:
            report["parse_fail"] += 1
            continue
        report["parsed_icalendar"] += 1
        try:
            audit = audit_bytes(raw, path=str(path))
        except Exception as exc:
            report["event_count_mismatch"].append({"file": rel, "error": f"ours: {exc}"})
            continue
        ext_events = [c for c in cal_ext.walk("VEVENT")]
        ours = audit.events
        report["events_ours"] += len(ours)
        report["events_icalendar"] += len(ext_events)
        if len(ours) == len(ext_events):
            report["event_count_match"] += 1
        else:
            report["event_count_mismatch"].append({"file": rel, "ours": len(ours), "icalendar": len(ext_events)})

        # DTSTART UTC 순간 대조 (aware timed 이벤트만)
        ext_by_uid: dict[str, list] = {}
        for c in ext_events:
            uid = str(c.get("UID", ""))
            ext_by_uid.setdefault(uid, []).append(c)
        for ev, ext in zip(ours, ext_events):
            if ev.dtstart is None or ev.kind != "timed" or ev.dtstart.is_date or ev.is_override:
                continue
            ours_dt = resolve_wall(ev.dtstart.naive, ev.tz).utc
            if ours_dt is None:
                continue
            try:
                dt = ext.decoded("DTSTART")
            except Exception:
                continue
            u = _to_utc_naive(dt)
            if u is None:
                continue
            report["dtstart_checked"] += 1
            if u == ours_dt:
                report["dtstart_match"] += 1
            else:
                report["dtstart_mismatch"].append({
                    "file": rel, "uid": ev.uid, "ours": ours_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "icalendar": u.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "raw": ev.dtstart.raw, "tzid": ev.dtstart.tzid})

        # dateutil 로 RRULE 엔진 대조 (naive 벽시계)
        for ev in ours:
            if ev.dtstart is None or ev.dtstart.is_date or not ev.rrules:
                continue
            for rule in ev.rrules:
                if rule.fatal:
                    continue
                base = ev.dtstart.naive
                try:
                    du = list(itertools.islice(rrulestr(rule.raw, dtstart=base), 30))
                except Exception:
                    continue
                exp = expand_rule(base, rule, stop_after=datetime(2200, 1, 1), max_results=30)
                if exp.unsynced:
                    continue
                report["rules_checked"] += 1
                mine = exp.occurrences[:30]
                if mine == du:
                    report["rules_match"] += 1
                else:
                    report["rules_mismatch"].append({
                        "file": rel, "rule": rule.raw,
                        "ours": [str(x) for x in mine[:4]], "dateutil": [str(x) for x in du[:4]]})

        # recurring-ical-events 로 회차 대조 (aware timed · RRULE 만) — 파일당 한 번 펼쳐 비교
        by_uid_events: dict[str, list] = {}
        for ev in ours:
            if ev.uid:
                by_uid_events.setdefault(ev.uid, []).append(ev)
        masters = []
        for ev in ours:
            if ev.dtstart is None or ev.kind != "timed" or ev.is_override or not ev.rrules:
                continue
            if len(ev.rrules) > 1 or ev.rrules[0].fatal:
                continue
            if any(ct.is_date != ev.dtstart.is_date for ct in [*ev.exdates, *ev.rdates]):
                report["occ_skipped"] += 1
                continue
            pr = audit.probes.get(ev.index)
            if pr is None or pr.first_utc is None:
                report["occ_skipped"] += 1
                continue
            masters.append((ev, pr))
        if masters:
            firsts = [datetime.strptime(pr.first_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                      for _, pr in masters]
            ws = min(firsts) - timedelta(days=1)
            we = min(firsts) + timedelta(days=400)
            try:
                ext_occ = recurring_ical_events.of(cal_ext, components=["VEVENT"]).between(ws, we)
                exp = expand_calendar(audit.parsed, audit.resolver, ws, we, max_occurrences=200000)
            except Exception:
                report["occ_skipped"] += len(masters)
                masters = []
            if masters:
                ext_active: dict[str, set[str]] = {}
                ext_cancel: dict[str, set[str]] = {}
                for item in ext_occ:
                    try:
                        dt = _to_utc_naive(item.decoded("DTSTART"))
                    except Exception:
                        dt = None
                    if dt is None:
                        continue
                    uid = str(item.get("UID", ""))
                    key = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                    if str(item.get("STATUS", "")).upper() == "CANCELLED":
                        ext_cancel.setdefault(uid, set()).add(key)
                    else:
                        ext_active.setdefault(uid, set()).add(key)
                ours_active: dict[str, set[str]] = {}
                ours_cancel: dict[str, set[str]] = {}
                for o in exp.active:
                    ours_active.setdefault(o.uid or "", set()).add(o.utc_iso)
                for o in exp.cancelled:
                    ours_cancel.setdefault(o.uid or "", set()).add(o.utc_iso)
                for ev, pr in masters:
                    if exp.truncated:
                        report["occ_skipped"] += 1
                        continue
                    uid = ev.uid or ""
                    oc = ours_cancel.get(uid, set())
                    ec = ext_cancel.get(uid, set())
                    if any(e.is_override for e in by_uid_events.get(uid, [])):
                        # 덮어쓰기·취소가 있는 시리즈 — 취소된 회차만 따로 대조
                        report["override_series"] += 1
                        if ec or oc:
                            report["cancelled_checked"] += 1
                            if ec == oc:
                                report["cancelled_match"] += 1
                            else:
                                report["cancelled_mismatch"].append({
                                    "file": rel, "uid": ev.uid,
                                    "only_ours": sorted(oc - ec)[:3], "only_ext": sorted(ec - oc)[:3]})
                        continue
                    oa = ours_active.get(uid, set())
                    ea = ext_active.get(uid, set())
                    report["occ_checked"] += 1
                    if oa == ea:
                        report["occ_match"] += 1
                    else:
                        report["occ_mismatch"].append({
                            "file": rel, "uid": ev.uid, "rule": ev.rrules[0].raw,
                            "only_ours": sorted(oa - ea)[:3], "only_ext": sorted(ea - oa)[:3],
                            "n_ours": len(oa), "n_ext": len(ea)})
                    if ec or oc:
                        report["cancelled_checked"] += 1
                        if ec == oc:
                            report["cancelled_match"] += 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    keys = ["files", "parsed_icalendar", "parse_fail", "events_ours", "events_icalendar",
            "event_count_match", "dtstart_checked", "dtstart_match", "rules_checked", "rules_match",
            "occ_checked", "occ_match", "occ_skipped", "override_series", "cancelled_checked", "cancelled_match"]
    print(json.dumps({k: report[k] for k in keys}, ensure_ascii=False))
    print("mismatch counts:", {k: len(report[k]) for k in
                               ("event_count_mismatch", "dtstart_mismatch", "rules_mismatch", "occ_mismatch",
                                "cancelled_mismatch")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
