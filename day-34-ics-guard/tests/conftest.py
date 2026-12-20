"""테스트 공용 — iCalendar 문자열 조립 도구와 가짜 파일."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ics_guard.audit import audit_bytes, audit_text  # noqa: E402

CLEAN_EVENT = [
    "BEGIN:VEVENT",
    "UID:evt-1@example.com",
    "DTSTAMP:20261201T000000Z",
    "DTSTART:20261214T060000Z",
    "DTEND:20261214T070000Z",
    "SUMMARY:주간 회의",
    "END:VEVENT",
]


def fold_line(line: str, limit: int = 75) -> list[str]:
    raw = line.encode("utf-8")
    if len(raw) <= limit:
        return [line]
    out: list[str] = []
    cur: list[str] = []
    size = 0
    for ch in line:
        b = len(ch.encode("utf-8"))
        if size + b > limit and cur:
            out.append("".join(cur))
            cur = [" "]
            size = 1
        cur.append(ch)
        size += b
    out.append("".join(cur))
    return out


def build(lines: list[str], *, crlf: bool = True, bom: bool = False, fold: bool = False) -> bytes:
    if fold:
        expanded: list[str] = []
        for line in lines:
            expanded.extend(fold_line(line))
        lines = expanded
    sep = "\r\n" if crlf else "\n"
    data = (sep.join(lines) + sep).encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if bom else data


def calendar(event: list[str] | None = None, *, extra: list[str] | None = None,
             header: list[str] | None = None, method: str | None = None,
             omit_version: bool = False, omit_prodid: bool = False) -> list[str]:
    head = ["BEGIN:VCALENDAR"]
    if header is not None:
        head.extend(header)
    else:
        if not omit_version:
            head.append("VERSION:2.0")
        if not omit_prodid:
            head.append("PRODID:-//ics-guard//tests//KO")
        head.append("CALSCALE:GREGORIAN")
        if method:
            head.append(f"METHOD:{method}")
    body = event if event is not None else CLEAN_EVENT
    tail = list(extra or [])
    return head + list(body) + tail + ["END:VCALENDAR"]


def ics(event: list[str] | None = None, **kwargs) -> bytes:
    build_keys = {"crlf", "bom", "fold"}
    build_kw = {k: kwargs.pop(k) for k in list(kwargs) if k in build_keys}
    return build(calendar(event, **kwargs), **build_kw)


def replace_event_line(old_prefix: str, new_lines: list[str] | str | None) -> list[str]:
    out: list[str] = []
    done = False
    for line in CLEAN_EVENT:
        if line.startswith(old_prefix):
            done = True
            if new_lines is None:
                continue
            out.extend([new_lines] if isinstance(new_lines, str) else new_lines)
            continue
        out.append(line)
    if not done and new_lines is not None:
        out.extend([new_lines] if isinstance(new_lines, str) else new_lines)
    return out


def event_with(**changes) -> list[str]:
    """CLEAN_EVENT 의 속성을 바꾼 사본. 값이 None 이면 그 줄을 뺀다."""
    mapping = {"uid": "UID:", "dtstamp": "DTSTAMP:", "dtstart": "DTSTART", "dtend": "DTEND",
               "summary": "SUMMARY:", "duration": "DURATION:"}
    lines = list(CLEAN_EVENT)
    for key, value in changes.items():
        prefix = mapping[key]
        new_lines = [] if value is None else (value if isinstance(value, list) else [value])
        out: list[str] = []
        matched = False
        for line in lines:
            if line.startswith(prefix):
                matched = True
                out.extend(new_lines)
            else:
                out.append(line)
        if not matched:
            if out and out[-1] == "END:VEVENT":
                out[-1:-1] = new_lines
            else:
                out.extend(new_lines)
        lines = out
    return lines


@pytest.fixture
def clean_bytes() -> bytes:
    return ics()


@pytest.fixture
def audit_clean():
    return audit_bytes(ics())


@pytest.fixture
def audit_fn():
    return lambda data: audit_bytes(data if isinstance(data, bytes) else build(data))


@pytest.fixture
def audit_text_fn():
    return audit_text
