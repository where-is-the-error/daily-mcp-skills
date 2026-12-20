"""일정 펼치기 — RRULE·RDATE·EXDATE·RECURRENCE-ID·취소를 창 안에서 계산한다.

모든 펼침은 (window_start, window_end) 와 max_occurrences 로 묶는다. 결과는
active(살아 있는 회차)와 cancelled(취소된 회차)로 나누고, 상한에 걸리면 truncated=True.
시각 비교는 UTC 순간으로 하고, 떠 있는 시간(floating)·종일 일정은 UTC 순간이 없다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo

from .events import EventInfo, extract_events
from .parser import ParseResult
from .recurrence import expand_rule
from .tz import ZoneResolver, resolve_wall
from .values import CalTime, RRule


@dataclass
class Occurrence:
    uid: str | None
    summary: str | None
    kind: str  # timed / floating / all_day
    local_iso: str
    utc_iso: str | None
    start_utc: datetime | None
    end_utc: datetime | None
    start_local: datetime
    end_local: datetime
    tzid: str | None = None
    offset_seconds: int | None = None
    cancelled: bool = False
    override: bool = False
    is_recurring: bool = False
    recurrence_id: str | None = None
    state: str = "ok"  # ok / gap / ambiguous / none

    def as_dict(self) -> dict:
        return {
            "uid": self.uid, "summary": self.summary, "kind": self.kind,
            "local_iso": self.local_iso, "utc_iso": self.utc_iso, "tzid": self.tzid,
            "offset_seconds": self.offset_seconds, "cancelled": self.cancelled,
            "override": self.override, "is_recurring": self.is_recurring,
            "recurrence_id": self.recurrence_id, "state": self.state,
        }


@dataclass
class Expansion:
    window_start: datetime
    window_end: datetime
    active: list[Occurrence] = field(default_factory=list)
    cancelled: list[Occurrence] = field(default_factory=list)
    truncated: bool = False
    errors: list[str] = field(default_factory=list)
    events: int = 0
    series: int = 0

    @property
    def all(self) -> list[Occurrence]:
        return sorted(self.active + self.cancelled, key=_sort_key)

    @property
    def inspected(self) -> int:
        return len(self.active) + len(self.cancelled)


@dataclass
class Timing:
    mode: str  # elapsed / wall_days / clock / all_day
    all_day_days: int = 0
    day_part: int = 0
    clock_seconds: int = 0
    elapsed_seconds: int = 0


def _sort_key(o: Occurrence):
    if o.start_utc is not None:
        return (o.start_utc, 1 if o.cancelled else 0)
    return (o.start_local, 1 if o.cancelled else 0)


def _master_wall_res(ev: EventInfo, naive: datetime, resolver: ZoneResolver):
    return resolve_wall(naive, ev.tz)


MAX_DAYS = 365 * 20  # 기간 상한 20년 — 비정상적으로 큰 DURATION 으로 넘치지 않게


MAX_SECONDS = MAX_DAYS * 86400


def _clamp_days(d: int) -> int:
    return max(-MAX_DAYS, min(MAX_DAYS, d))


def _clamp_seconds(s: int) -> int:
    return max(-MAX_SECONDS, min(MAX_SECONDS, s))


def timing_for(ev: EventInfo, resolver: ZoneResolver) -> Timing:
    """DTSTART 기준 한 회차의 길이 규칙을 정한다."""
    if ev.dtstart is None:
        return Timing("clock", 0)
    if ev.kind == "all_day":
        sd = ev.dtstart.value  # type: ignore[assignment]
        if ev.dtend is not None and ev.dtend.value is not None and ev.dtend.is_date:
            days = (ev.dtend.value - sd).days  # type: ignore[operator]
            return Timing("all_day", all_day_days=_clamp_days(days))
        if ev.duration is not None:
            days = ev.duration.total_seconds() // 86400
            return Timing("all_day", all_day_days=_clamp_days(int(days)) if ev.duration.total_seconds() > 0 else 0)
        return Timing("all_day", all_day_days=1)
    base = ev.dtstart.naive
    aware = ev.kind == "timed" and ev.tz is not None
    if ev.dtend is not None and ev.dtend.value is not None and not ev.dtend.is_date:
        if aware:
            s_res = resolve_wall(base, ev.tz)
            e_tz = ev.tz
            if ev.dtend.is_utc:
                e_tz = timezone.utc
            elif ev.dtend.tzid:
                t, _ = resolver.resolve(ev.dtend.tzid)
                e_tz = t or ev.tz
            e_res = resolve_wall(ev.dtend.naive, e_tz)
            if s_res.utc is not None and e_res.utc is not None:
                return Timing("elapsed", elapsed_seconds=_clamp_seconds(int((e_res.utc - s_res.utc).total_seconds())))
        elapsed = int((ev.dtend.naive - base).total_seconds())
        return Timing("clock", clock_seconds=_clamp_seconds(elapsed))
    if ev.duration is not None:
        d = ev.duration
        if d.is_nominal_days:
            return Timing("wall_days", day_part=_clamp_days(d.day_part), clock_seconds=_clamp_seconds(d.clock_seconds))
        return Timing("clock", clock_seconds=_clamp_seconds(d.clock_seconds))
    return Timing("clock", clock_seconds=0)


def _series_starts(ev: EventInfo, resolver: ZoneResolver, stop_after: datetime | None,
                   max_results: int | None, start_from: datetime | None = None
                   ) -> tuple[list[tuple[tuple, datetime]], bool, bool, bool]:
    """마스터 하나의 회차 시작 목록 [(instance_key, naive wall)].
    반환: (목록, truncated, hit_cap, unsynced)."""
    if ev.dtstart is None:
        return [], False, False, False
    base = ev.dtstart.naive
    if ev.kind == "all_day":
        base = datetime(base.year, base.month, base.day)
    occurrences: dict[tuple, datetime] = {}
    truncated = False
    hit_cap = False
    unsynced = False
    if ev.is_recurring:
        rule = ev.rrules[0] if ev.rrules else None
        if rule is not None and not rule.fatal:
            tz_for_until = ev.tz if ev.kind in ("timed", "all_day") else None
            if ev.kind == "all_day" and rule.until is not None and rule.until.is_date:
                tz_for_until = None
            exp = expand_rule(base, rule, tz=tz_for_until, stop_after=stop_after,
                              max_results=max_results, start_from=start_from)
            truncated = truncated or exp.truncated
            hit_cap = hit_cap or exp.hit_period_cap
            unsynced = exp.unsynced
            for occ in exp.occurrences:
                occurrences[_wall_key(ev, occ, resolver)] = occ
        for rd in ev.rdates:
            naive = _to_event_wall(ev, rd, resolver)
            if naive is not None:
                occurrences[_wall_key(ev, naive, resolver)] = naive
        date_exdates = {ex.value for ex in ev.exdates if ev.kind != "all_day" and ex.is_date}
        for ex in ev.exdates:
            if ev.kind != "all_day" and ex.is_date:
                continue  # 날짜만 적힌 EXDATE 는 그 '현지 날짜'의 회차를 뺀다 (아래)
            occurrences.pop(instance_key(ex, ev, resolver), None)
        if date_exdates:
            for key, naive in list(occurrences.items()):
                if naive.date() in date_exdates:
                    occurrences.pop(key, None)
    else:
        occurrences[_wall_key(ev, base, resolver)] = base
    items = sorted(occurrences.items(), key=lambda kv: kv[1])
    return items, truncated, hit_cap, unsynced


def _wall_key(ev: EventInfo, naive: datetime, resolver: ZoneResolver) -> tuple:
    if ev.kind == "all_day":
        return ("d", naive.date())
    if ev.kind == "floating":
        return ("n", naive)
    res = resolve_wall(naive, ev.tz)
    return ("u", res.utc)


def instance_key(ct: CalTime, ev: EventInfo, resolver: ZoneResolver) -> tuple:
    """EXDATE·RDATE·RECURRENCE-ID 값 → 마스터 회차와 맞출 키."""
    if ev.kind == "all_day":
        if ct.is_date:
            return ("d", ct.value)
        return ("d", ct.naive.date())
    if ev.kind == "floating":
        if ct.is_date:
            return ("n", datetime(ct.value.year, ct.value.month, ct.value.day))
        return ("n", ct.naive)
    # aware 타이밍
    if ct.is_date:
        naive = datetime(ct.value.year, ct.value.month, ct.value.day)
        return ("u", resolve_wall(naive, ev.tz).utc)
    if ct.is_utc:
        return ("u", ct.naive)
    if ct.tzid:
        tz, _ = resolver.resolve(ct.tzid)
        if tz is not None:
            return ("u", resolve_wall(ct.naive, tz).utc)
    return ("u", resolve_wall(ct.naive, ev.tz).utc)


def _to_event_wall(ev: EventInfo, ct: CalTime, resolver: ZoneResolver) -> datetime | None:
    """RDATE 값을 이 일정의 현지 벽시계로 옮긴다."""
    if ct.is_date:
        return datetime(ct.value.year, ct.value.month, ct.value.day)  # type: ignore[union-attr]
    if ev.kind == "floating":
        return ct.naive
    if ct.is_utc:
        utc = ct.naive
    elif ct.tzid:
        tz, _ = resolver.resolve(ct.tzid)
        if tz is None:
            return None
        utc = resolve_wall(ct.naive, tz).utc
    else:
        return ct.naive
    if utc is None:
        return None
    return utc.replace(tzinfo=timezone.utc).astimezone(ev.tz).replace(tzinfo=None)


def build_occurrence(ev: EventInfo, start_naive: datetime, timing: Timing, resolver: ZoneResolver,
                     *, cancelled: bool = False, override: bool = False,
                     is_recurring: bool = False, recurrence_id: str | None = None) -> Occurrence:
    if ev.kind == "all_day":
        sd = start_naive.date()
        ed = sd + timedelta(days=max(0, timing.all_day_days))
        return Occurrence(
            uid=ev.uid, summary=ev.summary, kind="all_day", local_iso=sd.isoformat(), utc_iso=None,
            start_utc=None, end_utc=None, start_local=datetime(sd.year, sd.month, sd.day),
            end_local=datetime(ed.year, ed.month, ed.day), tzid=None, offset_seconds=None,
            cancelled=cancelled, override=override, is_recurring=is_recurring,
            recurrence_id=recurrence_id, state="none")
    if ev.kind == "floating":
        end = start_naive + timedelta(days=timing.day_part, seconds=timing.clock_seconds) \
            if timing.mode in ("wall_days",) else start_naive + timedelta(seconds=timing.clock_seconds)
        return Occurrence(
            uid=ev.uid, summary=ev.summary, kind="floating",
            local_iso=start_naive.strftime("%Y-%m-%dT%H:%M:%S"), utc_iso=None,
            start_utc=None, end_utc=None, start_local=start_naive, end_local=end,
            tzid=None, offset_seconds=None, cancelled=cancelled, override=override,
            is_recurring=is_recurring, recurrence_id=recurrence_id, state="none")
    res = resolve_wall(start_naive, ev.tz)
    start_utc = res.utc
    if timing.mode == "wall_days":
        end_wall = start_naive + timedelta(days=timing.day_part, seconds=timing.clock_seconds)
        end_utc = resolve_wall(end_wall, ev.tz).utc
    else:
        end_utc = start_utc + timedelta(seconds=timing.elapsed_seconds or timing.clock_seconds)
    return Occurrence(
        uid=ev.uid, summary=ev.summary, kind="timed", local_iso=res.local_iso, utc_iso=res.utc_iso,
        start_utc=start_utc, end_utc=end_utc, start_local=start_naive,
        end_local=end_utc.replace(tzinfo=timezone.utc).astimezone(ev.tz).replace(tzinfo=None)
        if end_utc is not None and ev.tz is not None else start_naive,
        tzid=ev.dtstart.tzid if ev.dtstart is not None and ev.dtstart.tzid else (
            "UTC" if ev.dtstart is not None and ev.dtstart.is_utc else None),
        offset_seconds=res.offset, cancelled=cancelled, override=override,
        is_recurring=is_recurring, recurrence_id=recurrence_id, state=res.state)


def overlaps(occ: Occurrence, ws: datetime, we: datetime) -> bool:
    """창 [ws, we) 와 겹치는가 — 끝이 열린 구간, 시작이 we 와 같으면 제외."""
    ws_n, we_n = ws.astimezone(timezone.utc).replace(tzinfo=None), we.astimezone(timezone.utc).replace(tzinfo=None)
    if occ.start_utc is not None:
        s = occ.start_utc
        e = occ.end_utc if occ.end_utc is not None else s
        if e <= s:
            return ws_n <= s < we_n
        return e > ws_n and s < we_n
    if occ.kind == "all_day":
        s = occ.start_local
        e = occ.end_local
        if e <= s:
            return ws_n <= s < we_n
        return e > ws_n and s < we_n
    # floating — 창의 UTC 벽시계와 비교
    s = occ.start_local
    e = occ.end_local
    if e <= s:
        return ws_n <= s < we_n
    return e > ws_n and s < we_n


def expand_calendar(parsed: ParseResult, resolver: ZoneResolver, window_start: datetime,
                    window_end: datetime, max_occurrences: int = 500) -> Expansion:
    if window_start.tzinfo is None:
        window_start = window_start.replace(tzinfo=timezone.utc)
    if window_end.tzinfo is None:
        window_end = window_end.replace(tzinfo=timezone.utc)
    window_start = window_start.astimezone(timezone.utc)
    window_end = window_end.astimezone(timezone.utc)
    exp = Expansion(window_start=window_start, window_end=window_end)
    if window_end <= window_start:
        exp.errors.append("window_end 가 window_start 보다 뒤여야 합니다")
        return exp
    events, _ = extract_events(parsed, resolver)
    exp.events = len(events)
    masters: dict[str, list[EventInfo]] = {}
    overrides: dict[str, dict[tuple, EventInfo]] = {}
    for ev in events:
        if ev.is_override:
            rid = ev.recurrence_id
            if ev.uid and rid is not None:
                key = instance_key(rid, ev, resolver)
                overrides.setdefault(ev.uid, {})[key] = ev
    for ev in events:
        if not ev.is_override and ev.uid:
            masters.setdefault(ev.uid, []).append(ev)

    # 창 끝을 현지/날짜 기준으로 넉넉히 늘린 상한
    horizon = window_end + timedelta(days=2)
    all_occs: list[Occurrence] = []

    for ev in events:
        if ev.is_override or ev.dtstart is None:
            continue
        timing = timing_for(ev, resolver)
        stop_after = horizon.replace(tzinfo=None) + timedelta(days=2) if ev.kind == "all_day" else horizon
        if ev.kind == "timed" and ev.tz is not None:
            stop_after = horizon.astimezone(ev.tz).replace(tzinfo=None) + timedelta(days=1)
            start_from = window_start.astimezone(ev.tz).replace(tzinfo=None) - timedelta(days=2)
        elif ev.kind == "floating":
            stop_after = horizon.replace(tzinfo=None) + timedelta(days=1)
            start_from = window_start.replace(tzinfo=None) - timedelta(days=2)
        else:
            start_from = window_start.replace(tzinfo=None) - timedelta(days=2)
        starts, truncated, hit_cap, _ = _series_starts(ev, resolver, stop_after, None, start_from)
        if truncated:
            exp.truncated = True
        if hit_cap:
            exp.errors.append(f"{ev.summary or ev.uid}: 반복 기간 순회 상한에 걸렸습니다")
        if ev.is_recurring:
            exp.series += 1
        ov = overrides.get(ev.uid or "", {})
        master_cancelled = (ev.status or "").upper() == "CANCELLED"
        for key, naive in starts:
            if key in ov:
                continue  # 덮어쓰기(취소 포함)가 이 회차를 대신한다
            occ = build_occurrence(ev, naive, timing, resolver, cancelled=master_cancelled,
                                   is_recurring=ev.is_recurring)
            if overlaps(occ, window_start, window_end):
                all_occs.append(occ)

    # RECURRENCE-ID 덮어쓰기 (취소 포함)
    for ev in events:
        if not ev.is_override:
            continue
        timing = timing_for(ev, resolver)
        rid = ev.recurrence_id
        rid_iso = rid.with_tz_suffix() if rid is not None else None
        if ev.dtstart is not None:
            start_naive = ev.dtstart.naive
            if ev.kind == "all_day":
                start_naive = datetime(start_naive.year, start_naive.month, start_naive.day)
        elif rid is not None:
            start_naive = rid.naive
            if ev.kind == "all_day":
                start_naive = datetime(start_naive.year, start_naive.month, start_naive.day)
        else:
            continue
        cancelled = (ev.status or "").upper() == "CANCELLED"
        if ev.kind == "all_day" and rid is not None and not ev.dtstart:
            start_naive = datetime(rid.naive.year, rid.naive.month, rid.naive.day)
        occ = build_occurrence(ev, start_naive, timing, resolver, cancelled=cancelled, override=True,
                               is_recurring=False, recurrence_id=rid_iso)
        if overlaps(occ, window_start, window_end):
            all_occs.append(occ)

    all_occs.sort(key=_sort_key)
    if len(all_occs) > max_occurrences:
        exp.truncated = True
        all_occs = all_occs[:max_occurrences]
    exp.active = [o for o in all_occs if not o.cancelled]
    exp.cancelled = [o for o in all_occs if o.cancelled]
    return exp


def probe_series(ev: EventInfo, resolver: ZoneResolver, span_days: int = 400,
                 max_results: int = 60) -> tuple[list[Occurrence], bool, bool, bool]:
    """정적 감사용 짧은 탐침 — DTSTART 부터 span_days 안의 회차."""
    if ev.dtstart is None:
        return [], False, False, False
    base = ev.dtstart.naive
    if ev.kind == "all_day":
        base = datetime(base.year, base.month, base.day)
    stop = base + timedelta(days=span_days)
    timing = timing_for(ev, resolver)
    starts, truncated, hit_cap, unsynced = _series_starts(ev, resolver, stop, max_results)
    occs = [build_occurrence(ev, naive, timing, resolver, is_recurring=ev.is_recurring)
            for _, naive in starts]
    return occs, truncated, hit_cap, unsynced


def zone_matrix(parsed: ParseResult, resolver: ZoneResolver, *, uid: str | None = None,
                index: int = 0, zones: list[str] | None = None,
                window_start: datetime | None = None) -> list[dict]:
    """일정 하나가 여러 시간대에서 어떻게 읽히는지 — 첫 회차(또는 다음 회차) 기준."""
    events, _ = extract_events(parsed, resolver)
    events = [e for e in events if e.dtstart is not None]
    if uid:
        matches = [e for e in events if e.uid == uid]
    else:
        matches = [events[index]] if 0 <= index < len(events) else []
    if not matches:
        return []
    ev = matches[0]
    zones = zones or ["UTC", "Asia/Seoul", "America/New_York", "Europe/Berlin"]
    occs, _, _, _ = probe_series(ev, resolver, span_days=1, max_results=1)
    if window_start is not None:
        exp = expand_calendar(parsed, resolver, window_start, window_start + timedelta(days=366), 1)
        for o in exp.all:
            if o.uid == ev.uid:
                occs = [o]
                break
    if not occs:
        return []
    occ = occs[0]
    rows: list[dict] = []
    for name in zones:
        try:
            from zoneinfo import ZoneInfo
            z = ZoneInfo(name)
        except Exception:
            rows.append({"zone": name, "error": "알 수 없는 시간대"})
            continue
        if occ.utc_iso is None:
            rows.append({
                "zone": name, "kind": occ.kind,
                "local": occ.local_iso,
                "note": "떠 있는 시간(또는 종일) — 시간대를 바꿔도 벽시계가 그대로입니다"
                if occ.kind == "floating" else "종일 일정 — 날짜는 시간대와 무관합니다",
            })
            continue
        start_utc = occ.start_utc.replace(tzinfo=timezone.utc)
        local = start_utc.astimezone(z)
        off = int(local.utcoffset().total_seconds())
        sign = "+" if off >= 0 else "-"
        rows.append({
            "zone": name, "kind": "timed",
            "local": local.strftime("%Y-%m-%dT%H:%M:%S") + f"{sign}{abs(off) // 3600:02d}{(abs(off) % 3600) // 60:02d}",
            "weekday": local.strftime("%a"),
            "offset": off,
        })
    return rows
