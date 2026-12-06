"""cron 표현·crontab·워크플로가 말하는 '사실'.

여기서는 판정하지 않는다. 무엇이 적혀 있고, 언제 도는지만 모은다.
판정은 rules.py, 점수는 audit.py, 달력·겹침은 calendar.py·collision.py 가 맡는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}
SEVERITY_LABEL = {"block": "막음", "warn": "주의", "info": "참고"}


class GuardError(ValueError):
    """읽을 수 없거나 다룰 수 없을 때 — 이유를 그대로 보고한다."""


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str          # block | warn | info
    area: str              # 문법 · 의미 · 시각 · 실행 · 파일 · GitHub · 운영
    why: str               # 왜 문제인가 (사실)
    fix: str               # 어떻게 고치나
    source: str = ""       # 근거 (man 5 crontab, POSIX, GitHub 문서 …)


@dataclass
class Finding:
    rule: Rule
    where: str
    line: int = 0
    detail: str = ""
    entry: str = ""        # 관련 표현·명령 (짧게)

    @property
    def severity(self) -> str:
        return self.rule.severity


@dataclass
class Issue:
    """문법을 읽지 못한 자리 — 규칙으로 승격되기 전의 사실."""
    kind: str
    message: str
    field_name: str = ""
    token: str = ""
    line: int = 0


@dataclass(frozen=True)
class Field:
    name: str
    raw: str
    values: frozenset[int]
    star: bool             # Vixie 기준: '*' 로 시작하면 star (DOM/DOW 의 AND·OR 를 가른다)
    low: int
    high: int

    def match(self, value: int) -> bool:
        return value in self.values

    @property
    def is_full(self) -> bool:
        return self.values == frozenset(range(self.low, self.high + 1))

    def sorted(self) -> list[int]:
        return sorted(self.values)


@dataclass
class Schedule:
    raw: str
    minute: Field | None = None
    hour: Field | None = None
    dom: Field | None = None
    month: Field | None = None
    dow: Field | None = None
    macro: str = ""
    special: str = ""              # @reboot
    issues: list[Issue] = field(default_factory=list)
    tz: str = ""

    @property
    def ok(self) -> bool:
        return not self.issues and (self.macro or self.special or all(
            f is not None for f in (self.minute, self.hour, self.dom, self.month, self.dow)))

    @property
    def fields(self) -> dict[str, Field]:
        out = {}
        for item in (self.minute, self.hour, self.dom, self.month, self.dow):
            if item is not None:
                out[item.name] = item
        return out

    @property
    def dom_restricted(self) -> bool:
        return self.dom is not None and not self.dom.star

    @property
    def dow_restricted(self) -> bool:
        return self.dow is not None and not self.dow.star

    @property
    def or_days(self) -> bool:
        """day-ofmonth 와 day-of-week 가 둘 다 제한됐는가 — 그러면 AND 가 아니라 OR."""
        return self.dom_restricted and self.dow_restricted

    def normalized(self) -> str:
        if self.special:
            return self.special
        if self.macro:
            return f"@{self.macro}"
        parts = [self.minute, self.hour, self.dom, self.month, self.dow]
        return " ".join(item.raw if item is not None else "?" for item in parts)

    def with_tz(self, tz: str) -> "Schedule":
        self.tz = tz
        return self


@dataclass
class Entry:
    schedule: Schedule
    command: str
    line: int
    user: str = ""
    duration_min: float | None = None
    tz: str = "Asia/Seoul"
    source: str = ""               # 파일 이름 또는 워크플로 경로
    job: str = ""                  # GitHub Actions job id
    raw: str = ""
    stdin: str = ""

    @property
    def label(self) -> str:
        text = self.schedule.normalized()
        tail = self.command.strip()
        if len(tail) > 48:
            tail = tail[:45] + "…"
        return f"{text}  {tail}".strip()

    def timezone(self) -> str:
        return self.tz or "UTC"


@dataclass
class CronFile:
    path: str
    kind: str                      # user | system
    entries: list[Entry] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    tz: str = ""
    lines: int = 0
    comments: list[tuple[int, str]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return Path(self.path).name or self.path

    def scheduled(self) -> list[Entry]:
        return [e for e in self.entries if not e.schedule.special]

    def reboot_only(self) -> list[Entry]:
        return [e for e in self.entries if e.schedule.special == "@reboot"]


@dataclass
class WorkflowCron:
    expression: str
    job: str
    job_name: str = ""
    concurrency: str = ""
    timeout_min: int = 360
    line: int = 0


@dataclass
class Workflow:
    path: str
    name: str = ""
    crons: list[WorkflowCron] = field(default_factory=list)
    has_concurrency: bool = False
    issues: list[Issue] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    jobs: list[str] = field(default_factory=list)
    jobs_without_timeout: int = 0

    @property
    def filename(self) -> str:
        return Path(self.path).name

    def entries(self, tz: str = "UTC") -> list[Entry]:
        out = []
        for item in self.crons:
            schedule = Schedule(raw=item.expression, tz=tz)
            out.append(Entry(schedule=schedule, command=f"{item.job_name or item.job}",
                             line=item.line, tz=tz, source=self.path, job=item.job))
        return out


@dataclass
class RunSpan:
    start: datetime
    minutes: float
    entry: Entry


@dataclass
class Collision:
    start: datetime
    entries: list[Entry]
    kind: str                      # same-minute | overlap
    concurrency: int = 0


@dataclass
class Audit:
    kind: str                      # crontab | workflow | expression
    name: str
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    facts: dict[str, object] = field(default_factory=dict)
    crontab: CronFile | None = None
    workflow: Workflow | None = None
    schedule: Schedule | None = None
    rules_checked: int = 0
    tz: str = "Asia/Seoul"

    def counts(self) -> dict[str, int]:
        out = {"block": 0, "warn": 0, "info": 0}
        for item in self.findings:
            out[item.severity] += 1
        return out

    def by_area(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for item in self.findings:
            counts[item.rule.area] = counts.get(item.rule.area, 0) + 1
        return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "block"]

    def ids(self) -> set[str]:
        return {f.rule.id for f in self.findings}
