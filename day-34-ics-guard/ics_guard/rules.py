"""규칙 책 — 캘린더 초대(.ics)를 보내기·가져오기 전에 무엇이 틀릴 수 있는지.

규칙 하나는 Audit 위의 작은 조건이고, 심각도(block/warn/info)·한국어 제목·괜찮은 조건·할 일을
가진다. 점수 100 에서 막음 -25 · 주의 -8 · 참고 0. 막음이 하나라도 있으면 보류.
모르는 것은 통과로 바꾸지 않는다 — 못 읽은 파일은 no-vcalendar 로 보류에 남는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .events import METHODS, STANDARD_COMPONENTS, email_of, email_valid, url_facts

BLOCK, WARN, INFO = "block", "warn", "info"
SCORE_PENALTY = {BLOCK: 25, WARN: 8, INFO: 0}
GROUPS = ("container", "fold", "component", "time", "timezone", "recurrence", "alarm", "attendee", "content")
GROUP_KO = {
    "container": "컨테이너(VCALENDAR)",
    "fold": "줄·인코딩",
    "component": "컴포넌트·필수 속성",
    "time": "시각·종료",
    "timezone": "시간대·서머타임",
    "recurrence": "반복 규칙",
    "alarm": "알림(VALARM)",
    "attendee": "초대·참석자",
    "content": "내용·첨부",
}

RRULE_VALUE_CODES = (
    "rrule-count-invalid", "rrule-until-invalid", "rrule-byday-invalid", "rrule-bymonthday-invalid",
    "rrule-byyearday-invalid", "rrule-byweekno-invalid", "rrule-bymonth-invalid", "rrule-bytime-invalid",
    "rrule-bysetpos-invalid", "rrule-wkst-invalid",
)

GEO_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?;[+-]?\d+(?:\.\d+)?$")


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    severity: str
    title: str
    fine_when: str
    advice: str
    check: Callable[[object], bool]


RULES: list[Rule] = []
BY_ID: dict[str, Rule] = {}


def rule(id: str, group: str, severity: str, title: str, fine_when: str, advice: str):
    def deco(fn):
        r = Rule(id, group, severity, title, fine_when, advice, fn)
        RULES.append(r)
        BY_ID[id] = r
        return fn
    return deco


def _issue(a, code: str) -> bool:
    return bool(a.codes(code))


def _any(a, pred) -> bool:
    return any(pred(e) for e in a.events)


def _has_rule_issue(a, codes) -> bool:
    for e in a.events:
        for r in e.rrules:
            for i in r.issues:
                if i.code in codes:
                    return True
    return False


def _vtz_problem(a, code: str) -> bool:
    for vt in a.resolver.vtimezones:
        if code in vt.problems:
            return True
        for sub in vt.subs:
            if code in sub.problems:
                return True
    return False


# ================================================================== container

@rule("no-vcalendar", "container", BLOCK, "VCALENDAR 를 찾지 못했다",
      "최상위에 BEGIN:VCALENDAR … END:VCALENDAR 가 하나 있다",
      "확장자나 내용이 iCalendar 가 맞는지 확인하세요. 못 읽은 파일은 통과가 아니라 보류입니다.")
def _no_vcal(a):
    return not a.vcalendars


@rule("multiple-vcalendar", "container", WARN, "VCALENDAR 가 여러 개다",
      "VCALENDAR 하나", "달력별로 파일을 나누거나 첫 VCALENDAR 만 남기세요. 도구마다 첫 것만 읽기도 합니다.")
def _multi_vcal(a):
    return len(a.vcalendars) > 1


@rule("missing-prodid", "container", WARN, "PRODID 가 없다",
      "VCALENDAR 에 PRODID 가 있다", "만든 프로그램 이름을 PRODID 로 넣으세요(규격 필수 속성).")
def _missing_prodid(a):
    return any(c.get("PRODID") is None for c in a.vcalendars)


@rule("missing-version", "container", BLOCK, "VERSION 이 없다",
      "VCALENDAR 에 VERSION:2.0 이 있다",
      "VERSION:2.0 을 넣으세요. VERSION 이 없으면 클라이언트가 파일을 거부할 수 있습니다.")
def _missing_version(a):
    return any(c.get("VERSION") is None for c in a.vcalendars)


@rule("version-not-2.0", "container", BLOCK, "VERSION 이 2.0 이 아니다",
      "VERSION:2.0", "RFC 5545 는 2.0 뿐입니다. VERSION:2.0 으로 맞추세요.")
def _version_20(a):
    for c in a.vcalendars:
        v = c.value("VERSION")
        if v is not None and v.strip() != "2.0":
            return True
    return False


@rule("method-unknown", "container", WARN, "METHOD 값이 규격에 없다",
      "METHOD 없음 또는 PUBLISH·REQUEST·REPLY·ADD·CANCEL·REFRESH·COUNTER·DECLINECOUNTER",
      "METHOD 값을 규격 값 중 하나로 맞추세요.")
def _method_unknown(a):
    return a.method is not None and a.method not in METHODS


@rule("nested-vcalendar", "container", BLOCK, "VCALENDAR 안에 VCALENDAR 가 있다",
      "VCALENDAR 는 최상위에만", "안쪽 VCALENDAR 를 꺼내 별도 파일로 만드세요.")
def _nested_vcal(a):
    return _issue(a, "nested-vcalendar")


@rule("x-wr-timezone-invalid", "container", WARN, "X-WR-TIMEZONE 을 해석할 수 없다",
      "X-WR-TIMEZONE 이 IANA 이름이거나 VTIMEZONE 에 있다",
      "Google Calendar 확장 값입니다. IANA 이름(예: Asia/Seoul)으로 바꾸거나 지우세요.")
def _xwr_bad(a):
    if not a.x_wr_timezone:
        return False
    if a.x_wr_timezone in a.vtz_tzids:
        return False
    return a.resolver.iana_name(a.x_wr_timezone) is None


@rule("empty-calendar", "container", WARN, "일정 컴포넌트가 하나도 없다",
      "VEVENT·VTODO·VJOURNAL·VFREEBUSY 중 하나 이상",
      "빈 달력입니다. 보내려는 일정이 들어갔는지 확인하세요.")
def _empty_cal(a):
    cal = a.cal
    if cal is None:
        return False
    return not any(c.name in ("VEVENT", "VTODO", "VJOURNAL", "VFREEBUSY") for c in cal.children)


# ================================================================== fold / encoding

@rule("bare-lf", "fold", WARN, "CRLF 가 아닌 LF 줄바꿈이 있다",
      "모든 줄이 CRLF(\\r\\n) 로 끝난다", "줄바꿈을 CRLF 로 바꿔 저장하세요. 일부 클라이언트가 줄을 잘못 붙입니다.")
def _bare_lf(a):
    return bool(a.parsed.stats.lf_only)


@rule("bare-cr", "fold", WARN, "CR 만 있는 줄바꿈이 있다",
      "모든 줄이 CRLF(\\r\\n) 로 끝난다", "줄바꿈을 CRLF 로 바꿔 저장하세요.")
def _bare_cr(a):
    return bool(a.parsed.stats.cr_only)


@rule("bom-present", "fold", WARN, "파일 맨 앞에 UTF-8 BOM 이 있다",
      "BOM 없이 UTF-8", "BOM 을 지우세요. 일부 클라이언트가 첫 속성 이름을 BOM 포함으로 읽습니다.")
def _bom(a):
    return a.parsed.stats.bom


@rule("invalid-utf8", "fold", BLOCK, "UTF-8 로 읽을 수 없는 바이트가 있다",
      "파일 전체가 UTF-8", "UTF-8 로 다시 저장하세요(EUC-KR·CP949 로 저장하면 한글이 깨집니다).")
def _bad_utf8(a):
    return bool(a.parsed.stats.invalid_utf8)


@rule("line-over-75-octets", "fold", WARN, "한 줄이 75옥텟을 넘는다",
      "모든 물리 줄이 CRLF 를 뺀 75옥텟 이하 (한글은 글자당 3옥텟)",
      "75옥텟에서 줄을 접으세요(다음 줄은 공백으로 시작). 글자 수로 접으면 한글 줄이 3배로 넘칩니다.")
def _over75(a):
    return bool(a.parsed.stats.over75)


@rule("fold-continuation-orphan", "fold", BLOCK, "앞줄 없이 공백으로 시작하는 줄이 있다",
      "접힌 줄은 앞의 내용 줄 뒤에만 온다", "첫 줄의 앞쪽 공백을 지우세요.")
def _orphan_cont(a):
    return _issue(a, "fold-continuation-orphan")


@rule("control-char", "fold", BLOCK, "제어 문자가 들어 있다",
      "탭을 뺀 제어 문자 없음", "값 안의 제어 문자를 지우세요. 클라이언트가 그 줄을 버리기도 합니다.")
def _control(a):
    return _issue(a, "control-char")


@rule("blank-line", "fold", INFO, "빈 줄이 있다",
      "빈 줄 없음", "빈 줄은 규격에 없습니다. 지워도 됩니다.")
def _blank(a):
    return bool(a.parsed.stats.blank_lines)


@rule("name-lowercase", "fold", INFO, "소문자 속성 이름이 있다",
      "속성·컴포넌트 이름은 대문자", "대문자로 바꾸세요. 대소문자를 구분하는 클라이언트가 있습니다.")
def _lowercase(a):
    return _issue(a, "name-lowercase")


@rule("content-line-malformed", "fold", BLOCK, "읽을 수 없는 내용 줄이 있다",
      "모든 줄이 NAME;PARAM=값:VALUE 또는 BEGIN/END", "해당 줄을 고치거나 지우세요. 그 줄의 일정·속성은 읽히지 않습니다.")
def _malformed(a):
    return _issue(a, "content-line-malformed")


@rule("param-malformed", "fold", WARN, "파라미터 형식이 깨졌다",
      "파라미터는 NAME=값 (값에 ; : , 가 있으면 따옴표)", "`KEY=값` 으로 고치고 따옴표를 닫으세요.")
def _param_bad(a):
    return _issue(a, "param-malformed") or _issue(a, "param-quote-unclosed")


# ================================================================== component

@rule("missing-uid", "component", BLOCK, "VEVENT 에 UID 가 없다",
      "VEVENT 마다 UID 가 있다", "UID 를 넣으세요. 없으면 같은 일정인지 못 알아봐 초대·동기화에서 중복되거나 빠집니다.")
def _missing_uid(a):
    return _any(a, lambda e: not (e.uid or "").strip())


@rule("duplicate-uid", "component", WARN, "같은 UID 의 일정이 여럿이다",
      "마스터 일정의 UID 는 겹치지 않는다", "다른 일정이면 UID 를 새로 만들고, 같은 일정의 수정이면 RECURRENCE-ID·SEQUENCE 로 구분하세요.")
def _dup_uid(a):
    seen: dict[str, int] = {}
    for e in a.events:
        if e.uid and not e.is_override:
            seen[e.uid] = seen.get(e.uid, 0) + 1
    return any(n > 1 for n in seen.values())


@rule("missing-dtstamp", "component", WARN, "DTSTAMP 가 없다",
      "VEVENT 마다 DTSTAMP 가 있다", "만든 시각을 UTC(Z) DTSTAMP 로 넣으세요(규격 필수 속성).")
def _missing_dtstamp(a):
    return _any(a, lambda e: not e.has_dtstamp)


@rule("dtstamp-not-utc", "component", WARN, "DTSTAMP 가 UTC(Z) 가 아니다",
      "DTSTAMP 는 YYYYMMDDTHHMMSSZ", "Z 를 붙여 UTC 로 적으세요.")
def _dtstamp_not_utc(a):
    return _any(a, lambda e: e.dtstamp is not None and not e.dtstamp.is_utc)


@rule("missing-dtstart", "component", BLOCK, "VEVENT 에 DTSTART 가 없다",
      "VEVENT 마다 DTSTART 가 있다", "시작 시각(또는 날짜)을 넣으세요. 언제인지 모르는 일정은 달력에 놓을 수 없습니다.")
def _missing_dtstart(a):
    return _any(a, lambda e: not e.has_dtstart)


@rule("missing-summary", "component", INFO, "SUMMARY 가 없다",
      "일정마다 제목(SUMMARY)", "제목을 넣으면 초대 목록에서 알아보기 쉽습니다.")
def _missing_summary(a):
    return _any(a, lambda e: e.summary is None)


@rule("orphan-valarm", "component", WARN, "VALARM 이 VEVENT/VTODO 밖에 있다",
      "VALARM 은 VEVENT 또는 VTODO 의 자식", "VALARM 을 일정 안으로 옮기세요. 밖에 있으면 알림이 울리지 않습니다.")
def _orphan_valarm(a):
    for c in a.parsed.all_components():
        if c.name == "VALARM" and (c.parent is None or c.parent.name not in ("VEVENT", "VTODO")):
            return True
    return False


@rule("unknown-component", "component", INFO, "모르는 컴포넌트가 있다",
      "VCALENDAR·VEVENT·VTODO·VJOURNAL·VFREEBUSY·VTIMEZONE·VALARM·STANDARD·DAYLIGHT 또는 X- 로 시작",
      "오타이거나 확장 컴포넌트입니다. 클라이언트가 무시할 수 있습니다.")
def _unknown_comp(a):
    for c in a.parsed.all_components():
        if c.name not in STANDARD_COMPONENTS and not c.name.startswith("X-"):
            return True
    return False


@rule("component-unclosed", "component", BLOCK, "BEGIN 만 있고 END 가 없는 컴포넌트가 있다",
      "모든 BEGIN 에 짝이 되는 END", "END 를 넣으세요. 그 뒤 속성이 어느 일정에도 붙지 않습니다.")
def _unclosed(a):
    return _issue(a, "component-unclosed")


@rule("component-mismatch", "component", BLOCK, "BEGIN 과 END 의 컴포넌트 이름이 다르다",
      "BEGIN:X 와 END:X 가 짝을 이룬다", "짝을 맞추세요. 안쪽 컴포넌트가 통째로 사라질 수 있습니다.")
def _mismatch(a):
    return _issue(a, "component-mismatch")


@rule("stray-end", "component", BLOCK, "짝 없는 END 가 있다",
      "모든 END 는 열린 컴포넌트를 닫는다", "남는 END 를 지우세요.")
def _stray_end(a):
    return _issue(a, "stray-end")


@rule("property-outside-component", "component", WARN, "컴포넌트 밖에 속성이 있다",
      "모든 속성은 VCALENDAR 또는 그 안의 컴포넌트에 속한다", "속성을 올바른 컴포넌트 안으로 옮기세요. 밖의 줄은 무시됩니다.")
def _prop_outside(a):
    return _issue(a, "property-outside-component")


# ================================================================== time

@rule("dtend-and-duration", "time", BLOCK, "DTEND 와 DURATION 이 둘 다 있다",
      "종료는 DTEND 또는 DURATION 중 하나만", "둘 중 하나를 지우세요. 클라이언트마다 어느 쪽을 쓰는지 달라 길이가 어긋납니다.")
def _dtend_dur(a):
    return _any(a, lambda e: e.has_dtend and e.has_duration)


@rule("dtend-before-dtstart", "time", BLOCK, "DTEND 가 DTSTART 보다 앞이다",
      "DTEND > DTSTART", "종료 시각을 고치세요. 일정이 아예 안 보이거나 음수 길이가 됩니다.")
def _dtend_before(a):
    from .audit import compare_end
    return _any(a, lambda e: compare_end(e, a.resolver) == "before")


@rule("dtend-equals-dtstart", "time", WARN, "DTEND 가 DTSTART 와 같다(길이 0)",
      "DTEND > DTSTART", "길이가 0 인 일정은 목록에서 보이지 않을 수 있습니다. 시각 일정이면 DTEND 를 늘리세요.")
def _dtend_equal(a):
    from .audit import compare_end
    return _any(a, lambda e: compare_end(e, a.resolver) == "equal")


@rule("missing-dtend-duration", "time", INFO, "DTEND 도 DURATION 도 없다",
      "DTEND 또는 DURATION", "시각 일정은 길이 0, 종일 일정은 1일로 읽힙니다. 길이를 명시하면 오해가 없습니다.")
def _missing_end(a):
    return _any(a, lambda e: e.has_dtstart and not e.has_dtend and not e.has_duration)


@rule("date-type-mismatch", "time", BLOCK, "DTSTART 와 DTEND 의 DATE/DATE-TIME 종류가 다르다",
      "둘 다 DATE 이거나 둘 다 DATE-TIME", "종일 일정이면 둘 다 DATE(YYYYMMDD)로 맞추세요.")
def _date_mismatch(a):
    return _any(a, lambda e: e.dtstart is not None and e.dtend is not None and e.dtstart.is_date != e.dtend.is_date)


@rule("datetime-format-invalid", "time", BLOCK, "날짜·시각 값이 형식에 맞지 않는다",
      "YYYYMMDD 또는 YYYYMMDDTHHMMSS(Z)", "형식을 고치세요. 실제로 없는 날짜(2월 30일 등)도 여기 걸립니다.")
def _dt_invalid(a):
    return _issue(a, "datetime-format-invalid") or _issue(a, "datetime-value-invalid")


@rule("duration-format-invalid", "time", BLOCK, "DURATION 형식이 맞지 않는다",
      "ISO 8601 기간: P1D · PT1H30M · P1W", "형식을 고치세요(예: PT90M → PT1H30M).")
def _dur_invalid(a):
    return _issue(a, "duration-format-invalid")


@rule("duration-negative", "time", BLOCK, "DURATION 이 음수다",
      "일정 길이 DURATION 은 양수", "음수 기간은 TRIGGER 에서만 씁니다. 일정 길이를 양수로 고치세요.")
def _dur_negative(a):
    return _issue(a, "duration-negative")


@rule("all-day-multiday", "time", INFO, "여러 날 종일 일정이다",
      "종일 일정 DTEND 는 '제외' 끝 — 3/8~3/10 이면 3/8, 3/9 두 날", "DTEND 는 마지막 날의 다음 날 자정입니다. 하루 짧게 보내지 않았는지 확인하세요.")
def _all_day_multi(a):
    for e in a.events:
        if e.kind == "all_day" and e.dtstart is not None and e.dtend is not None and e.dtend.is_date:
            if (e.dtend.value - e.dtstart.value).days > 1:
                return True
    return False


@rule("dtend-tz-different", "time", WARN, "DTSTART 와 DTEND 의 시간대 표기가 다르다",
      "DTSTART 와 DTEND 를 같은 TZID(또는 둘 다 UTC)로", "같은 TZID 로 맞추면 도구마다 다르게 계산할 여지가 줄어듭니다.")
def _dtend_tz(a):
    for e in a.events:
        if e.dtstart is None or e.dtend is None or e.dtstart.is_date or e.dtend.is_date:
            continue
        s_key = "UTC" if e.dtstart.is_utc else (e.dtstart.tzid or "floating")
        e_key = "UTC" if e.dtend.is_utc else (e.dtend.tzid or ("floating" if e.kind == "floating" else s_key))
        if s_key != e_key:
            return True
    return False


# ================================================================== timezone

@rule("tzid-with-z", "timezone", BLOCK, "UTC(Z) 값에 TZID 를 붙였다",
      "TZID 가 있으면 값에 Z 를 붙이지 않는다", "TZID 파라미터를 지우거나(UTC 뜻) TZID 를 빼고 현지 시각으로 적으세요. 도구마다 해석이 갈립니다.")
def _tzid_z(a):
    return _issue(a, "tzid-with-z")


@rule("tzid-unknown", "timezone", BLOCK, "모르는 TZID 다",
      "TZID 가 파일 안 VTIMEZONE 에 있거나 IANA 이름이다", "VTIMEZONE 블록을 넣거나 IANA 이름(예: Asia/Seoul)을 쓰세요. 모르는 TZID 는 UTC 로 읽히기도 합니다.")
def _tzid_unknown(a):
    return bool(a.unknown_tzids)


@rule("tzid-without-vtimezone", "timezone", WARN, "TZID 를 쓰는데 VTIMEZONE 블록이 없다",
      "쓰는 TZID 마다 VTIMEZONE 이 있다(RFC 필수)", "Outlook·구형 클라이언트는 VTIMEZONE 이 없으면 오프셋을 몰라 UTC 로 보여 줄 수 있습니다.")
def _tzid_without_vtz(a):
    return any(tz not in a.vtz_tzids for tz, src in a.zone_used.items() if src == "iana")


@rule("floating-time", "timezone", WARN, "떠 있는 시간(floating)이다 — Z 도 TZID 도 없다",
      "DTSTART 에 Z 또는 TZID 가 있다", "받는 사람의 시간대로 읽힙니다. 보내는 사람 시간대를 TZID 로 적으세요. 예: 서울 09:00 → TZID=Asia/Seoul.")
def _floating(a):
    return _any(a, lambda e: e.kind == "floating")


@rule("floating-recurring", "timezone", WARN, "떠 있는 반복 일정이다",
      "반복 일정은 TZID 또는 UTC 로", "참석자마다 다른 시각에 울립니다(서울 09:00 = 뉴욕 19:00). TZID 를 붙이세요.")
def _floating_recurring(a):
    return _any(a, lambda e: e.kind == "floating" and e.is_recurring)


@rule("tzid-on-date", "timezone", BLOCK, "DATE 값에 TZID 를 붙였다",
      "종일(DATE) 값에는 TZID 없음", "TZID 파라미터를 지우세요. 날짜는 시간대가 없습니다.")
def _tzid_on_date(a):
    return _issue(a, "tzid-on-date")


@rule("vtimezone-missing-tzid", "timezone", BLOCK, "VTIMEZONE 에 TZID 가 없다",
      "VTIMEZONE 마다 TZID", "TZID 를 넣으세요.")
def _vtz_no_tzid(a):
    return _vtz_problem(a, "vtimezone-missing-tzid")


@rule("vtimezone-no-subcomponent", "timezone", BLOCK, "VTIMEZONE 에 STANDARD/DAYLIGHT 가 없다",
      "VTIMEZONE 안에 STANDARD 또는 DAYLIGHT 하나 이상", "오프셋 규칙(STANDARD/DAYLIGHT)을 넣으세요.")
def _vtz_no_sub(a):
    return _vtz_problem(a, "vtimezone-no-subcomponent")


@rule("vtimezone-missing-offset", "timezone", BLOCK, "VTIMEZONE 에 TZOFFSETFROM/TO 가 없다",
      "각 STANDARD/DAYLIGHT 에 TZOFFSETFROM 과 TZOFFSETTO", "오프셋을 넣으세요. 없으면 그 시간대를 쓸 수 없습니다.")
def _vtz_no_offset(a):
    return _vtz_problem(a, "vtimezone-missing-offset")


@rule("vtimezone-offset-invalid", "timezone", WARN, "VTIMEZONE 오프셋 값이 이상하다",
      "±HHMM (예: +0900, -0500)", "오프셋 형식을 고치세요.")
def _vtz_bad_offset(a):
    return _vtz_problem(a, "vtimezone-offset-invalid")


@rule("vtimezone-dtstart-missing", "timezone", BLOCK, "VTIMEZONE 하위 컴포넌트에 DTSTART 가 없다",
      "STANDARD/DAYLIGHT 마다 DTSTART", "전환이 시작되는 현지 시각을 DTSTART 로 넣으세요.")
def _vtz_no_dtstart(a):
    return _vtz_problem(a, "vtimezone-dtstart-missing")


@rule("vtimezone-unused", "timezone", INFO, "쓰지 않는 VTIMEZONE 이 있다",
      "VTIMEZONE 은 TZID 가 실제로 쓰일 때만", "지워도 됩니다. 파일만 커집니다.")
def _vtz_unused(a):
    return bool(a.vtz_tzids - set(a.zone_used.keys()))


@rule("dst-gap-time", "timezone", WARN, "없는 시각이다 — 서머타임 봄 전진 구간",
      "벽시계가 실제로 존재하는 시각", "그 시각은 그 날 사라집니다(예: 뉴욕 3/8 02:30). 시간을 1시간 옮기거나 UTC 로 적으세요.")
def _dst_gap(a):
    return _any(a, lambda e: e.wall_state == "gap")


@rule("dst-ambiguous-time", "timezone", WARN, "두 번 있는 시각이다 — 서머타임 가을 되돌림 겹침",
      "벽시계가 한 번만 존재하는 시각", "한 시간이 반복되는 구간입니다. 어떤 09:00 인지 UTC 로 못 박아 두세요.")
def _dst_ambiguous(a):
    return _any(a, lambda e: e.wall_state == "ambiguous")


@rule("dst-shift-in-series", "timezone", INFO, "반복이 서머타임을 넘어 UTC 가 움직인다",
      "현지 벽시계를 유지하는 반복 — UTC 는 움직이는 것이 정상", "벽시계는 그대로이고 UTC 순간만 오프셋만큼 움직입니다. UTC 로 못 박으려면 Z 로 DTSTART 를 적으세요.")
def _dst_shift(a):
    for e in a.events:
        pr = a.probes.get(e.index)
        if e.is_recurring and pr and len(pr.offsets) > 1:
            return True
    return False


# ================================================================== recurrence

@rule("rrule-syntax-invalid", "recurrence", BLOCK, "RRULE 문법을 읽을 수 없다",
      "FREQ=…;KEY=VALUE 형식", "`KEY=VALUE` 를 세미콜론으로 이어 적으세요.")
def _rr_syntax(a):
    return _has_rule_issue(a, {"rrule-syntax-invalid"})


@rule("rrule-freq-missing", "recurrence", BLOCK, "RRULE 에 FREQ 가 없다",
      "FREQ=DAILY·WEEKLY·MONTHLY·YEARLY 등", "FREQ 를 넣으세요.")
def _rr_freq_missing(a):
    return _has_rule_issue(a, {"rrule-freq-missing"})


@rule("rrule-freq-invalid", "recurrence", BLOCK, "RRULE 의 FREQ 값이 규격에 없다",
      "SECONDLY·MINUTELY·HOURLY·DAILY·WEEKLY·MONTHLY·YEARLY", "FREQ 값을 고치세요.")
def _rr_freq_invalid(a):
    return _has_rule_issue(a, {"rrule-freq-invalid"})


@rule("rrule-count-and-until", "recurrence", BLOCK, "RRULE 에 COUNT 와 UNTIL 이 둘 다 있다",
      "COUNT 또는 UNTIL 중 하나만", "둘 다 있으면 규격 위반입니다. 어느 쪽이 끝인지 정해 하나만 남기세요.")
def _rr_count_until(a):
    return _has_rule_issue(a, {"rrule-count-and-until"})


@rule("rrule-until-not-utc", "recurrence", BLOCK, "시간대가 있는 DTSTART 인데 UNTIL 에 Z 가 없다",
      "DTSTART 가 TZID/UTC 면 UNTIL 도 UTC(…Z)", "UNTIL 을 UTC 로 바꾸세요. 도구마다 마지막 회차가 하루씩 달라집니다.")
def _rr_until_utc(a):
    return _has_rule_issue(a, {"rrule-until-not-utc"})


@rule("rrule-until-type-mismatch", "recurrence", BLOCK, "RRULE UNTIL 의 DATE/DATE-TIME 종류가 DTSTART 와 다르다",
      "DTSTART 가 DATE 면 UNTIL 도 DATE, DATE-TIME 이면 DATE-TIME", "종류를 DTSTART 에 맞추세요(종일이면 UNTIL=YYYYMMDD).")
def _rr_until_type(a):
    return _has_rule_issue(a, {"rrule-until-type-mismatch"})


@rule("rrule-interval-invalid", "recurrence", BLOCK, "RRULE INTERVAL 이 1 이상의 정수가 아니다",
      "INTERVAL=1, 2, 3 …", "INTERVAL 을 양의 정수로 고치세요.")
def _rr_interval(a):
    return _has_rule_issue(a, {"rrule-interval-invalid"})


@rule("rrule-part-value-invalid", "recurrence", BLOCK, "RRULE 의 BY*·COUNT·UNTIL·WKST 값이 범위를 벗어났다",
      "BYMONTH 1–12 · BYDAY MO..SU · BYSETPOS ±1–366 등", "해당 값을 규격 범위로 고치세요. 이 규칙은 펼칠 수 없습니다.")
def _rr_part_value(a):
    return _has_rule_issue(a, set(RRULE_VALUE_CODES))


@rule("rrule-byday-number-invalid", "recurrence", BLOCK, "숫자 BYDAY 는 MONTHLY/YEARLY 에서만 쓴다",
      "`2MO`·`-1SU` 같은 숫자 BYDAY 는 FREQ=MONTHLY 또는 YEARLY (YEARLY+BYWEEKNO 제외)",
      "FREQ 를 고치거나 숫자를 빼세요. 예: 매주 월요일은 BYDAY=MO.")
def _rr_byday_number(a):
    return _has_rule_issue(a, {"rrule-byday-number-invalid"})


@rule("rrule-bymonthday-with-weekly", "recurrence", BLOCK, "WEEKLY RRULE 에 BYMONTHDAY 를 썼다",
      "WEEKLY 에는 BYDAY 만 (BYMONTHDAY 는 DAILY·MONTHLY·YEARLY)", "BYMONTHDAY 를 빼고 BYDAY 를 쓰세요.")
def _rr_bymonthday_weekly(a):
    return _has_rule_issue(a, {"rrule-bymonthday-with-weekly"})


@rule("rrule-byyearday-placement", "recurrence", BLOCK, "DAILY/WEEKLY/MONTHLY RRULE 에 BYYEARDAY 를 썼다",
      "BYYEARDAY 는 YEARLY 에서만", "BYYEARDAY 를 빼거나 FREQ=YEARLY 로 바꾸세요.")
def _rr_byyearday_placement(a):
    return _has_rule_issue(a, {"rrule-byyearday-placement"})


@rule("rrule-byweekno-placement", "recurrence", BLOCK, "YEARLY 가 아닌 RRULE 에 BYWEEKNO 를 썼다",
      "BYWEEKNO 는 YEARLY 에서만", "BYWEEKNO 를 빼거나 FREQ=YEARLY 로 바꾸세요.")
def _rr_byweekno_placement(a):
    return _has_rule_issue(a, {"rrule-byweekno-placement"})


@rule("rrule-bysetpos-without-by", "recurrence", BLOCK, "BYSETPOS 만 있고 다른 BY* 규칙이 없다",
      "BYSETPOS 는 다른 BY* 규칙과 함께", "BYSETPOS 를 빼거나 기준이 될 BYDAY·BYMONTHDAY 등을 넣으세요.")
def _rr_bysetpos_no_by(a):
    return _has_rule_issue(a, {"rrule-bysetpos-without-by"})


@rule("rrule-unknown-part", "recurrence", WARN, "RRULE 에 모르는 키가 있다",
      "FREQ·UNTIL·COUNT·INTERVAL·BYSECOND…WKST", "오타이면 고치세요. 모르는 키는 무시됩니다.")
def _rr_unknown(a):
    return _has_rule_issue(a, {"rrule-unknown-part"})


@rule("rrule-duplicate-part", "recurrence", INFO, "RRULE 에 같은 키가 두 번 있다",
      "키는 한 번씩", "나중 값만 쓸지 도구마다 다릅니다. 하나만 남기세요.")
def _rr_duplicate(a):
    return _has_rule_issue(a, {"rrule-duplicate-part"})


@rule("rrule-empty-result", "recurrence", WARN, "RRULE 이 아무 날짜도 만들지 못한다",
      "규칙이 DTSTART 이후 한 번 이상 날짜를 만든다", "예: 2월에 BYMONTHDAY=30. 규칙을 고치세요. 일정이 영영 안 나타납니다.")
def _rr_empty(a):
    for e in a.events:
        if not e.rrules or e.rrules[0].fatal:
            continue
        pr = a.probes.get(e.index)
        if pr is not None and pr.count == 0:
            return True
    return False


@rule("rrule-unsynced-dtstart", "recurrence", WARN, "DTSTART 가 RRULE 의 첫 회차와 다르다",
      "DTSTART 가 규칙에서 나오는 첫 날짜", "규격은 이 경우 결과를 정의하지 않습니다. DTSTART 를 규칙에 맞추세요.")
def _rr_unsynced(a):
    for e in a.events:
        if not e.rrules or e.rrules[0].fatal:
            continue
        pr = a.probes.get(e.index)
        if pr is not None and pr.unsynced:
            return True
    return False


@rule("rrule-duplicate", "recurrence", WARN, "한 VEVENT 에 RRULE 이 여럿이다",
      "VEVENT 마다 RRULE 하나", "도구마다 첫 것만 읽거나 무시합니다. 하나만 남기고 RDATE 로 보충하세요.")
def _rr_dup(a):
    return _any(a, lambda e: len(e.rrules) > 1)


@rule("rrule-unbounded-fast", "recurrence", WARN, "끝 없이 잦은 반복이다 (HOURLY 이하 · COUNT/UNTIL 없음)",
      "HOURLY·MINUTELY·SECONDLY 반복에는 COUNT 또는 UNTIL", "끝없이 늘어나 클라이언트·동기화가 멈출 수 있습니다. COUNT 나 UNTIL 을 넣으세요.")
def _rr_unbounded_fast(a):
    for e in a.events:
        for r in e.rrules:
            if r.freq in ("SECONDLY", "MINUTELY", "HOURLY") and r.count is None and r.until is None:
                return True
    return False


@rule("rrule-count-large", "recurrence", WARN, "RRULE COUNT 가 1,000 을 넘는다",
      "COUNT ≤ 1000 (또는 UNTIL 사용)", "반복을 줄이고 UNTIL 로 끝을 정하세요.")
def _rr_count_large(a):
    return _any(a, lambda e: bool(e.rrules) and e.rrules[0].count is not None and e.rrules[0].count > 1000)


@rule("rrule-no-end", "recurrence", INFO, "RRULE 에 끝(COUNT/UNTIL)이 없다",
      "COUNT 또는 UNTIL", "계속 반복됩니다. 의도한 것이면 괜찮습니다.")
def _rr_no_end(a):
    return _any(a, lambda e: bool(e.rrules) and e.rrules[0].count is None and e.rrules[0].until is None)


@rule("exdate-without-rrule", "recurrence", INFO, "RRULE 없는 일정에 EXDATE 가 있다",
      "EXDATE 는 반복 일정에만", "EXDATE 는 무시됩니다. 지워도 됩니다.")
def _exdate_no_rule(a):
    return _any(a, lambda e: bool(e.exdate_props) and not e.rrules)


@rule("exdate-invalid", "recurrence", WARN, "EXDATE·RDATE 값이 형식에 맞지 않는다",
      "EXDATE·RDATE 도 YYYYMMDD 또는 YYYYMMDDTHHMMSS(Z)", "값을 고치세요. 해당 제외/추가는 적용되지 않습니다.")
def _exdate_invalid(a):
    bad = []
    for e in a.events:
        for code, detail in e.rdate_issues + e.exdate_issues:
            if code in ("datetime-format-invalid", "datetime-value-invalid"):
                bad.append(detail)
    return bool(bad)


@rule("exdate-type-mismatch", "recurrence", WARN, "EXDATE·RDATE·RECURRENCE-ID 의 DATE/DATE-TIME 종류가 DTSTART 와 다르다",
      "DTSTART 가 DATE-TIME 이면 EXDATE·RDATE·RECURRENCE-ID 도 DATE-TIME(또는 반대)", "종류를 DTSTART 에 맞추세요. 도구마다 날짜만 적힌 EXDATE 를 하루 전체로 볼지 무시할지 다릅니다.")
def _exdate_type(a):
    for e in a.events:
        if e.dtstart is None:
            continue
        extra = [*e.exdates, *e.rdates, *([e.recurrence_id] if e.recurrence_id else [])]
        for ct in extra:
            if ct.is_date != e.dtstart.is_date:
                return True
    return False


@rule("recurrence-id-on-recurring", "recurrence", BLOCK, "RECURRENCE-ID 가 붙은 컴포넌트에 RRULE·RDATE 가 있다",
      "덮어쓰기 컴포넌트는 한 회차만 — RRULE/RDATE 없음", "그 회차만 덮어쓰려면 RRULE/RDATE 를 빼세요.")
def _rid_on_recurring(a):
    return _any(a, lambda e: e.is_override and e.is_recurring)


@rule("recurrence-id-orphan", "recurrence", WARN, "RECURRENCE-ID 의 원본(마스터)이 없다",
      "같은 UID 의 마스터 일정이 있다", "마스터를 같이 보내거나 이 컴포넌트를 지우세요. 수정본만 남으면 따로 노는 일정이 됩니다.")
def _rid_orphan(a):
    masters = {e.uid for e in a.events if not e.is_override and e.uid}
    return _any(a, lambda e: e.is_override and e.uid is not None and e.uid not in masters)


@rule("recurrence-id-cancelled", "recurrence", INFO, "취소된 일정·회차가 있다 (STATUS:CANCELLED)",
      "취소가 없거나, 취소를 원한다", "취소 회차는 활성 목록에서 빠집니다. 수신자가 취소를 이해하는지 확인하세요.")
def _rid_cancelled(a):
    return _any(a, lambda e: e.status == "CANCELLED")


# ================================================================== alarm

@rule("valarm-action-missing", "alarm", BLOCK, "VALARM 에 ACTION 이 없다",
      "ACTION:DISPLAY·AUDIO·EMAIL", "ACTION 을 넣으세요.")
def _alarm_action_missing(a):
    return _issue(a, "valarm-action-missing")


@rule("valarm-action-invalid", "alarm", WARN, "VALARM ACTION 값이 규격에 없다",
      "DISPLAY·AUDIO·EMAIL", "ACTION 값을 고치세요.")
def _alarm_action_invalid(a):
    return _issue(a, "valarm-action-invalid")


@rule("valarm-display-needs-description", "alarm", BLOCK, "DISPLAY 알람에 DESCRIPTION 이 없다",
      "ACTION:DISPLAY VALARM 에 DESCRIPTION", "알림에 띄울 문구(DESCRIPTION)를 넣으세요.")
def _alarm_display_desc(a):
    return _issue(a, "valarm-display-needs-description")


@rule("valarm-trigger-missing", "alarm", BLOCK, "VALARM 에 TRIGGER 가 없다",
      "VALARM 마다 TRIGGER", "언제 울릴지 TRIGGER 를 넣으세요.")
def _alarm_trigger_missing(a):
    return _issue(a, "valarm-trigger-missing")


@rule("valarm-trigger-format-invalid", "alarm", BLOCK, "VALARM TRIGGER 형식이 맞지 않는다",
      "-PT15M 같은 기간, 또는 VALUE=DATE-TIME 이면 UTC 시각", "TRIGGER 형식을 고치세요.")
def _alarm_trigger_format(a):
    return _issue(a, "valarm-trigger-format-invalid")


@rule("valarm-trigger-absolute-not-utc", "alarm", BLOCK, "절대 시각 TRIGGER 에 Z 가 없다",
      "VALUE=DATE-TIME TRIGGER 는 UTC(…Z)", "Z 를 붙여 UTC 로 적으세요.")
def _alarm_trigger_utc(a):
    return _issue(a, "valarm-trigger-absolute-not-utc")


@rule("valarm-trigger-related-end-needs-duration", "alarm", BLOCK, "RELATED=END TRIGGER 인데 일정 종료가 없다",
      "RELATED=END 는 일정에 DTEND 또는 DURATION 이 있을 때", "일정 종료를 넣거나 TRIGGER 를 시작 기준으로 바꾸세요.")
def _alarm_related_end(a):
    return _issue(a, "valarm-trigger-related-end-needs-duration")


@rule("valarm-repeat-without-duration", "alarm", BLOCK, "REPEAT 가 있는데 DURATION 이 없다",
      "REPEAT 와 같은 VALARM 에 DURATION", "반복 간격 DURATION 을 넣으세요.")
def _alarm_repeat_dur(a):
    return _issue(a, "valarm-repeat-without-duration")


@rule("valarm-email-needs-attendee", "alarm", WARN, "EMAIL 알람에 ATTENDEE 가 없다",
      "ACTION:EMAIL VALARM 에 ATTENDEE", "받을 사람을 ATTENDEE 로 넣으세요.")
def _alarm_email_att(a):
    return _issue(a, "valarm-email-needs-attendee")


@rule("valarm-many", "alarm", INFO, "한 일정에 알람이 4개 넘게 붙어 있다",
      "알람 3개 이하", "참석자에게 피로할 수 있습니다. 꼭 필요한 것만 남기세요.")
def _alarm_many(a):
    return _any(a, lambda e: len(e.alarms) > 3)


@rule("valarm-trigger-zero", "alarm", INFO, "TRIGGER 가 PT0S — 일정 시작과 동시에 울린다",
      "시작보다 앞선 TRIGGER (예: -PT10M)", "알림을 놓치기 쉽습니다. 몇 분 앞당겨 보세요.")
def _alarm_zero(a):
    for e in a.events:
        for al in e.alarms:
            if al.trigger_duration is not None and al.trigger_duration.total_seconds() == 0:
                return True
    return False


# ================================================================== attendee

@rule("organizer-not-mailto", "attendee", WARN, "ORGANIZER 가 mailto: 주소가 아니다",
      "ORGANIZER:mailto:someone@example.com", "mailto: 주소로 적으세요. 주최자를 못 알아봅니다.")
def _org_mailto(a):
    return _any(a, lambda e: e.organizer is not None and e.organizer_not_mailto)


@rule("attendee-not-mailto", "attendee", WARN, "ATTENDEE 가 mailto: 주소가 아니다",
      "ATTENDEE:mailto:someone@example.com", "mailto: 주소로 적으세요.")
def _att_mailto(a):
    return _any(a, lambda e: any(not (p.value.strip().lower().startswith("mailto:")) for p in e.attendees))


@rule("attendee-email-invalid", "attendee", WARN, "ATTENDEE 주소에 @ 또는 도메인이 없다",
      "someone@example.com", "주소를 고치세요. 초대가 그 사람에게 가지 않습니다.")
def _att_email(a):
    return _any(a, lambda e: any(not email_valid(email_of(p.value)) for p in e.attendees))


@rule("attendee-without-cn", "attendee", INFO, "ATTENDEE 에 CN(표시 이름)이 없다",
      "ATTENDEE;CN=이름:mailto:…", "CN 을 넣으면 받는 사람이 자기 이름을 알아보기 쉽습니다.")
def _att_cn(a):
    return _any(a, lambda e: any(p.param_one("CN") is None for p in e.attendees))


@rule("duplicate-attendee", "attendee", WARN, "같은 참석자가 두 번 들어 있다",
      "ATTENDEE 주소는 한 번씩", "중복된 ATTENDEE 를 지우세요.")
def _att_dup(a):
    for e in a.events:
        seen: set[str] = set()
        for p in e.attendees:
            v = p.value.strip().lower()
            if v in seen:
                return True
            seen.add(v)
    return False


@rule("method-request-without-organizer", "attendee", WARN, "METHOD:REQUEST 초대에 ORGANIZER 가 없다",
      "REQUEST 초대에는 ORGANIZER", "주최자를 ORGANIZER 로 넣으세요.")
def _request_no_org(a):
    return a.method == "REQUEST" and not _any(a, lambda e: e.organizer is not None)


@rule("method-request-without-attendee", "attendee", WARN, "METHOD:REQUEST 초대에 ATTENDEE 가 없다",
      "REQUEST 초대에는 ATTENDEE 하나 이상", "참석자를 넣거나 METHOD:PUBLISH 로 바꾸세요.")
def _request_no_att(a):
    return a.method == "REQUEST" and not _any(a, lambda e: bool(e.attendees))


@rule("many-attendees", "attendee", INFO, "참석자가 20명을 넘는다",
      "참석자 20명 이하", "명단이 길면 주소 노출이 커집니다. 그룹 초대를 써 보세요.")
def _many_att(a):
    return _any(a, lambda e: len(e.attendees) > 20)


@rule("cancel-without-sequence", "attendee", INFO, "METHOD:CANCEL 인데 SEQUENCE 가 0 이거나 없다",
      "취소 일정은 SEQUENCE 를 올린다", "SEQUENCE 를 원래 초대보다 크게 올리세요. 클라이언트가 취소를 무시할 수 있습니다.")
def _cancel_seq(a):
    return a.method == "CANCEL" and _any(a, lambda e: e.status == "CANCELLED" and (e.sequence is None or e.sequence == 0))


# ================================================================== content

@rule("attach-url", "content", WARN, "ATTACH 가 외부 URL 이다",
      "ATTACH 는 파일 내용(인라인) 또는 생략", "외부 링크는 오프라인·방화벽에서 못 열리고 추적에도 쓰입니다. 정말 필요한지 확인하세요.")
def _attach_url(a):
    return _any(a, lambda e: any(v.lower().startswith(("http://", "https://")) for v in e.attach_values))


@rule("url-http", "content", WARN, "URL 속성이 http:// 다",
      "https://", "https:// 로 바꾸세요.")
def _url_http(a):
    return _any(a, lambda e: any(v.lower().startswith("http://") for v in e.url_values))


@rule("url-with-userinfo", "content", WARN, "URL 에 자격증명(@)이 들어 있다",
      "https://host/경로 — 사용자 이름·비밀번호 없음", "URL 안의 비밀번호를 빼세요. 초대받은 모두가 봅니다.")
def _url_userinfo(a):
    for e in a.events:
        for v in e.url_values + e.attach_values:
            if v.lower().startswith(("http://", "https://")) and url_facts(v).get("userinfo"):
                return True
    return False


@rule("geo-format-invalid", "content", WARN, "GEO 값이 `위도;경도` 형식이 아니다",
      "GEO:37.5665;126.9780", "`위도;경도` 소수 형식으로 고치세요.")
def _geo_bad(a):
    for e in a.events:
        if e.geo_value is None:
            continue
        if not GEO_RE.match(e.geo_value):
            return True
        lat, lon = (float(x) for x in e.geo_value.split(";"))
        if abs(lat) > 90 or abs(lon) > 180:
            return True
    return False


@rule("description-long", "content", INFO, "DESCRIPTION 이 1,000자 를 넘는다",
      "1,000자 이하", "일부 클라이언트가 잘라 보여 줍니다. 길면 링크로 바꾸세요.")
def _desc_long(a):
    return _any(a, lambda e: e.description is not None and len(e.description) > 1000)


@rule("summary-long", "content", INFO, "SUMMARY 가 200자 를 넘는다",
      "200자 이하", "목록에서 잘립니다. 짧게 줄이세요.")
def _summary_long(a):
    return _any(a, lambda e: e.summary is not None and len(e.summary) > 200)


# ------------------------------------------------------------------ helpers

def by_group(group: str | None = None) -> list[Rule]:
    return [r for r in RULES if group is None or r.group == group]


def summary_counts() -> dict[str, int]:
    return {sev: sum(1 for r in RULES if r.severity == sev) for sev in (BLOCK, WARN, INFO)}
