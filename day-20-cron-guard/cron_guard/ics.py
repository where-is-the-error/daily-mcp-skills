"""다음 실행을 .ics 로 내보낸다 — 새 파일에만 쓴다.

달력 앱에서 '이 cron 이 실제로 언제 도는지' 눈으로 보는 용도다.
실행 시각은 UTC(`...Z`)로 적고, 설명에 원래 표현과 시간대를 남긴다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import cron as cronmod
from .model import Entry, GuardError


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(entries: list[Entry], start: datetime, days: int = 30,
              tz: str = "Asia/Seoul", calendar_name: str = "cron-guard") -> str:
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//cron-guard//cron schedule preview//KO",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_escape(calendar_name)}",
    ]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    count = 0
    for entry in entries:
        if not entry.schedule.ok or entry.schedule.special:
            continue
        moments = cronmod.runs_between(entry.schedule, start, start + timedelta(days=days),
                                       entry.timezone())
        minutes = entry.duration_min or 1.0
        for index, moment in enumerate(moments):
            end = moment + timedelta(minutes=minutes)
            count += 1
            lines += [
                "BEGIN:VEVENT",
                f"UID:cron-{count}-{moment.astimezone(timezone.utc).strftime('%Y%m%dT%H%M')}"
                "@cron-guard.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{moment.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                f"DTEND:{end.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                f"SUMMARY:{_escape('cron: ' + (entry.command or entry.schedule.normalized()))}",
                f"DESCRIPTION:{_escape(entry.schedule.normalized() + ' · ' + entry.timezone())}",
                "END:VEVENT",
            ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def write_ics(entries: list[Entry], out_path: str | Path, start: datetime, days: int = 30,
              tz: str = "Asia/Seoul") -> tuple[Path, int]:
    target = Path(out_path)
    if target.exists():
        raise GuardError(f"{target} 가 이미 있습니다 — 원본을 덮어쓰지 않습니다. 다른 이름을 주세요")
    payload = build_ics(entries, start, days=days, tz=tz, calendar_name=target.stem)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")
    return target, payload.count("BEGIN:VEVENT")
