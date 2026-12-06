"""crontab 파일 하나를 읽는다 — 환경변수 줄, 주석, `%`, 사용자 칸까지.

사용자 crontab(`crontab -e`)은 다섯 칸 뒤에 바로 명령이 오고,
시스템 crontab(`/etc/crontab`, `/etc/cron.d/*`)은 다섯 칸과 명령 사이에 **사용자**가 하나 더 온다.
이 도구는 파일 경로로 그 둘을 가른다 (경로가 `/etc/crontab` 또는 `/etc/cron.d/` 아래면 시스템).
경로만으로 알 수 없으면 `system=True/False` 로 지정한다 — 이 모호함은 README 의 한계에 적었다.

`# duration: 45m` 처럼 **바로 앞 줄**에 쓴 주석만 실행 시간으로 읽는다.
명령 뒤의 `# ...` 는 주석이 아니라 **명령의 일부**이기 때문이다(Vixie cron).
"""

from __future__ import annotations

import re
from pathlib import Path

from . import cron as cronmod
from .model import CronFile, Entry, GuardError, Issue

ENV_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")
DURATION_RE = re.compile(r"^#\s*(?:duration|dur|takes|실행\s*시간)\s*[:=]?\s*(\S.*)$", re.IGNORECASE)
SYSTEM_PATHS = ("/etc/crontab", "/etc/cron.d/")


def parse_duration(text: str) -> float | None:
    """'45m' · '1h30m' · '90' · '01:30' → 분. 읽지 못하면 None."""
    text = (text or "").strip().lower()
    if not text:
        return None
    if ":" in text:
        left, _, right = text.partition(":")
        if left.strip().isdigit() and right.strip().isdigit():
            return int(left) * 60 + int(right)
        return None
    total = 0.0
    found = False
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(h|hr|hour|hours|m|min|mins|minute|minutes|s|sec|secs|seconds)?",
                                  text):
        if not value:
            continue
        found = True
        number = float(value)
        if unit.startswith("h"):
            total += number * 60
        elif unit.startswith("s"):
            total += number / 60
        else:
            total += number
    return total if found else None


def is_system_path(path: str) -> bool:
    text = str(path)
    if text.endswith("/etc/crontab"):
        return True
    return "/etc/cron.d/" in text


def _unescape_command(command: str) -> tuple[str, str, bool]:
    """`%` 앞뒤로 명령과 표준입력을 가른다. 반환: (명령, 표준입력, 이스케이프 안 한 % 가 있었나)."""
    out: list[str] = []
    stdin: list[str] = []
    rest: list[str] | None = None
    unescaped = False
    index = 0
    while index < len(command):
        char = command[index]
        if char == "\\" and index + 1 < len(command) and command[index + 1] == "%":
            (rest if rest is not None else out).append("%")
            index += 2
            continue
        if char == "%":
            if rest is None:
                rest = stdin
                unescaped = True
            else:
                stdin.append("\n")
            index += 1
            continue
        (rest if rest is not None else out).append(char)
        index += 1
    return "".join(out), "".join(stdin), unescaped


def looks_like_field(token: str) -> bool:
    """이 토큰이 cron 의 한 칸처럼 생겼나 — 6칸(초) 실수를 잡으려고 쓴다."""
    text = token.strip().lower()
    if not text:
        return False
    if text in {"*", "?", "l", "w"}:
        return True
    names = set(cronmod.MONTH_NAMES) | set(cronmod.DOW_NAMES)
    for piece in text.split(","):
        base = piece.split("/")[0]
        if base in {"*", "?"}:
            continue
        if base in names:
            continue
        if "-" in base:
            left, _, right = base.partition("-")
            if not (left.isdigit() and right.isdigit()):
                return False
            continue
        if not base.isdigit():
            return False
    return True


