"""시간대 — IANA(zoneinfo) 와 파일 안 VTIMEZONE 을 함께 해석한다.

VTIMEZONE 은 표준/일광절약(STANDARD/DAYLIGHT) 하위 컴포넌트의 DTSTART·TZOFFSETFROM·TZOFFSETTO·
RRULE·RDATE 로 전환표를 만들어 tzinfo 처럼 쓴다. 벽시계 → UTC 변환은 '없는 시각(봄 전진 구멍)'과
'두 번 있는 시각(가을 되돌림 겹침)'을 구분해 돌려준다.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .model import Component, unescape_text
from .recurrence import expand_rule
from .values import RRule, parse_cal_time, parse_rrule

_OFFSET_RE = re.compile(r"^([+-])(\d{2})(\d{2})$")
TRANSITION_LAST_YEAR = 2100


def parse_offset(text: str) -> int | None:
    """`+0900` / `-0530` → 초. 형식이 틀리면 None."""
    m = _OFFSET_RE.match(text.strip())
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    hh, mm = int(m.group(2)), int(m.group(3))
    if hh > 23 or mm > 59:
        return None
    return sign * (hh * 3600 + mm * 60)


def fmt_offset(seconds: int | None) -> str:
    if seconds is None:
        return "?"
    sign = "-" if seconds < 0 else "+"
    seconds = abs(seconds)
    return f"{sign}{seconds // 3600:02d}{(seconds % 3600) // 60:02d}"


@dataclass
class VtzSub:
    kind: str  # STANDARD / DAYLIGHT
    dtstart: datetime | None = None
    offset_from: int | None = None
    offset_to: int | None = None
    rrule: RRule | None = None
    rdates: list[datetime] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


@dataclass
class VTimezone:
    tzid: str | None
    subs: list[VtzSub] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return bool(self.tzid) and any(
            s.dtstart is not None and s.offset_from is not None and s.offset_to is not None for s in self.subs)


def _naive_from_prop(prop) -> datetime | None:
    ct, _ = parse_cal_time(prop.value, prop.param_one("TZID"))
    if ct is None or ct.is_date:
        return None
    return ct.naive


def parse_vtimezone(comp: Component) -> VTimezone:
    tzid_prop = comp.get("TZID")
    tzid = tzid_prop.value.strip() if tzid_prop is not None else None
    vt = VTimezone(tzid=tzid or None)
    if not tzid:
        vt.problems.append("vtimezone-missing-tzid")
    for sub in comp.children:
        if sub.name not in ("STANDARD", "DAYLIGHT"):
            continue
        s = VtzSub(kind=sub.name)
        ds = sub.get("DTSTART")
        if ds is not None:
            parsed, issues = parse_cal_time(ds.value, ds.param_one("TZID"))
            if parsed is not None and not parsed.is_date:
                s.dtstart = parsed.naive
        if s.dtstart is None:
            s.problems.append("vtimezone-dtstart-missing")
        for key, attr in (("TZOFFSETFROM", "offset_from"), ("TZOFFSETTO", "offset_to")):
            p = sub.get(key)
            if p is None:
                s.problems.append("vtimezone-missing-offset")
                continue
            val = parse_offset(p.value)
            if val is None:
                s.problems.append("vtimezone-offset-invalid")
            else:
                setattr(s, attr, val)
        rr = sub.get("RRULE")
        if rr is not None:
            rule = parse_rrule(rr.value)
            if not rule.fatal:
                s.rrule = rule
        for rd in sub.all("RDATE"):
            for token in rd.value.split(","):
                parsed, _ = parse_cal_time(token.strip())
                if parsed is not None and not parsed.is_date:
                    s.rdates.append(parsed.naive)
        vt.subs.append(s)
    if not vt.subs:
        vt.problems.append("vtimezone-no-subcomponent")
    return vt


class VtzInfo(tzinfo):
    """VTIMEZONE 전환표에서 오프셋을 계산하는 tzinfo."""

    def __init__(self, tzid: str, transitions: list[tuple[datetime, int, int]], default_offset: int,
                 fallback: tzinfo | None = None):
        self._tzid = tzid
        self._trans = sorted(transitions, key=lambda t: t[0])
        self._utcs = [t[0] for t in self._trans]
        self._default = default_offset
        self._fallback = fallback
        offs = {o for t in self._trans for o in (t[1], t[2])} | {default_offset}
        if fallback is not None:
            for month in (1, 4, 7, 10):
                sample = datetime(2020, month, 1, tzinfo=timezone.utc).astimezone(fallback).utcoffset()
                if sample is not None:
                    offs.add(int(sample.total_seconds()))
        self._offsets = sorted(offs)

    @property
    def transition_count(self) -> int:
        return len(self._trans)

    def _offset_at_utc(self, utc_naive: datetime) -> int:
        idx = bisect.bisect_right(self._utcs, utc_naive) - 1
        if idx < 0:
            # 첫 전환보다 이른 시각 — 파일이 그 전환만 정의했다. TZID 가 IANA 이름이면 실제 역사를 쓴다
            if self._fallback is not None:
                aware = utc_naive.replace(tzinfo=timezone.utc).astimezone(self._fallback)
                off = aware.utcoffset()
                if off is not None:
                    return int(off.total_seconds())
            return self._default
        return self._trans[idx][2]

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        if dt is None:
            return None
        naive = dt.replace(tzinfo=None)
        matches: list[int] = []
        for off in self._offsets:
            utc = naive - timedelta(seconds=off)
            if self._offset_at_utc(utc) == off:
                matches.append(off)
        if len(matches) == 1:
            return timedelta(seconds=matches[0])
        if len(matches) >= 2:
            matches.sort(reverse=True)  # 겹침: fold=0 이 먼저(큰 오프셋)
            return timedelta(seconds=matches[0] if dt.fold == 0 else matches[-1])
        # 구멍: 전환 직전 오프셋을 쓴다 (Python zoneinfo 와 같은 태도)
        for utc, off_from, off_to in self._trans:
            if off_from < off_to:
                onset_local = utc + timedelta(seconds=off_from)
                until_local = utc + timedelta(seconds=off_to)
                if onset_local <= naive < until_local:
                    return timedelta(seconds=off_from)
        return timedelta(seconds=self._default)

    def fromutc(self, dt: datetime) -> datetime:
        utc_naive = dt.replace(tzinfo=None)
        off = self._offset_at_utc(utc_naive)
        return dt + timedelta(seconds=off)

    def dst(self, dt: datetime | None) -> timedelta | None:
        return timedelta(0)

    def tzname(self, dt: datetime | None) -> str | None:
        return self._tzid

    def __repr__(self) -> str:
        return f"VtzInfo({self._tzid!r}, {len(self._trans)} transitions)"


def build_vtz(vt: VTimezone, fallback: tzinfo | None = None) -> VtzInfo | None:
    if not vt.usable:
        return None
    raw: list[tuple[datetime, int, int]] = []
    for sub in vt.subs:
        if sub.dtstart is None or sub.offset_from is None or sub.offset_to is None:
            continue
        onsets = [sub.dtstart]
        if sub.rrule is not None:
            stop = datetime(TRANSITION_LAST_YEAR, 1, 1)
            exp = expand_rule(sub.dtstart, sub.rrule, stop_after=stop, max_results=500)
            onsets.extend(exp.occurrences)
        onsets.extend(sub.rdates)
        for onset in onsets:
            utc = onset - timedelta(seconds=sub.offset_from)
            raw.append((utc, sub.offset_from, sub.offset_to))
    if not raw:
        return None
    raw.sort(key=lambda t: t[0])
    default = raw[0][1]
    return VtzInfo(vt.tzid or "custom", raw, default, fallback=fallback)


@dataclass
class ZoneResolver:
    vtimezones: list[VTimezone] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.vtz: dict[str, VtzInfo] = {}
        self.vtz_by_tzid: dict[str, VTimezone] = {}
        for vt in self.vtimezones:
            if not vt.tzid:
                continue
            self.vtz_by_tzid[vt.tzid] = vt
            fb = None
            iana = _iana_candidates(vt.tzid.strip())
            for cand in iana:
                try:
                    fb = ZoneInfo(cand)
                    break
                except (ZoneInfoNotFoundError, ValueError, KeyError):
                    continue
            info = build_vtz(vt, fallback=fb)
            if info is not None:
                self.vtz[vt.tzid] = info

    def resolve(self, tzid: str | None) -> tuple[tzinfo | None, str]:
        """TZID → (tzinfo, 출처). 출처: vtimezone / iana / unknown."""
        if not tzid:
            return None, "unknown"
        key = tzid.strip()
        if key in self.vtz:
            return self.vtz[key], "vtimezone"
        if key.lstrip("/") in self.vtz:
            return self.vtz[key.lstrip("/")], "vtimezone"
        for cand in _iana_candidates(key):
            try:
                return ZoneInfo(cand), "iana"
            except (ZoneInfoNotFoundError, ValueError, KeyError):
                continue
        return None, "unknown"

    def iana_name(self, tzid: str | None) -> str | None:
        if not tzid:
            return None
        for cand in _iana_candidates(tzid.strip()):
            try:
                ZoneInfo(cand)
                return cand
            except (ZoneInfoNotFoundError, ValueError, KeyError):
                continue
        return None


def _iana_candidates(tzid: str) -> list[str]:
    out: list[str] = []
    cleaned = tzid.lstrip("/")
    out.append(cleaned)
    parts = [p for p in cleaned.split("/") if p]
    if len(parts) >= 2:
        out.append("/".join(parts[-2:]))
    if parts and parts[-1] not in out:
        out.append(parts[-1])
    return out


def fmt_local_iso(naive: datetime, offset_seconds: int) -> str:
    sign = "+" if offset_seconds >= 0 else "-"
    off = abs(offset_seconds)
    return f"{naive.strftime('%Y-%m-%dT%H:%M:%S')}{sign}{off // 3600:02d}{(off % 3600) // 60:02d}"


def fmt_utc_iso(utc_naive: datetime) -> str:
    return utc_naive.strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class WallResolution:
    utc: datetime | None
    offset: int | None
    state: str  # ok / gap / ambiguous / none
    local_iso: str
    utc_iso: str | None


def resolve_wall(naive: datetime, tz: tzinfo | None) -> WallResolution:
    """벽시계 naive + tz → UTC 순간과 '구멍/겹침' 상태."""
    if tz is None:
        return WallResolution(utc=None, offset=None, state="none",
                              local_iso=naive.strftime("%Y-%m-%dT%H:%M:%S"), utc_iso=None)
    a0 = naive.replace(tzinfo=tz, fold=0)
    utc0 = a0.astimezone(timezone.utc)
    back = utc0.astimezone(tz).replace(tzinfo=None)
    if back != naive:
        state = "gap"  # 봄 전진 구멍 — 되돌려 보면 다른 시각이 된다
    else:
        a1 = naive.replace(tzinfo=tz, fold=1)
        state = "ambiguous" if a0.utcoffset() != a1.utcoffset() else "ok"
    utc = a0.astimezone(timezone.utc).replace(tzinfo=None)
    offset = int(a0.utcoffset().total_seconds())
    return WallResolution(utc=utc, offset=offset, state=state,
                          local_iso=fmt_local_iso(naive, offset), utc_iso=fmt_utc_iso(utc))


def offset_at(utc_naive: datetime, tz: tzinfo) -> int:
    aware = utc_naive.replace(tzinfo=timezone.utc).astimezone(tz)
    return int(aware.utcoffset().total_seconds())
