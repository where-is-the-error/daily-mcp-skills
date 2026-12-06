"""테스트 도우미.

여기 나오는 토큰·서버 이름은 전부 지어낸 것이다 (ghp_ 뒤는 x, 도메인은 example.com).
"""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from cron_guard import cron as cronmod
from cron_guard import crontab as crontabmod
from cron_guard import workflow as workflowmod
from cron_guard.audit import Audit, audit_crontab, audit_expression, audit_workflow
from cron_guard.model import CronFile, Schedule

START = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)


def expr(text: str, tz: str = "Asia/Seoul") -> Schedule:
    return cronmod.parse_expression(text, tz=tz)


def tab(text: str, path: str = "crontab", tz: str = "Asia/Seoul", system: bool | None = None) -> CronFile:
    return crontabmod.parse_crontab(text, path, system=system, tz=tz)


def audit(text: str, path: str = "crontab", tz: str = "Asia/Seoul", days: int = 30,
          start: datetime = START, collisions: bool = False) -> Audit:
    return audit_crontab(tab(text, path, tz), tz=tz, start=start, days=days,
                         with_collisions=collisions)


def audit_wf(text: str, path: str = "nightly.yml", local_tz: str = "Asia/Seoul") -> Audit:
    return audit_workflow(workflowmod.parse_workflow(text, path), local_tz=local_tz)


def audit_expr(text: str, tz: str = "Asia/Seoul") -> Audit:
    return audit_expression(expr(text, tz), tz)


def ids(result: Audit | list) -> set[str]:
    findings = result.findings if isinstance(result, Audit) else result
    return {item.rule.id for item in findings}


def finding(result: Audit | list, rule_id: str):
    findings = result.findings if isinstance(result, Audit) else result
    for item in findings:
        if item.rule.id == rule_id:
            return item
    raise AssertionError(f"{rule_id} 가 걸리지 않았습니다: {sorted(ids(result))}")


def not_found(result: Audit | list, rule_id: str) -> None:
    assert rule_id not in ids(result), f"{rule_id} 가 걸렸습니다: {finding(result, rule_id).detail}"


def local(moment: datetime, tz: str = "Asia/Seoul") -> str:
    from zoneinfo import ZoneInfo
    return moment.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")


@pytest.fixture
def bad_tab() -> str:
    return """MAILTO=ops@example.com
PATH=/usr/local/bin:/usr/bin:/bin

# duration: 40m
0 3 * * * /home/me/bin/backup.sh

0 4 1 * 1 /home/me/bin/report.sh

30 2 31 * * /home/me/bin/settle.sh

0 5 * * * curl -H "Authorization: Bearer ghp_notarealtoken000000" https://example.com
"""


@pytest.fixture
def good_tab() -> str:
    return """CRON_TZ=Asia/Seoul
MAILTO=""
PATH=/usr/local/bin:/usr/bin:/bin

# duration: 40m
0 3 * * * /home/me/bin/backup.sh >> /var/log/backup.log 2>&1

# duration: 10m
0 4 1 * * /home/me/bin/report.sh >> /var/log/report.log 2>&1
"""


@pytest.fixture
def workflow_text() -> str:
    return """name: nightly
on:
  schedule:
    - cron: '0 9 * * *'
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
"""