def parse_crontab(text: str, path: str = "crontab", system: bool | None = None,
                  tz: str = "Asia/Seoul") -> CronFile:
    if system is None:
        system = is_system_path(path)
    cronfile = CronFile(path=path, kind="system" if system else "user", tz=tz)
    if "\r\n" in text:
        cronfile.issues.append(Issue("crlf", "CRLF 줄바꿈 — 명령 끝에 `\\r` 이 붙습니다"))
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cronfile.lines = len(lines)
    pending_duration: float | None = None

    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            cronfile.comments.append((number, stripped))
            match = DURATION_RE.match(stripped)
            if match:
                pending_duration = parse_duration(match.group(1))
            continue
        match = ENV_RE.match(line)
        if match:
            if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s+=", line):
                cronfile.issues.append(Issue(
                    "env-space", "`=` 앞에 공백 — 구현체에 따라 명령으로 읽힙니다", "env",
                    line.strip()[:40], number))
            name, value = match.group(1), match.group(2)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            cronfile.env[name] = value
            if name == "CRON_TZ" and value:
                cronfile.tz = value
                tz = value
            pending_duration = None
            continue

        parts = stripped.split(None, 7 if system else 6)
        head = parts[0]
        if head.startswith("@"):
            expression = head
            if system:
                split = stripped.split(None, 2)
                if len(split) < 3:
                    cronfile.issues.append(Issue("missing-command",
                                                 "시스템 crontab 인데 사용자·명령이 없습니다", "line",
                                                 stripped[:60], number))
                    continue
                user, command_text = split[1], split[2]
            else:
                split = stripped.split(None, 1)
                if len(split) < 2:
                    cronfile.issues.append(Issue("missing-command",
                                                 "매크로 뒤에 명령이 없습니다", "line", stripped[:60], number))
                    continue
                user, command_text = "", split[1]
        else:
            need = 7 if system else 6
            if len(parts) < need:
                kind = "missing-command" if system and len(parts) == 6 else "bad-line"
                message = ("시스템 crontab 인데 명령이 없습니다" if kind == "missing-command"
                           else f"다섯 칸과 명령이 되지 않는 줄입니다 (칸 {len(parts)}개)")
                cronfile.issues.append(Issue(kind, message, "line", stripped[:60], number))
                continue
            if not all(looks_like_field(token) for token in parts[:5]):
                cronfile.issues.append(Issue(
                    "bad-line", "다섯 칸이 cron 값처럼 생기지 않았습니다", "line", stripped[:60], number))
                continue
            expression = " ".join(parts[:5])
            rest = parts[5:]
            user = ""
            if not system:
                tokens = stripped.split()
                # 여섯 번째가 값처럼 생겼으면 초 칸을 적은 것이다 (Quartz 식 6칸 실수)
                if len(tokens) >= 7 and looks_like_field(tokens[5]):
                    expression = " ".join(tokens[:6])
                    rest = tokens[6:]
            if system:
                if len(rest) < 2:
                    cronfile.issues.append(Issue("missing-command",
                                                 "시스템 crontab 인데 명령이 없습니다", "line", stripped[:60], number))
                    continue
                user, rest = rest[0], rest[1:]
            command_text = " ".join(rest)

        schedule = cronmod.parse_expression(expression, tz=tz)
        for issue in schedule.issues:
            issue.line = number
            cronfile.issues.append(issue)
        command, stdin, unescaped = _unescape_command(command_text)
        if unescaped:
            cronfile.issues.append(Issue(
                "percent-unescaped", "이스케이프하지 않은 `%` — 그 뒤는 명령이 아니라 표준입력이 됩니다",
                "command", expression, number))
        entry = Entry(schedule=schedule, command=command.strip(), line=number, user=user,
                      duration_min=pending_duration, tz=tz, source=path,
                      stdin=stdin, raw=stripped)
        cronfile.entries.append(entry)
        if pending_duration is not None:
            pending_duration = None

    return cronfile


def read_crontab(path: str | Path, system: bool | None = None, tz: str = "Asia/Seoul") -> CronFile:
    target = Path(path)
    if not target.exists():
        raise GuardError(f"{path} 가 없습니다")
    text = target.read_text(encoding="utf-8", errors="replace")
    return parse_crontab(text, str(target), system=system, tz=tz)


def looks_like_crontab(path: str | Path) -> bool:
    target = Path(path)
    name = target.name.lower()
    if target.suffix.lower() in {".yml", ".yaml", ".json", ".toml"}:
        return False
    if name in {"crontab", "crontab.txt", "crontab.bak"} or name.startswith("crontab."):
        return True
    try:
        head = target.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return False
    for line in head.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" in stripped.split("#")[0][:40]:
            continue
        tokens = stripped.split()
        if tokens and tokens[0].startswith("@"):
            return True
        if len(tokens) >= 6 and all(looks_like_field(token) for token in tokens[:5]):
            return True
    return False
